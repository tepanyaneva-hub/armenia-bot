"""Тексты интерфейса на трёх языках."""
import json
from pathlib import Path

_DIR = Path(__file__).parent
LANGUAGES = ["ru", "en", "hy"]
DEFAULT = "ru"

_texts = {}
for _lang in LANGUAGES:
    with open(_DIR / f"{_lang}.json", encoding="utf-8") as _f:
        _texts[_lang] = json.load(_f)


def t(lang: str, key: str) -> str:
    """Текст интерфейса по ключу. Если перевода нет, берётся русский."""
    return _texts.get(lang, {}).get(key) or _texts[DEFAULT].get(key) or key


def tr(value, lang: str) -> str:
    """Текст контента. Это либо обычная строка, либо {"ru": "...", "en": "...", "hy": "..."}.
    Если на нужном языке пусто, показываем русский, потом английский."""
    if isinstance(value, dict):
        for code in (lang, "ru", "en", "hy"):
            if value.get(code):
                return value[code]
        return ""
    return value or ""
