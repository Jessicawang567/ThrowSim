"""The database: saved plays live in one SQLite file next to this one.

SQLAlchemy 2.0 style: the Play class below describes the "plays" table, and
each Play object is one row in it.
"""

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, DateTime, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# backend/throwsim.db, wherever the server is started from.
DB_PATH = Path(__file__).parent / "throwsim.db"


def database_url() -> str:
    """Which database to use: DATABASE_URL if the host sets it (PostgreSQL
    online), otherwise the local SQLite file."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{DB_PATH}"
    # Hosts hand out postgres://... or postgresql://...; tell SQLAlchemy to
    # use the psycopg (version 3) driver for it.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

# The engine is the connection to the database.
engine = create_engine(
    DATABASE_URL,
    # SQLite: FastAPI answers requests on more than one thread, so let the
    # file be used from any of them. (PostgreSQL doesn't need this.)
    connect_args={"check_same_thread": False} if IS_SQLITE else {},
    # A hosted database closes connections that sit idle; check each one
    # before use and quietly reconnect instead of failing the request.
    pool_pre_ping=not IS_SQLITE,
)


class Base(DeclarativeBase):
    """Every table class inherits from this, so SQLAlchemy can find them all."""


class Play(Base):
    """One saved play: a setup someone can load again or share by its id."""

    __tablename__ = "plays"

    id: Mapped[str] = mapped_column(String(8), primary_key=True)  # goes in the share link
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # The whole setup (players, defense, force, wind, stall) as JSON.
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


# Make the table if it isn't there yet (does nothing if it already exists).
Base.metadata.create_all(engine)
