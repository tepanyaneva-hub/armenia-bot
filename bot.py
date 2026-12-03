import asyncio
import html
import json
import logging
import math
import os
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

from app.config import BLOG_URL, BOT_TOKEN, DATA_FILE, DONATE_URL

router = Router()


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

def main_menu(data: dict) -> InlineKeyboardMarkup:
    rows = []
    for key, sec in data["sections"].items():
        rows.append([InlineKeyboardButton(text=sec["title"], callback_data=f"sec:{key}")])
    rows.append([InlineKeyboardButton(text="📍 Что рядом со мной", callback_data="nearby")])
    extra = []
    if BLOG_URL:
        extra.append(InlineKeyboardButton(text="📖 Блог", url=BLOG_URL))
    extra.append(InlineKeyboardButton(text="💛 Поддержать проект", callback_data="donate"))
    rows.append(extra)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu() -> list:
    return [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]


def section_kb(key: str, items: list) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=i["title"], callback_data=f"item:{key}:{i['id']}")]
        for i in items
    ]
    rows.append(back_to_menu())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def item_kb(key: str, item: dict) -> InlineKeyboardMarkup:
    rows = []
    if item.get("link"):
        rows.append([InlineKeyboardButton(text="🔗 Читать подробнее", url=item["link"])])
    if item.get("lat") is not None and item.get("lon") is not None:
        rows.append(
            [InlineKeyboardButton(text="🗺 Открыть на карте", url=map_link(item["lat"], item["lon"]))]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Назад к списку", callback_data=f"sec:{key}")])
    rows.append(back_to_menu())
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- обработчики ----------

WELCOME = (
    "Привет! 👋 Это «Армения изнутри»: бесплатный путеводитель по Гюмри, "
    "Шираку и Лори.\n\nВыберите раздел:"
)


@router.message(CommandStart())
async def start(message: Message):
    await message.answer(WELCOME, reply_markup=main_menu(load_data()))


@router.message(Command("menu"))
async def menu_cmd(message: Message):
    await message.answer("Главное меню:", reply_markup=main_menu(load_data()))


@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    await call.message.edit_text("Главное меню:", reply_markup=main_menu(load_data()))
    await call.answer()


@router.callback_query(F.data.startswith("sec:"))
async def section_cb(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    sec = load_data()["sections"].get(key)
    if not sec:
        await call.answer("Раздел не найден", show_alert=True)
        return
    text = f"<b>{esc(sec['title'])}</b>\n\n{esc(sec.get('intro', ''))}"
    if not sec["items"]:
        text += "\n\nПока здесь пусто. Материалы скоро появятся."
    await call.message.edit_text(text, reply_markup=section_kb(key, sec["items"]))
    await call.answer()


@router.callback_query(F.data.startswith("item:"))
async def item_cb(call: CallbackQuery):
    _, key, item_id = call.data.split(":", 2)
    sec = load_data()["sections"].get(key, {})
    item = next((i for i in sec.get("items", []) if i["id"] == item_id), None)
    if not item:
        await call.answer("Не нашла эту карточку", show_alert=True)
        return
    parts = [f"<b>{esc(item['title'])}</b>"]
    if item.get("subtitle"):
        parts.append(f"<i>{esc(item['subtitle'])}</i>")
    parts.append("")
    parts.append(esc(item.get("text", "")))
    if item.get("contact"):
        parts.append(f"\n📞 {esc(item['contact'])}")
    await call.message.edit_text(
        "\n".join(parts), reply_markup=item_kb(key, item), disable_web_page_preview=True
    )
    await call.answer()


# --- «Рядом со мной» ---

@router.callback_query(F.data == "nearby")
async def nearby_cb(call: CallbackQuery):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📍 Отправить моё местоположение", request_location=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await call.message.answer(
        "Нажмите кнопку ниже, и я покажу ближайшие места.\n"
        "Местоположение я нигде не сохраняю.",
        reply_markup=kb,
    )
    await call.answer()


@router.message(F.location)
async def location_handler(message: Message):
    lat, lon = message.location.latitude, message.location.longitude
    data = load_data()
    found = []
    for sec in data["sections"].values():
        for item in sec["items"]:
            if item.get("lat") is not None and item.get("lon") is not None:
                d = haversine_km(lat, lon, item["lat"], item["lon"])
                found.append((d, sec["title"], item))
    found.sort(key=lambda x: x[0])
    await message.answer("Ищу рядом...", reply_markup=ReplyKeyboardRemove())
    if not found:
        await message.answer(
            "Пока в базе нет мест с координатами. Скоро они появятся.",
            reply_markup=main_menu(data),
        )
        return
    lines = ["<b>Ближайшее к вам:</b>\n"]
    for d, sec_title, item in found[:5]:
        dist = f"{d:.1f} км" if d >= 1 else f"{int(d * 1000)} м"
        lines.append(
            f"• <b>{esc(item['title'])}</b> ({esc(sec_title)}), {dist}\n"
            f"  <a href=\"{map_link(item['lat'], item['lon'])}\">на карте</a>"
        )
    await message.answer(
        "\n".join(lines), reply_markup=main_menu(data), disable_web_page_preview=True
    )


# --- Пожертвования ---

@router.callback_query(F.data == "donate")
async def donate_cb(call: CallbackQuery):
    text = (
        "💛 Путеводитель бесплатный и останется таким. Если он вам помог и хочется "
        "сказать спасибо, можно поддержать проект любой суммой. Это полностью добровольно.\n\n"
        "Деньги идут на хостинг, поездки и новые материалы."
    )
    rows = []
    if DONATE_URL:
        rows.append([InlineKeyboardButton(text="Поддержать", url=DONATE_URL)])
    rows.append(back_to_menu())
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.message()
async def fallback(message: Message):
    await message.answer("Выберите раздел в меню 👇", reply_markup=main_menu(load_data()))


async def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "Не найден BOT_TOKEN. Создайте файл .env (по образцу .env.example) "
            "и впишите туда токен от @BotFather."
        )
    logging.basicConfig(level=logging.INFO)
    # Настройки сети. PROXY_URL (необязательно) задаётся в .env,
    # например: PROXY_URL=http://127.0.0.1:8080
    proxy = os.getenv("PROXY_URL", "").strip() or None
    session = AiohttpSession(proxy=proxy, timeout=120)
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
