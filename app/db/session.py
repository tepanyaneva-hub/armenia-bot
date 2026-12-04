"""Подключение к базе данных."""
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import DB_PATH

DB_PATH.parent.mkdir(parents=True, exist_ok=True)

engine = create_async_engine(f"sqlite+aiosqlite:///{DB_PATH.as_posix()}")
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)
