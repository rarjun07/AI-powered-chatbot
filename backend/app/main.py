from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api import admin, auth, conversations, personalization, websocket
from app.core.config import get_settings
from app.db.diagnostics import log_database_failure
from app.db.session import engine


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Dispose the singleton database engine after the server drains its work."""
    try:
        yield
    finally:
        await run_in_threadpool(engine.dispose)

app = FastAPI(
    title="AI-powered Chatbot API",
    description="API for account-protected AI conversations, saved chat history, user preferences, and administrator analytics.",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(conversations.router)
api_router.include_router(personalization.router)
app.include_router(api_router, prefix="/api")
app.include_router(websocket.router)


@app.exception_handler(SQLAlchemyError)
async def handle_database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    route = request.scope.get("route")
    operation = f"http_request:{request.method}:{getattr(route, 'path', 'unknown_route')}"
    log_database_failure(operation, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "The database is temporarily unavailable. Please try again."},
    )


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Report that the API process is responding."""
    return {"status": "ok"}


@app.get("/ready", tags=["system"], response_model=None)
def readiness_check() -> JSONResponse | dict[str, str]:
    """Report whether the API can reach its database."""
    try:
        with engine.begin() as connection:
            if connection.dialect.name == "postgresql":
                # Local to this transaction: it bounds the readiness query
                # without changing persistent database state or other requests.
                connection.execute(text("SET LOCAL statement_timeout = '3000ms'"))
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        log_database_failure("readiness_check", error)
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return {"status": "ok"}
