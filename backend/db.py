"""The database: saved plays live in one SQLite file next to this one.

SQLAlchemy 2.0 style: the Play class below describes the "plays" table, and
each Play object is one row in it.
"""

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, DateTime, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# backend/throwsim.db, wherever the server is started from.
DB_PATH = Path(__file__).parent / "throwsim.db"

# The engine is the connection to the database file. FastAPI can answer
# requests on more than one thread, so let SQLite be used from any of them.
engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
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
