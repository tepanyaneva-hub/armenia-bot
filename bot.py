import asyncio
import html
import logging
import math
import socket

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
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

from app.config import BLOG_URL, BOT_TOKEN, DONATE_URL, PROXY_URL
from app.db.migrate import run_migrations
from app.db.queries import (
    get_categories,
    get_category,
    get_counts,
    get_language,
    get_nearby_candidates,
    get_object_card,
    get_objects,
    get_setting,
    set_language,
)
from app.handlers import admin
from app.i18n import LANGUAGES, t, tr
from app.services.backup import backup_loop
from app.services.donate import format_details
from app.services.media import send_photos, send_videos
from app.services.stats import StatsMiddleware

router = Router()

# Номера сообщений с фото и видео, отправленных вместе с карточкой (по чатам).
# При любом нажатии кнопки их удаляем, чтобы они не копились в чате.
MEDIA_MESSAGES: dict[int, list[int]] = {}


class ClearMediaMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        message = getattr(event, "message", None)
        if message is not None:
            for message_id in MEDIA_MESSAGES.pop(message.chat.id, []):
                try:
                    await message.bot.delete_message(message.chat.id, message_id)
                except Exception:
                    pass  # сообщение уже удалено или слишком старое
        return await handler(event, data)


router.callback_query.outer_middleware(ClearMediaMiddleware())

CHOOSE_LANGUAGE = "Выберите язык / Choose your language / Ընտրեք լեզուն"
LANG_BUTTONS = {"ru": "🇷🇺 Русский", "en": "🇬🇧 English", "hy": "🇦🇲 Հայերեն"}
CONTACT_ICONS = {"phone": "📞", "telegram": "✈️", "instagram": "📷", "email": "✉️", "website": "🌐"}
LINK_KINDS = {"map", "blog", "video", "website", "article"}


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


def route_link(stops: list) -> str | None:
    """Ссылка на маршрут через все остановки с координатами (нужно хотя бы две)."""
    points = [f"{s['lat']},{s['lon']}" for s in stops if s["lat"] is not None and s["lon"] is not None]
    if len(points) < 2:
        return None
    return "https://www.google.com/maps/dir/" + "/".join(points)


def label(icon: str, text: str) -> str:
    return f"{icon} {text}".strip()


# ---------- клавиатуры ----------

def lang_picker_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=LANG_BUTTONS[code], callback_data=f"lang:{code}")]
        for code in LANGUAGES
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def main_menu(lang: str) -> InlineKeyboardMarkup:
    rows = []
    for cat in await get_categories():
        rows.append(
            [
                InlineKeyboardButton(
                    text=label(cat["icon"], tr(cat["name"], lang)),
                    callback_data=f"sec:{cat['key']}",
                )
            ]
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


def section_kb(key: str, objects: list, lang: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=tr(o["title"], lang), callback_data=f"item:{key}:{o['id']}"
            )
        ]
        for o in objects
    ]
    rows.append(back_to_menu(lang))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def item_kb(key: str, card: dict, lang: str, back_data: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    for i, stop in enumerate(card.get("stops", []), 1):
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{i}. {tr(stop['title'], lang)}",
                    callback_data=f"stop:{card['id']}:{stop['id']}",
                )
            ]
        )
    route_url = route_link(card.get("stops", []))
    if route_url:
        rows.append([InlineKeyboardButton(text=t(lang, "route_map"), url=route_url)])
    for link in card["links"][:5]:
        url = link["url"]
        if not url.startswith(("http://", "https://")):
            continue
        kind = link["kind"] if link["kind"] in LINK_KINDS else "other"
        text = tr(link["title"], lang) or t(lang, f"link_{kind}")
        rows.append([InlineKeyboardButton(text=text, url=url)])
    if card["lat"] is not None and card["lon"] is not None:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t(lang, "open_map"), url=map_link(card["lat"], card["lon"])
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text=t(lang, "back_list"), callback_data=back_data or f"sec:{key}")]
    )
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
    await message.answer(t(lang, "welcome"), reply_markup=await main_menu(lang))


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
    await call.message.edit_text(t(code, "welcome"), reply_markup=await main_menu(code))
    await call.answer()


# ---------- меню и разделы ----------

@router.message(Command("menu"))
async def menu_cmd(message: Message):
    lang = await require_lang_msg(message)
    if lang:
        await message.answer(t(lang, "main_menu"), reply_markup=await main_menu(lang))


@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    await call.message.edit_text(t(lang, "main_menu"), reply_markup=await main_menu(lang))
    await call.answer()


@router.callback_query(F.data.startswith("sec:"))
async def section_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    key = call.data.split(":", 1)[1]
    cat = await get_category(key)
    if not cat:
        await call.answer(t(lang, "section_not_found"), show_alert=True)
        return
    objects = await get_objects(key)
    title = label(cat["icon"], tr(cat["name"], lang))
    text = f"<b>{esc(title)}</b>\n\n{esc(tr(cat['intro'], lang))}"
    if not objects:
        text += f"\n\n{esc(t(lang, 'empty_section'))}"
    await call.message.edit_text(text, reply_markup=section_kb(key, objects, lang))
    await call.answer()


@router.callback_query(F.data.startswith("item:"))
async def item_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    try:
        _, key, raw_id = call.data.split(":", 2)
        card = await get_object_card(int(raw_id))
    except ValueError:
        card = None
    if not card:
        await call.answer(t(lang, "card_not_found"), show_alert=True)
        return
    await show_card(call, lang, key, card)


async def show_card(
    call: CallbackQuery, lang: str, key: str, card: dict, back_data: str | None = None
) -> None:
    parts = [f"<b>{esc(tr(card['title'], lang))}</b>"]
    subtitle = tr(card["subtitle"], lang)
    if subtitle:
        parts.append(f"<i>{esc(subtitle)}</i>")
    region = tr(card["region"], lang)
    if region:
        parts.append(f"📍 {esc(region)}")
    description = tr(card["description"], lang)
    if description:
        parts.append("")
        parts.append(esc(description))
    address = tr(card["address"], lang)
    if address:
        parts.append(f"\n🏠 {esc(address)}")
    if card["contacts"]:
        parts.append("")
        for c in card["contacts"]:
            parts.append(f"{CONTACT_ICONS.get(c['kind'], '•')} {esc(c['value'])}")
    if card.get("stops"):
        parts.append("")
        parts.append(f"🧭 {esc(t(lang, 'stops_title'))}")
    text = "\n".join(parts)
    if card["photos"] or card["videos"]:
        # Фото (альбомом) и видео отправляем сначала, а текст с кнопками отдельным сообщением под ними
        ids = await send_photos(call.message, card["photos"])
        ids += await send_videos(call.message, card["videos"])
        await call.message.answer(
            text, reply_markup=item_kb(key, card, lang, back_data), disable_web_page_preview=True
        )
        MEDIA_MESSAGES[call.message.chat.id] = ids
        try:
            await call.message.delete()  # убираем старое сообщение со списком
        except Exception:
            pass
    else:
        await call.message.edit_text(
            text, reply_markup=item_kb(key, card, lang, back_data), disable_web_page_preview=True
        )
    await call.answer()


@router.callback_query(F.data.startswith("stop:"))
async def stop_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    try:
        _, raw_route, raw_place = call.data.split(":")
        route = await get_object_card(int(raw_route))
        card = await get_object_card(int(raw_place))
    except ValueError:
        route = card = None
    if not route or not card:
        await call.answer(t(lang, "card_not_found"), show_alert=True)
        return
    back = f"item:{route['category_key']}:{route['id']}"
    await show_card(call, lang, card["category_key"], card, back_data=back)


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


RADIUS_OPTIONS = (1, 5, 20, 0)  # километры, 0 = любое расстояние


def nearby_callback(lat: float, lon: float, cat: str, radius: int) -> str:
    """Координаты зашиты в кнопку, на сервере они не сохраняются."""
    return f"nb:{lat:.4f}:{lon:.4f}:{cat}:{radius}"


async def nearby_view(lat: float, lon: float, cat: str, radius: int, lang: str):
    categories = await get_categories()
    found = []
    for obj in await get_nearby_candidates():
        if cat != "all" and obj["category_key"] != cat:
            continue
        d = haversine_km(lat, lon, obj["lat"], obj["lon"])
        if radius and d > radius:
            continue
        found.append((d, obj))
    found.sort(key=lambda x: x[0])

    rows = []
    if not found:
        text = esc(t(lang, "nearby_empty_filter"))
    else:
        lines = [f"<b>{esc(t(lang, 'nearest'))}</b>\n"]
        for i, (d, obj) in enumerate(found[:5], 1):
            if d >= 1:
                dist = f"{d:.1f} {t(lang, 'km')}"
            else:
                dist = f"{int(d * 1000)} {t(lang, 'm')}"
            title = tr(obj["title"], lang)
            cat_label = label(obj["category_icon"], tr(obj["category_name"], lang))
            lines.append(
                f"{i}. <b>{esc(title)}</b> ({esc(cat_label)}), {dist}\n"
                f"   <a href=\"{map_link(obj['lat'], obj['lon'])}\">{esc(t(lang, 'on_map'))}</a>"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{i}. {title}",
                        callback_data=f"item:{obj['category_key']}:{obj['id']}",
                    )
                ]
            )
        text = "\n".join(lines)

    # Фильтр по типу объектов
    cat_row = [
        InlineKeyboardButton(
            text=("✓ " if cat == "all" else "") + t(lang, "filter_all"),
            callback_data=nearby_callback(lat, lon, "all", radius),
        )
    ]
    for c in categories:
        cat_row.append(
            InlineKeyboardButton(
                text=("✓ " if cat == c["key"] else "") + label(c["icon"], tr(c["name"], lang)),
                callback_data=nearby_callback(lat, lon, c["key"], radius),
            )
        )
    for i in range(0, len(cat_row), 2):
        rows.append(cat_row[i : i + 2])

    # Фильтр по расстоянию
    radius_row = []
    for r in RADIUS_OPTIONS:
        name = f"{r} {t(lang, 'km')}" if r else t(lang, "radius_any")
        radius_row.append(
            InlineKeyboardButton(
                text=("✓ " if radius == r else "") + name,
                callback_data=nearby_callback(lat, lon, cat, r),
            )
        )
    for i in range(0, len(radius_row), 2):
        rows.append(radius_row[i : i + 2])

    rows.append(back_to_menu(lang))
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.location)
async def location_handler(message: Message):
    lang = await require_lang_msg(message)
    if not lang:
        return
    lat, lon = message.location.latitude, message.location.longitude
    await message.answer(t(lang, "searching"), reply_markup=ReplyKeyboardRemove())
    if not await get_nearby_candidates():
        await message.answer(t(lang, "no_places"), reply_markup=await main_menu(lang))
        return
    text, kb = await nearby_view(lat, lon, "all", 0, lang)
    await message.answer(text, reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("nb:"))
async def nearby_filter_cb(call: CallbackQuery):
    lang = await require_lang_cb(call)
    if not lang:
        return
    try:
        _, raw_lat, raw_lon, cat, raw_radius = call.data.split(":")
        lat, lon, radius = float(raw_lat), float(raw_lon), int(raw_radius)
    except ValueError:
        await call.answer()
        return
    text, kb = await nearby_view(lat, lon, cat, radius, lang)
    try:
        await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    except Exception:
        pass  # то же самое содержимое: Telegram не даёт изменить сообщение на такое же
    await call.answer()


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
    text = esc(t(lang, "donate_text"))
    details = tr(await get_setting("donate_details") or {}, lang)
    if details:
        text += "\n\n" + format_details(details)
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.message()
async def fallback(message: Message):
    lang = await require_lang_msg(message)
    if lang:
        await message.answer(t(lang, "fallback"), reply_markup=await main_menu(lang))


async def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "Не найден BOT_TOKEN. Создайте файл .env (по образцу .env.example) "
            "и впишите туда токен от @BotFather."
        )
    logging.basicConfig(level=logging.INFO)

    # Обновляем структуру базы данных (с резервной копией, если база уже есть)
    await asyncio.to_thread(run_migrations)
    counts = await get_counts()
    logging.info(
        "База данных: регионов %s, категорий %s, объектов %s (проверенных %s)",
        counts["regions"], counts["categories"], counts["objects"], counts["verified"],
    )

    # Настройки сети. PROXY_URL (необязательно) задаётся в .env
    session = AiohttpSession(proxy=PROXY_URL or None, timeout=120)
    session._connector_init["family"] = socket.AF_INET  # только IPv4
    bot = Bot(
        BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.message.outer_middleware(StatsMiddleware())
    dp.callback_query.outer_middleware(StatsMiddleware())
    dp.include_router(admin.router)  # админка должна идти первой
    dp.include_router(router)
    backup_task = asyncio.create_task(backup_loop(bot))  # ежедневные копии базы
    try:
        await dp.start_polling(bot)
    finally:
        backup_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
