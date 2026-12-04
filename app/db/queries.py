"""Запросы к базе данных."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.models import User
from app.db.session import SessionLocal


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def get_language(telegram_id: int) -> str | None:
    """Язык пользователя или None, если он ещё не выбирал."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(User.language).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def set_language(telegram_id: int, language: str) -> None:
    async with SessionLocal() as session:
        result = await session.execute(select(User).where(User.telegram_id == telegram_id))
        user = result.scalar_one_or_none()
        if user is None:
            session.add(User(telegram_id=telegram_id, language=language))
        else:
            user.language = language
            user.updated_at = _now()
        await session.commit()
