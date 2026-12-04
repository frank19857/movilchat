"""Base de datos de MovilChat.

En local usa SQLite (`data/movilchat.db`). En producción usa `DATABASE_URL`
(PostgreSQL de Render). Así las cuentas y los mensajes sobreviven a reinicios.
"""
from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

from sqlalchemy import (
    Column,
    Float,
    Index,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))


def database_url() -> str:
    raw = (os.getenv("DATABASE_URL") or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql+psycopg://" + raw[len("postgres://") :]
    elif raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
    if raw:
        return raw
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(DATA_DIR / 'movilchat.db').as_posix()}"


URL = database_url()
IS_SQLITE = URL.startswith("sqlite")

engine: Engine = create_engine(
    URL,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if IS_SQLITE else {},
)

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("username", String(32), nullable=False),
    Column("username_lower", String(32), nullable=False, unique=True),
    Column("password", String(255), nullable=False),
    Column("created_at", Float, nullable=False),
    Column("last_seen", Float, nullable=False),
)

sessions = Table(
    "sessions",
    metadata,
    Column("token", String(64), primary_key=True),
    Column("user_id", String(32), nullable=False, index=True),
    Column("created_at", Float, nullable=False),
)

chats = Table(
    "chats",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("user_a", String(32), nullable=False, index=True),
    Column("user_b", String(32), nullable=False, index=True),
    Column("created_at", Float, nullable=False),
    Column("last_at", Float, nullable=False),
    UniqueConstraint("user_a", "user_b", name="uq_chat_pair"),
)

messages = Table(
    "messages",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("chat_id", String(32), nullable=False),
    Column("sender_id", String(32), nullable=False),
    Column("text", Text, nullable=False),
    Column("created_at", Float, nullable=False),
    Column("read_at", Float, nullable=True),
)

Index("ix_messages_chat_time", messages.c.chat_id, messages.c.created_at)


def init_db() -> None:
    metadata.create_all(engine)


def reset_db() -> None:
    """Solo para pruebas: borra y vuelve a crear las tablas."""
    metadata.drop_all(engine)
    metadata.create_all(engine)


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> float:
    return time.time()
