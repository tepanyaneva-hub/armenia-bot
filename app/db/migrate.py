"""Автоматическое обновление структуры базы при запуске бота.

Перед обновлением (если база уже существует) делается резервная копия
в папку backups/.
"""
import shutil
from datetime import datetime

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

from app.config import BACKUP_DIR, BASE_DIR, DB_PATH


def _config() -> tuple[Config, str]:
    url = f"sqlite:///{DB_PATH.as_posix()}"
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg, url


def _needs_upgrade(cfg: Config, url: str) -> bool:
    head = ScriptDirectory.from_config(cfg).get_current_head()
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()
    return current != head


def run_migrations() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    existed = DB_PATH.exists() and DB_PATH.stat().st_size > 0
    cfg, url = _config()
    if existed and _needs_upgrade(cfg, url):
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        shutil.copy2(DB_PATH, BACKUP_DIR / f"guide_{stamp}_before_migration.db")
    command.upgrade(cfg, "head")
