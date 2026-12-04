import asyncio
import html
import json
import logging
import math
import socket

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app.config import BLOG_URL, BOT_TOKEN, DATA_FILE, DONATE_URL, PROXY_URL
from app.db.migrate import run_migrations
from app.db.queries import get_language, set_language
from app.i18n import LANGUAGES, t, tr

router = Router()

CHOOSE_LANGUAGE = "Выберите язык / Choose your language / Ընտրեք լեզուն"
LANG_BUTTONS = {"ru": "🇷🇺 Русский", "en": "🇬🇧 English", "hy": "🇦🇲 Հայերեն"}


def load_data() -> dict:
    """Читаем data.json при каждом запросе: правки видны сразу."""
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def esc(value) -> str:
    return html.escape(str(value or ""))


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def map_link(lat, lon) -> str:
    return f"https://www.google.com/maps?q={lat},{lon}"


# ---------- клавиатуры ----------

def lang_picker_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=LANG_BUTTONS[code], callback_data=f"lang:{code}")]
        for code in LANGUAGES
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_menu(data: dict, lang: str) -> InlineKeyboardMarkup:
    rows = []
    for key, sec in data["sections"].items():
        rows.append(
            [InlineKeyboardButton(text=tr(sec["title"], lang), callback_data=f"sec:{key}")]
        )
    rows.append([InlineKeyboardButton(text=t(lang, "nearby_btn"), callback_data="nearby")])
    extra = []
    if BLOG_URL:
        extra.append(InlineKeyboardButton(text=t(lang, "blog_btn"), url=BLOG_URL))
    extra.append(InlineKeyboardButton(text=t(lang, "donate_btn"), callback_data="donate"))
    rows.append(extra)
    rows.append([InlineKeyboardButton(text=t(lang, "language_btn"), callback_data="lang_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu(lang: str) -> list:
    return [InlineKeyboardButton(text=t(lang, "back_menu"), callback_data="menu")]


def section_kb(key: str, items: list, lang: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=tr(i["title"], lang), callback_data=f"item:{key}:{i['id']}")]
        for i in items
    ]
    rows.append(back_to_menu(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def item_kb(key: str, item: dict, lang: str) -> InlineKeyboardMarkup:
    rows = []
    if item.get("link"):
        rows.append([InlineKeyboardButton(text=t(lang, "read_more"), url=item["link"])])
    if item.get("lat") is not None and item.get("lon") is not None:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t(lang, "open_map"), url=map_link(item["lat"], item["lon"])
                )
            ]
        )
    rows.append([InlineKeyboardButton(text=t(lang, "back_list"), callback_data=f"sec:{key}")])
    rows.append(back_to_menu(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- язык ----------

async def require_lang_cb(call: CallbackQuery) -> str | None:
    """Язык пользователя. Если ещё не выбран, предлагаем выбрать."""
    lang = await get_language(call.from_user.id)
    if lang is None:
        await call.message.answer(CHOOSE_LANGUAGE, reply_markup=lang_picker_kb())
        await call.answer()
    return lang


async def require_lang_msg(message: Message) -> str | None:
    lang = await get_language(message.from_user.id)
    if lang is None:
        await message.answer(CHOOSE_LANGUAGE, reply_markup=lang_picker_kb())
    return lang


@router.message(CommandStart())
async def start(message: Message):
    lang = await get_language(message.from_user.id)
    if lang is None:
        await message.answer(CHOOSE_LANGUAGE, reply_markup=lang_picker_kb())
        return
    await message.answer(t(lang, "welcome"), reply_markup=main_menu(load_data(), lang))


@router.message(Command("language"))
async def language_cmd(message: Message):
    await message.answer(CHOOSE_LANGUAGE, reply_markup=lang_picker_kb())


@router.callback_query(F.data == "lang_menu")
async def lang_menu_cb(call: CallbackQuery):
    await call.message.edit_text(CHOOSE_LANGUAGE, reply_markup=lang_picker_kb())
    await call.answer()


@router.callback_query(F.data.startswith("lang:"))
async def lang_chosen_cb(call: CallbackQuery):
    code = call.data.split(":", 1)[1]
    if code not in LANGUAGES:
        await call.answer()
        return
    await set_language(call.from_user.id, code)
    await call.message.edit_text(t(code, "welcome"), reply_markup=main_menu(load_data(), code))
    await call.answer()


# ---------- меню и разделы ----------

@router.message(Command("menu"))
async def menu_cmd(message: Message):
    lang = await require_lang_msg(message)
    if lang:
        await message.answer(t(lang, "main_menu"), reply_markup=main_menu(load_data(), lang))


@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    await call.message.edit_text(t(lang, "main_menu"), reply_markup=main_menu(load_data(), lang))
    await call.answer()


@router.callback_query(F.data.startswith("sec:"))
async def section_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    key = call.data.split(":", 1)[1]
    sec = load_data()["sections"].get(key)
    if not sec:
        await call.answer(t(lang, "section_not_found"), show_alert=True)
        return
    text = f"<b>{esc(tr(sec['title'], lang))}</b>\n\n{esc(tr(sec.get('intro', ''), lang))}"
    if not sec["items"]:
        text += f"\n\n{esc(t(lang, 'empty_section'))}"
    await call.message.edit_text(text, reply_markup=section_kb(key, sec["items"], lang))
    await call.answer()


@router.callback_query(F.data.startswith("item:"))
async def item_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    _, key, item_id = call.data.split(":", 2)
    sec = load_data()["sections"].get(key, {})
    item = next((i for i in sec.get("items", []) if i["id"] == item_id), None)
    if not item:
        await call.answer(t(lang, "card_not_found"), show_alert=True)
        return
    parts = [f"<b>{esc(tr(item['title'], lang))}</b>"]
    subtitle = tr(item.get("subtitle", ""), lang)
    if subtitle:
        parts.append(f"<i>{esc(subtitle)}</i>")
    parts.append("")
    parts.append(esc(tr(item.get("text", ""), lang)))
    if item.get("contact"):
        parts.append(f"\n📞 {esc(item['contact'])}")
    await call.message.edit_text(
        "\n".join(parts), reply_markup=item_kb(key, item, lang), disable_web_page_preview=True
    )
    await call.answer()


# --- «Рядом со мной» ---

@router.callback_query(F.data == "nearby")
async def nearby_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, "share_location"), request_location=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await call.message.answer(t(lang, "nearby_prompt"), reply_markup=kb)
    await call.answer()


@router.message(F.location)
async def location_handler(message: Message):
    lang = await require_lang_msg(message)
    if not lang:
        return
    lat, lon = message.location.latitude, message.location.longitude
    data = load_data()
    found = []
    for sec in data["sections"].values():
        for item in sec["items"]:
            if item.get("lat") is not None and item.get("lon") is not None:
                d = haversine_km(lat, lon, item["lat"], item["lon"])
                found.append((d, tr(sec["title"], lang), item))
    found.sort(key=lambda x: x[0])
    await message.answer(t(lang, "searching"), reply_markup=ReplyKeyboardRemove())
    if not found:
        await message.answer(t(lang, "no_places"), reply_markup=main_menu(data, lang))
        return
    lines = [f"<b>{esc(t(lang, 'nearest'))}</b>\n"]
    for d, sec_title, item in found[:5]:
        if d >= 1:
            dist = f"{d:.1f} {t(lang, 'km')}"
        else:
            dist = f"{int(d * 1000)} {t(lang, 'm')}"
        lines.append(
            f"• <b>{esc(tr(item['title'], lang))}</b> ({esc(sec_title)}), {dist}\n"
            f"  <a href=\"{map_link(item['lat'], item['lon'])}\">{esc(t(lang, 'on_map'))}</a>"
        )
    await message.answer(
        "\n".join(lines), reply_markup=main_menu(data, lang), disable_web_page_preview=True
    )


# --- Пожертвования ---

@router.callback_query(F.data == "donate")
async def donate_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    rows = []
    if DONATE_URL:
        rows.append([InlineKeyboardButton(text=t(lang, "donate_open"), url=DONATE_URL)])
    rows.append(back_to_menu(lang))
    await call.message.edit_text(
        esc(t(lang, "donate_text")), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.message()
async def fallback(message: Message):
    lang = await require_lang_msg(message)
    if lang:
        await message.answer(t(lang, "fallback"), reply_markup=main_menu(load_data(), lang))


async def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "Не найден BOT_TOKEN. Создайте файл .env (по образцу .env.example) "
            "и впишите туда токен от @BotFather."
        )
    logging.basicConfig(level=logging.INFO)

    # Обновляем структуру базы данных (с резервной копией, если база уже есть)
    await asyncio.to_thread(run_migrations)

    # Настройки сети. PROXY_URL (необязательно) задаётся в .env
    session = AiohttpSession(proxy=PROXY_URL or None, timeout=120)
    session._connector_init["family"] = socket.AF_INET  # только IPv4
    bot = Bot(
        BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
