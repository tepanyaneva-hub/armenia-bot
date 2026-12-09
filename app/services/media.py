"""Работа с фотографиями."""
import logging

from aiogram import Bot
from aiogram.types import InputMediaPhoto, Message

from app.config import BASE_DIR

MEDIA_DIR = BASE_DIR / "media"


async def send_photos(message: Message, file_ids: list[str]) -> None:
    """Отправляет фото одним альбомом (до 10 штук). Ошибка с фото не мешает остальному."""
    if not file_ids:
        return
    try:
        if len(file_ids) == 1:
            await message.answer_photo(file_ids[0])
        else:
            await message.answer_media_group([InputMediaPhoto(media=f) for f in file_ids[:10]])
    except Exception:
        logging.exception("Не удалось отправить фото")


async def save_local_copy(bot: Bot, file_id: str, uid: str) -> None:
    """Копия фото в папку media/ на сервере (запасной вариант, если Telegram-идентификатор потеряется)."""
    try:
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        await bot.download(file_id, destination=MEDIA_DIR / f"{uid}.jpg")
    except Exception:
        logging.exception("Не удалось сохранить копию фото")
