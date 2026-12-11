"""Простая статистика без личных данных: только обезличенные счётчики по дням.

Нажатия самих администраторов (ADMIN_IDS) не учитываются.
"""
import logging

from aiogram import BaseMiddleware

from app.config import ADMIN_IDS
from app.db.queries import record_event


def event_key(event) -> str | None:
    """Что именно считать. Возвращает ключ счётчика или None."""
    data = getattr(event, "data", None)
    if data is not None:  # нажатие на кнопку
        if data.startswith("sec:"):
            return f"section:{data.split(':', 1)[1]}"[:64]
        if data.startswith(("item:", "stop:")):
            last = data.split(":")[-1]
            return f"card:{last}" if last.isdigit() else None
        if data in ("nearby", "donate"):
            return data
        return None
    text = getattr(event, "text", None)  # сообщение
    if text and text.startswith("/start"):
        return "start"
    if getattr(event, "location", None):
        return "nearby_search"
    return None


class StatsMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            user = getattr(event, "from_user", None)
            if user is not None and user.id not in ADMIN_IDS:
                await record_event(user.id, event_key(event))
        except Exception:
            logging.exception("Не удалось записать статистику")
        return await handler(event, data)
