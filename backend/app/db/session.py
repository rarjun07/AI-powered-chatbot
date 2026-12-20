from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_database_engine(database_url: str, settings: Settings) -> Engine:
    """Create the configured engine, applying PostgreSQL pool options only there."""
    engine_options: dict[str, object] = {"pool_pre_ping": True}
    if make_url(database_url).get_backend_name() == "postgresql":
        engine_options.update(
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
            connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
        )
    return create_engine(database_url, **engine_options)


settings = get_settings()
engine = create_database_engine(settings.database_url, settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
