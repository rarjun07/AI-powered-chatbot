from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, conversations

app = FastAPI(
    title="AI-powered Chatbot API",
    description="Backend API for the AI-powered chatbot internship project.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(conversations.router)
app.include_router(api_router, prefix="/api")


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Report that the API process is responding."""
    return {"status": "ok"}
