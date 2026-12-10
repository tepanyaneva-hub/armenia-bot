"""Резервная копия базы данных вручную.

Запуск из папки проекта:  python scripts/backup.py
Копия появится в папке backups/. Файл .env (с токеном) в копию не входит.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.backup import backup_database, prune  # noqa: E402

if __name__ == "__main__":
    print("Готово:", backup_database("manual"))
    prune("manual", 5)
