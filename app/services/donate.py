"""Оформление текста с реквизитами для пожертвований."""
import html
import re


def format_details(text: str) -> str:
    """Экранирует текст и превращает `текст в обратных кавычках` в моноширинный:
    такой текст в Telegram копируется одним нажатием."""
    safe = html.escape(text)
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", safe)
