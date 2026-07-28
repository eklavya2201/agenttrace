"""SQLAlchemy engine + models. Schema is owned by Alembic (backend/alembic/).

A Phase-2 database (created before Alembic existed) is detected on startup and
stamped at the baseline revision so `upgrade head` applies only what's new.
"""
import os
from pathlib import Path

from sqlalchemy import Float, ForeignKey, Integer, Text, create_engine, inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

BASE_DIR = Path(__file__).resolve().parents[1]

# The legacy project holds everything created before accounts existed: demo
# runs, keys minted via the open POST /api/keys, and their traces. It is the
# only project visible without logging in.
LEGACY_PROJECT = "proj_legacy"


def _database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:  # Neon hands out postgres:// URLs; SQLAlchemy 2 wants postgresql://
        return url.replace("postgres://", "postgresql://", 1)
    return "sqlite:///" + str(Path(os.getenv("AGENTTRACE_DB", BASE_DIR / "agenttrace.db")))


DATABASE_URL = _database_url()
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    pw_hash: Mapped[str] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(Text)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[float] = mapped_column(Float)


class IngestKey(Base):
    __tablename__ = "ingest_keys"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    key_hash: Mapped[str] = mapped_column(Text, unique=True)
    label: Mapped[str] = mapped_column(Text, default="")
    created: Mapped[float] = mapped_column(Float)
    project_id: Mapped[str] = mapped_column(Text, default=LEGACY_PROJECT)


class Trace(Base):
    __tablename__ = "traces"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    started: Mapped[float] = mapped_column(Float)
    ended: Mapped[float | None] = mapped_column(Float, nullable=True)
    meta: Mapped[str] = mapped_column(Text, default="{}")
    project_id: Mapped[str] = mapped_column(Text, default=LEGACY_PROJECT)


class Step(Base):
    __tablename__ = "steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(Text)
    idx: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    input: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(Text, default="ok")
    ts: Mapped[float] = mapped_column(Float)


_migrated = False


def migrate() -> None:
    global _migrated
    if _migrated:
        return
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
    insp = inspect(engine)
    if insp.has_table("traces") and not insp.has_table("alembic_version"):
        command.stamp(cfg, "0001")  # Phase-2 database from before Alembic
    command.upgrade(cfg, "head")
    _migrated = True
