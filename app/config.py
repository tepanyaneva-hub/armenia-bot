"""Настройки проекта. Секретные значения берутся из файла .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _ids(raw: str) -> set[int]:
    result = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            result.add(int(part))
    return result


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DONATE_URL = os.getenv("DONATE_URL", "").strip()
BLOG_URL = os.getenv("BLOG_URL", "").strip()
PROXY_URL = os.getenv("PROXY_URL", "").strip()
ADMIN_IDS = _ids(os.getenv("ADMIN_IDS", ""))  # понадобится на этапе 5

DATA_FILE = BASE_DIR / "data.json"  # временно, до этапа 2 (контент в SQLite)
DB_PATH = BASE_DIR / "data" / "guide.db"
BACKUP_DIR = BASE_DIR / "backups"
