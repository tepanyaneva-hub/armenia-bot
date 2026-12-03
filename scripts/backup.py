"""Резервная копия данных проекта.

Запуск из папки проекта:  python scripts/backup.py
Копия появится в папке backups/ в подпапке с датой и временем.
Файл .env (с токеном) в копию НЕ включается.
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ITEMS = ["data.json", "data", "media", "legacy"]


def main() -> None:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    target = BASE / "backups" / stamp
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in ITEMS:
        src = BASE / name
        if not src.exists():
            continue
        dst = target / name
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        copied.append(name)
    print(f"Готово. Копия: {target}")
    print("Скопировано:", ", ".join(copied) if copied else "ничего")


if __name__ == "__main__":
    sys.exit(main())
