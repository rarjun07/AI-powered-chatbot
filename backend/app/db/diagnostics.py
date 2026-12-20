"""Database diagnostics that deliberately omit driver and statement details."""

import logging

from sqlalchemy.exc import SQLAlchemyError


logger = logging.getLogger("app.database")


def log_database_failure(operation: str, error: SQLAlchemyError) -> None:
    """Log safe context without exception text, SQL, parameters, or connection data."""
    logger.warning(
        "Database operation failed (operation=%s, error_type=%s)",
        operation,
        type(error).__name__,
    )
