"""Админка в Telegram. Доступна только пользователям из ADMIN_IDS.

Часть 1: добавление карточки по шагам, список карточек, смена статуса.
"""
import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.config import ADMIN_IDS
from app.db.models import STATUS_DRAFT, STATUS_HIDDEN, STATUS_VERIFIED
from app.db.queries import (
    create_object,
    get_categories,
    get_object_admin,
    get_regions,
    list_objects_admin,
    set_object_status,
)
from app.i18n import tr

router = Router()
# Все обработчики этого файла работают только для администраторов
router.message.filter(F.from_user.id.in_(ADMIN_IDS))
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))

STATUS_LABELS = {
    STATUS_DRAFT: "📝 Черновик",
    STATUS_VERIFIED: "✅ Проверено",
    STATUS_HIDDEN: "🙈 Скрыто",
}
STATUS_ACTIONS = {
    STATUS_VERIFIED: "✅ Опубликовать (проверено)",
    STATUS_DRAFT: "📝 Вернуть в черновики",
    STATUS_HIDDEN: "🙈 Скрыть",
}

# (ключ, подсказка, можно ли пропустить)
FIELDS = [
    ("title_ru", "Название на русском (обязательно)", False),
    ("title_en", "Название на английском", True),
    ("title_hy", "Название на армянском", True),
    ("description_ru", "Описание на русском", True),
    ("description_en", "Описание на английском", True),
    ("description_hy", "Описание на армянском", True),
    ("address_ru", "Адрес (текстом)", True),
]
LANGS = ("ru", "en", "hy")


class AddCard(StatesGroup):
    category = State()
    region = State()
    field = State()
    location = State()


def esc(value) -> str:
    return html.escape(str(value or ""))


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


CANCEL_ROW = [btn("✖️ Отмена", "adm:cancel")]


def menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("➕ Добавить карточку", "adm:add")],
            [btn("📋 Все карточки", "adm:list")],
            [btn("✖️ Закрыть", "adm:close")],
        ]
    )


MENU_TEXT = (
    "<b>Админка</b>\n\n"
    "Новые карточки сохраняются как черновики. Пользователи увидят карточку только "
    "после того, как вы отметите её «проверено»."
)


def category_label(cat: dict) -> str:
    return f"{cat['icon']} {tr(cat['name'], 'ru')}".strip()


# ---------- вход, отмена, закрытие ----------

@router.message(Command("admin"))
async def admin_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(MENU_TEXT, reply_markup=menu_kb())


@router.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Отменено. Админка: /admin")


@router.callback_query(F.data == "adm:menu")
async def menu_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(MENU_TEXT, reply_markup=menu_kb())
    await call.answer()


@router.callback_query(F.data == "adm:cancel")
async def cancel_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(MENU_TEXT, reply_markup=menu_kb())
    await call.answer("Отменено")


@router.callback_query(F.data == "adm:close")
async def close_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Админка закрыта. Открыть снова: /admin")
    await call.answer()


# ---------- добавление карточки ----------

@router.callback_query(F.data == "adm:add")
async def add_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    cats = await get_categories()
    rows = [[btn(category_label(c), f"adm:ac:{c['id']}")] for c in cats]
    rows.append(CANCEL_ROW)
    await state.set_state(AddCard.category)
    await call.message.edit_text(
        "В какой раздел добавить карточку?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(AddCard.category, F.data.startswith("adm:ac:"))
async def add_category(call: CallbackQuery, state: FSMContext):
    await state.update_data(category_id=int(call.data.split(":")[2]), fields={})
    rows = []
    for r in await get_regions():
        prefix = "• " if r["kind"] == "city" else ""
        rows.append([btn(prefix + tr(r["name"], "ru"), f"adm:ar:{r['id']}")])
    rows.append([btn("Без региона", "adm:ar:0")])
    rows.append(CANCEL_ROW)
    await state.set_state(AddCard.region)
    await call.message.edit_text(
        "Выберите регион (город или область):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


def field_text(idx: int) -> str:
    _, prompt, can_skip = FIELDS[idx]
    hint = "\nМожно пропустить." if can_skip else ""
    return f"<b>Шаг {idx + 1} из {len(FIELDS) + 1}</b>\n{esc(prompt)}.{hint}\n\nНапишите ответ сообщением."


def field_kb(idx: int) -> InlineKeyboardMarkup:
    rows = []
    if FIELDS[idx][2]:
        rows.append([btn("⏭ Пропустить", "adm:skip")])
    rows.append(CANCEL_ROW)
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(AddCard.region, F.data.startswith("adm:ar:"))
async def add_region(call: CallbackQuery, state: FSMContext):
    region_id = int(call.data.split(":")[2])
    await state.update_data(region_id=region_id or None, idx=0)
    await state.set_state(AddCard.field)
    await call.message.edit_text(field_text(0), reply_markup=field_kb(0))
    await call.answer()


async def next_step(message: Message, state: FSMContext, idx: int):
    if idx < len(FIELDS):
        await state.update_data(idx=idx)
        await message.answer(field_text(idx), reply_markup=field_kb(idx))
        return
    await state.set_state(AddCard.location)
    await message.answer(
        f"<b>Шаг {len(FIELDS) + 1} из {len(FIELDS) + 1}</b>\n"
        "Место на карте.\n\n"
        "Нажмите скрепку 📎, выберите «Геопозиция», передвиньте метку в нужную точку "
        "и отправьте. Можно пропустить.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("⏭ Пропустить", "adm:skiploc")], CANCEL_ROW]
        ),
    )


@router.message(AddCard.field, F.text, ~F.text.startswith("/"))
async def add_field(message: Message, state: FSMContext):
    data = await state.get_data()
    idx = data["idx"]
    fields = data.get("fields", {})
    fields[FIELDS[idx][0]] = message.text.strip()
    await state.update_data(fields=fields)
    await next_step(message, state, idx + 1)


@router.callback_query(AddCard.field, F.data == "adm:skip")
async def add_skip(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    idx = data["idx"]
    if not FIELDS[idx][2]:
        await call.answer("Это поле обязательно", show_alert=True)
        return
    await call.answer()
    await next_step(call.message, state, idx + 1)


async def finish(message: Message, state: FSMContext, lat: float | None, lon: float | None):
    data = await state.get_data()
    f = data.get("fields", {})

    def collect(prefix: str) -> dict | None:
        result = {code: f[f"{prefix}_{code}"] for code in LANGS if f.get(f"{prefix}_{code}")}
        return result or None

    title = collect("title")
    if not title:
        await state.clear()
        await message.answer("Название не заполнено, карточка не сохранена. Админка: /admin")
        return
    object_id = await create_object(
        category_id=data["category_id"],
        region_id=data.get("region_id"),
        title=title,
        description=collect("description"),
        address=collect("address"),
        lat=lat,
        lon=lon,
    )
    await state.clear()
    card = await get_object_admin(object_id)
    await message.answer(
        "Сохранено как черновик.\n\n" + card_text(card), reply_markup=card_kb(card)
    )


@router.message(AddCard.location, F.location)
async def add_location(message: Message, state: FSMContext):
    await finish(message, state, message.location.latitude, message.location.longitude)


@router.callback_query(AddCard.location, F.data == "adm:skiploc")
async def add_skip_location(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await finish(call.message, state, None, None)


# ---------- список и просмотр ----------

def card_text(card: dict) -> str:
    langs = " ".join(
        f"{code.upper()} {'✅' if card['title'].get(code) else '—'}" for code in LANGS
    )
    lines = [
        f"<b>{esc(tr(card['title'], 'ru'))}</b>",
        f"Статус: {STATUS_LABELS.get(card['status'], card['status'])}",
        f"Раздел: {esc(category_label({'icon': card['category_icon'], 'name': card['category_name']}))}",
    ]
    region = tr(card["region"], "ru")
    if region:
        lines.append(f"Регион: {esc(region)}")
    lines.append(f"Название: {langs}")
    description = tr(card["description"], "ru")
    if description:
        short = description if len(description) <= 300 else description[:300] + "..."
        lines.append(f"\n{esc(short)}")
    address = tr(card["address"], "ru")
    if address:
        lines.append(f"\n🏠 {esc(address)}")
    if card["lat"] is not None and card["lon"] is not None:
        lines.append(f"📍 {card['lat']:.5f}, {card['lon']:.5f}")
    return "\n".join(lines)


def card_kb(card: dict) -> InlineKeyboardMarkup:
    rows = []
    for status in (STATUS_VERIFIED, STATUS_DRAFT, STATUS_HIDDEN):
        if status != card["status"]:
            rows.append([btn(STATUS_ACTIONS[status], f"adm:st:{card['id']}:{status}")])
    rows.append([btn("⬅️ К списку", f"adm:lc:{card['category_key']}")])
    rows.append([btn("⬅️ В админку", "adm:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:list")
async def list_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    cats = await get_categories()
    rows = [[btn(category_label(c), f"adm:lc:{c['key']}")] for c in cats]
    rows.append([btn("⬅️ В админку", "adm:menu")])
    await call.message.edit_text(
        "Какой раздел показать?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:lc:"))
async def list_category(call: CallbackQuery):
    key = call.data.split(":", 2)[2]
    objects = await list_objects_admin(key)
    rows = [
        [
            btn(
                f"{STATUS_LABELS.get(o['status'], '?').split()[0]} {tr(o['title'], 'ru')}",
                f"adm:o:{o['id']}",
            )
        ]
        for o in objects
    ]
    rows.append([btn("⬅️ К разделам", "adm:list")])
    text = "Карточки раздела:\n(📝 черновик, ✅ проверено, 🙈 скрыто)"
    if not objects:
        text = "В этом разделе пока нет карточек."
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:o:"))
async def view_card(call: CallbackQuery):
    card = await get_object_admin(int(call.data.split(":")[2]))
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await call.message.edit_text(card_text(card), reply_markup=card_kb(card))
    await call.answer()


@router.callback_query(F.data.startswith("adm:st:"))
async def change_status(call: CallbackQuery):
    _, _, raw_id, status = call.data.split(":")
    if not await set_object_status(int(raw_id), status):
        await call.answer("Не удалось изменить статус", show_alert=True)
        return
    card = await get_object_admin(int(raw_id))
    await call.message.edit_text(card_text(card), reply_markup=card_kb(card))
    await call.answer("Готово")
