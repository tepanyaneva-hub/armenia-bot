"""Резервные копии базы данных и фото.

- Раз в сутки бот сам делает копию базы в папку backups/ (хранятся последние 14)
  и присылает файл администратору в Telegram: так копия лежит не только на сервере.
- Команда /backup (или кнопка в админке) делает копию по запросу.
"""
import asyncio
import logging
import sqlite3
import time
import zipfile
from datetime import datetime
from pathlib import Path

from app.config import ADMIN_IDS, BACKUP_DIR, BASE_DIR, DB_PATH

MEDIA_DIR = BASE_DIR / "media"
DAY = 24 * 3600


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def backup_database(prefix: str = "auto") -> Path:
    """Копия базы данных. Безопасна, даже когда бот в этот момент работает."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / f"{prefix}_guide_{_stamp()}.db"
    source = sqlite3.connect(DB_PATH)
    try:
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
    finally:
        source.close()
    return target


def prune(prefix: str = "auto", keep: int = 14) -> None:
    """Оставляет только последние копии, старые удаляет."""
    files = sorted(BACKUP_DIR.glob(f"{prefix}_guide_*.db"))
    for old in files[:-keep]:
        old.unlink(missing_ok=True)


def last_auto_backup_age() -> float | None:
    """Сколько секунд назад была последняя автоматическая копия (или None)."""
    files = sorted(BACKUP_DIR.glob("auto_guide_*.db")) if BACKUP_DIR.exists() else []
    if not files:
        return None
    return time.time() - files[-1].stat().st_mtime


def zip_media(max_bytes: int = 45 * 1024 * 1024) -> Path | None:
    """Архив с копиями фото. None, если фото нет или архив не влезет в лимит Telegram."""
    if not MEDIA_DIR.exists():
        return None
    files = [p for p in MEDIA_DIR.iterdir() if p.is_file() and p.name != ".gitkeep"]
    if not files or sum(p.stat().st_size for p in files) > max_bytes:
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / f"media_{_stamp()}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for path in files:
            archive.write(path, path.name)
    return target


async def backup_loop(bot) -> None:
    """Фоновая задача: раз в сутки копия базы и отправка администратору."""
    from aiogram.types import FSInputFile

    while True:
        try:
            age = await asyncio.to_thread(last_auto_backup_age)
            if age is None or age >= DAY:
                path = await asyncio.to_thread(backup_database, "auto")
                await asyncio.to_thread(prune, "auto", 14)
                logging.info("Сделана резервная копия: %s", path.name)
                for admin_id in ADMIN_IDS:
                    try:
                        await bot.send_document(
                            admin_id,
                            FSInputFile(path),
                            caption="💾 Ежедневная резервная копия базы. Сохраните этот файл.",
                        )
                    except Exception:
                        logging.exception("Не удалось отправить копию администратору")
        except Exception:
            logging.exception("Ошибка резервного копирования")
        await asyncio.sleep(3600)
