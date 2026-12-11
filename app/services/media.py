"""Работа с фотографиями и видео."""
import logging

from aiogram import Bot
from aiogram.types import InputMediaPhoto, Message

from app.config import BASE_DIR

MEDIA_DIR = BASE_DIR / "media"


async def send_photos(message: Message, file_ids: list[str]) -> list[int]:
    """Отправляет фото одним альбомом (до 10 штук).
    Возвращает номера отправленных сообщений (чтобы потом их можно было удалить).
    Ошибка с фото не мешает остальному."""
    if not file_ids:
        return []
    try:
        if len(file_ids) == 1:
            sent = [await message.answer_photo(file_ids[0])]
        else:
            sent = await message.answer_media_group(
                [InputMediaPhoto(media=f) for f in file_ids[:10]]
            )
        return [m.message_id for m in sent]
    except Exception:
        logging.exception("Не удалось отправить фото")
        return []


async def send_videos(message: Message, file_ids: list[str]) -> list[int]:
    """Отправляет видео по одному (до 3 штук). Возвращает номера сообщений."""
    ids = []
    for file_id in file_ids[:3]:
        try:
            sent = await message.answer_video(file_id)
            ids.append(sent.message_id)
        except Exception:
            logging.exception("Не удалось отправить видео")
    return ids


async def save_local_copy(bot: Bot, file_id: str, uid: str) -> None:
    """Копия фото в папку media/ на сервере (запасной вариант, если Telegram-идентификатор потеряется)."""
    try:
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        await bot.download(file_id, destination=MEDIA_DIR / f"{uid}.jpg")
    except Exception:
        logging.exception("Не удалось сохранить копию фото")


async def save_local_video(bot: Bot, file_id: str, uid: str, size: int | None) -> None:
    """Копия видео на сервере. Telegram позволяет боту скачивать файлы только до 20 МБ,
    поэтому более крупные видео остаются только в Telegram."""
    if size and size > 20 * 1024 * 1024:
        logging.info("Видео больше 20 МБ: локальная копия не делается")
        return
    try:
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        await bot.download(file_id, destination=MEDIA_DIR / f"{uid}.mp4")
    except Exception:
        logging.exception("Не удалось сохранить копию видео")


def delete_local_files(uids: list[str]) -> None:
    """Удаляет копии фото и видео на сервере (при удалении карточки)."""
    for uid in uids:
        for ext in (".jpg", ".mp4"):
            (MEDIA_DIR / f"{uid}{ext}").unlink(missing_ok=True)
