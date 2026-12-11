"""Админка в Telegram. Доступна только пользователям из ADMIN_IDS.

Часть 1: добавление карточки по шагам, список карточек, смена статуса.
"""
import asyncio
import html

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app.config import ADMIN_IDS
from app.db.models import STATUS_DRAFT, STATUS_HIDDEN, STATUS_VERIFIED
from app.db.queries import (
    delete_object,
    get_event_totals,
    get_titles,
    get_user_stats,
    add_route_stop,
    delete_route_stop,
    get_route_stops_admin,
    move_route_stop,
    get_setting,
    set_setting,
    add_video,
    delete_all_videos,
    delete_last_video,
    get_video_ids,
    add_contact,
    add_link,
    delete_contact,
    delete_link,
    get_contacts_admin,
    get_links_admin,
    toggle_contact_consent,
    add_photo,
    delete_all_photos,
    delete_last_photo,
    get_photo_ids,
    create_object,
    get_categories,
    get_object_admin,
    get_regions,
    list_objects_admin,
    set_object_location,
    set_object_region,
    set_object_status,
    set_object_text,
)
from app.i18n import tr
from app.services.backup import backup_database, prune, zip_media
from app.services.donate import format_details
from app.services.media import (
    delete_local_files,
    save_local_copy,
    save_local_video,
    send_photos,
    send_videos,
)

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


class AddContact(StatesGroup):
    kind = State()
    value = State()
    consent = State()
    note = State()


class AddLink(StatesGroup):
    kind = State()
    url = State()
    title = State()


class EditDonate(StatesGroup):
    text = State()


class AddVideo(StatesGroup):
    waiting = State()


class AddPhoto(StatesGroup):
    waiting = State()


class EditCard(StatesGroup):
    text = State()
    location = State()


# код поля -> (поле в базе, язык, подпись)
EDIT_FIELDS = {
    "tru": ("title", "ru", "Название (RU)"),
    "ten": ("title", "en", "Название (EN)"),
    "thy": ("title", "hy", "Название (HY)"),
    "dru": ("description", "ru", "Описание (RU)"),
    "den": ("description", "en", "Описание (EN)"),
    "dhy": ("description", "hy", "Описание (HY)"),
    "adr": ("address", "ru", "Адрес"),
}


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
            [btn("📊 Статистика", "adm:stats:30")],
            [btn("💛 Поддержка проекта", "adm:don")],
            [btn("💾 Резервная копия", "adm:backup")],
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
    desc_langs = " ".join(
        f"{code.upper()} {'✅' if card['description'].get(code) else '—'}" for code in LANGS
    )
    lines.append(f"Описание: {desc_langs}")
    lines.append(f"Фото: {card.get('photo_count', 0)}, видео: {card.get('video_count', 0)}")
    lines.append(
        f"Контакты: {card.get('contact_count', 0)} "
        f"(показываются: {card.get('contact_public', 0)})"
    )
    lines.append(f"Ссылки: {card.get('link_count', 0)}")
    if card.get("category_key") == "routes":
        lines.append(f"Остановки: {card.get('stop_count', 0)}")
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
    rows = [
        [
            btn("✏️ Изменить", f"adm:e:{card['id']}"),
            btn(
                f"📷 Фото и видео ({card.get('photo_count', 0)}+{card.get('video_count', 0)})",
                f"adm:p:{card['id']}",
            ),
        ],
        [
            btn(f"📞 Контакты ({card.get('contact_count', 0)})", f"adm:c:{card['id']}"),
            btn(f"🔗 Ссылки ({card.get('link_count', 0)})", f"adm:l:{card['id']}"),
        ],
    ]
    if card.get("category_key") == "routes":
        rows.append([btn(f"🧭 Остановки ({card.get('stop_count', 0)})", f"adm:s:{card['id']}")])
    for status in (STATUS_VERIFIED, STATUS_DRAFT, STATUS_HIDDEN):
        if status != card["status"]:
            rows.append([btn(STATUS_ACTIONS[status], f"adm:st:{card['id']}:{status}")])
    rows.append([btn("🗑 Удалить навсегда", f"adm:dx:{card['id']}")])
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


# ---------- редактирование карточки ----------

def edit_menu_kb(object_id: int) -> InlineKeyboardMarkup:
    def b(label: str, code: str) -> InlineKeyboardButton:
        return btn(label, f"adm:ef:{object_id}:{code}")

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [b("Назв. RU", "tru"), b("Назв. EN", "ten"), b("Назв. HY", "thy")],
            [b("Опис. RU", "dru"), b("Опис. EN", "den"), b("Опис. HY", "dhy")],
            [b("Адрес", "adr"), b("Место на карте", "loc"), b("Регион", "reg")],
            [btn("⬅️ К карточке", f"adm:o:{object_id}")],
        ]
    )


async def send_card(message: Message, object_id: int, prefix: str):
    card = await get_object_admin(object_id)
    if not card:
        await message.answer("Карточка не найдена. Админка: /admin")
        return
    await message.answer(f"{prefix}\n\n{card_text(card)}", reply_markup=card_kb(card))


@router.callback_query(F.data.startswith("adm:e:"))
async def edit_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    object_id = int(call.data.split(":")[2])
    card = await get_object_admin(object_id)
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await call.message.edit_text(
        f"<b>{esc(tr(card['title'], 'ru'))}</b>\n\nЧто изменить?",
        reply_markup=edit_menu_kb(object_id),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:ef:"))
async def edit_field(call: CallbackQuery, state: FSMContext):
    _, _, raw_id, code = call.data.split(":")
    object_id = int(raw_id)
    card = await get_object_admin(object_id)
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await state.clear()
    back = [btn("⬅️ Отмена", f"adm:e:{object_id}")]

    if code == "reg":
        rows = []
        for r in await get_regions():
            prefix = "• " if r["kind"] == "city" else ""
            rows.append([btn(prefix + tr(r["name"], "ru"), f"adm:er:{object_id}:{r['id']}")])
        rows.append([btn("Без региона", f"adm:er:{object_id}:0")])
        rows.append(back)
        await call.message.edit_text(
            "Выберите регион:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )
    elif code == "loc":
        await state.set_state(EditCard.location)
        await state.update_data(object_id=object_id)
        current = "не задано"
        if card["lat"] is not None and card["lon"] is not None:
            current = f"{card['lat']:.5f}, {card['lon']:.5f}"
        await call.message.edit_text(
            f"<b>Место на карте</b>\nСейчас: {current}\n\n"
            "Нажмите скрепку 📎, выберите «Геопозиция», передвиньте метку в нужную точку "
            "и отправьте.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[btn("🗑 Очистить", f"adm:ec:{object_id}:loc")], back]
            ),
        )
    elif code in EDIT_FIELDS:
        kind, lang, label = EDIT_FIELDS[code]
        await state.set_state(EditCard.text)
        await state.update_data(object_id=object_id, code=code)
        current = card[kind].get(lang) or "—"
        if len(current) > 500:
            current = current[:500] + "..."
        rows = []
        if code != "tru":
            rows.append([btn("🗑 Очистить", f"adm:ec:{object_id}:{code}")])
        rows.append(back)
        await call.message.edit_text(
            f"<b>{esc(label)}</b>\nСейчас: {esc(current)}\n\nНапишите новый текст сообщением.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
    else:
        await call.answer()
        return
    await call.answer()


@router.message(EditCard.text, F.text, ~F.text.startswith("/"))
async def edit_text_value(message: Message, state: FSMContext):
    data = await state.get_data()
    kind, lang, _ = EDIT_FIELDS[data["code"]]
    await set_object_text(data["object_id"], kind, lang, message.text.strip())
    await state.clear()
    await send_card(message, data["object_id"], "Сохранено.")


@router.message(EditCard.location, F.location)
async def edit_location_value(message: Message, state: FSMContext):
    data = await state.get_data()
    await set_object_location(
        data["object_id"], message.location.latitude, message.location.longitude
    )
    await state.clear()
    await send_card(message, data["object_id"], "Сохранено.")


@router.callback_query(F.data.startswith("adm:ec:"))
async def edit_clear(call: CallbackQuery, state: FSMContext):
    _, _, raw_id, code = call.data.split(":")
    object_id = int(raw_id)
    await state.clear()
    if code == "loc":
        ok = await set_object_location(object_id, None, None)
    elif code in EDIT_FIELDS:
        kind, lang, _ = EDIT_FIELDS[code]
        ok = await set_object_text(object_id, kind, lang, None)
    else:
        ok = False
    if not ok:
        await call.answer("Не удалось очистить (название не может быть пустым)", show_alert=True)
        return
    card = await get_object_admin(object_id)
    await call.message.edit_text("Очищено.\n\n" + card_text(card), reply_markup=card_kb(card))
    await call.answer()


@router.callback_query(F.data.startswith("adm:er:"))
async def edit_region(call: CallbackQuery, state: FSMContext):
    _, _, raw_id, raw_region = call.data.split(":")
    object_id = int(raw_id)
    await state.clear()
    await set_object_region(object_id, int(raw_region) or None)
    card = await get_object_admin(object_id)
    await call.message.edit_text("Сохранено.\n\n" + card_text(card), reply_markup=card_kb(card))
    await call.answer()


# ---------- фото ----------

def photo_menu_kb(object_id: int, count: int, video_count: int = 0) -> InlineKeyboardMarkup:
    rows = [[btn("➕ Добавить фото", f"adm:pa:{object_id}")]]
    if count:
        rows.append([btn("👁 Показать фото", f"adm:pv:{object_id}")])
        rows.append(
            [
                btn("🗑 Удалить последнее", f"adm:pd:{object_id}"),
                btn("🗑 Удалить все", f"adm:px:{object_id}"),
            ]
        )
    rows.append([btn("🎬 Добавить видео", f"adm:va:{object_id}")])
    if video_count:
        rows.append(
            [
                btn("🎞 Показать видео", f"adm:vv:{object_id}"),
                btn("🗑 Удалить последнее видео", f"adm:vd:{object_id}"),
            ]
        )
    rows.append([btn("⬅️ К карточке", f"adm:o:{object_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def photo_menu_text(card: dict) -> str:
    return (
        f"<b>{esc(tr(card['title'], 'ru'))}</b>\n"
        f"Фото в карточке: {card['photo_count']}\n"
        f"Видео в карточке: {card.get('video_count', 0)}\n"
        "Первое фото считается главным. Пользователи видят до 10 фото."
    )


@router.callback_query(F.data.startswith("adm:p:"))
async def photo_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    card = await get_object_admin(int(call.data.split(":")[2]))
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await call.message.edit_text(
        photo_menu_text(card), reply_markup=photo_menu_kb(card["id"], card["photo_count"], card.get("video_count", 0))
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:pa:"))
async def photo_add_start(call: CallbackQuery, state: FSMContext):
    object_id = int(call.data.split(":")[2])
    await state.clear()
    await state.set_state(AddPhoto.waiting)
    await state.update_data(object_id=object_id, last_group=None)
    await call.message.edit_text(
        "Отправьте фото сообщением. Можно сразу несколько.\n"
        "Отправляйте именно как <b>фото</b>, а не как файл. Когда закончите, нажмите «Готово».",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("✅ Готово", f"adm:pdone:{object_id}")]]
        ),
    )
    await call.answer()


@router.message(AddPhoto.waiting, F.photo)
async def photo_add(message: Message, state: FSMContext):
    data = await state.get_data()
    object_id = data["object_id"]
    file_id = message.photo[-1].file_id  # самый большой размер
    uid = await add_photo(object_id, file_id)
    await save_local_copy(message.bot, file_id, uid)

    # Если фото пришли альбомом, отвечаем один раз, а не на каждое
    group = message.media_group_id
    if group and group == data.get("last_group"):
        return
    await state.update_data(last_group=group)
    await message.answer(
        "✅ Фото добавлено. Можно отправить ещё или нажать «Готово».",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("✅ Готово", f"adm:pdone:{object_id}")]]
        ),
    )


@router.message(AddPhoto.waiting, F.document)
async def photo_as_file(message: Message):
    await message.answer(
        "Это файл, а не фото. Отправьте картинку как обычное фото "
        "(без галочки «Отправить как файл»)."
    )


@router.callback_query(F.data.startswith("adm:pdone:"))
async def photo_done(call: CallbackQuery, state: FSMContext):
    await state.clear()
    card = await get_object_admin(int(call.data.split(":")[2]))
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await call.message.edit_text(card_text(card), reply_markup=card_kb(card))
    await call.answer("Готово")


@router.callback_query(F.data.startswith("adm:pv:"))
async def photo_preview(call: CallbackQuery):
    file_ids = await get_photo_ids(int(call.data.split(":")[2]))
    if not file_ids:
        await call.answer("Фото пока нет", show_alert=True)
        return
    await send_photos(call.message, file_ids)
    await call.answer()


@router.callback_query(F.data.startswith("adm:pd:"))
async def photo_delete_last(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    ok = await delete_last_photo(object_id)
    card = await get_object_admin(object_id)
    await call.message.edit_text(
        photo_menu_text(card), reply_markup=photo_menu_kb(object_id, card["photo_count"], card.get("video_count", 0))
    )
    await call.answer("Удалено" if ok else "Фото нет")


@router.callback_query(F.data.startswith("adm:px:"))
async def photo_delete_all_ask(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    await call.message.edit_text(
        "Удалить все фото из этой карточки?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [btn("🗑 Да, удалить все", f"adm:pxy:{object_id}")],
                [btn("⬅️ Нет, назад", f"adm:p:{object_id}")],
            ]
        ),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:pxy:"))
async def photo_delete_all(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    await delete_all_photos(object_id)
    card = await get_object_admin(object_id)
    await call.message.edit_text(
        photo_menu_text(card), reply_markup=photo_menu_kb(object_id, card["photo_count"], card.get("video_count", 0))
    )
    await call.answer("Удалено")


# ---------- контакты ----------

CONTACT_KINDS = {
    "phone": "📞 Телефон",
    "telegram": "✈️ Telegram",
    "instagram": "📷 Instagram",
    "email": "✉️ Email",
    "website": "🌐 Сайт",
    "other": "• Другое",
}
CONTACT_ICONS = {key: label.split()[0] for key, label in CONTACT_KINDS.items()}


async def contacts_view(object_id: int, prefix: str = ""):
    card = await get_object_admin(object_id)
    contacts = await get_contacts_admin(object_id)
    lines = [
        f"<b>Контакты: {esc(tr(card['title'], 'ru'))}</b>",
        "Пользователям показываются только контакты с отметкой «владелец разрешил».",
        "",
    ]
    rows = []
    if not contacts:
        lines.append("Контактов пока нет.")
    for i, c in enumerate(contacts, 1):
        status = "✅ показывается" if c["consent_given"] else "🔒 скрыт"
        icon = CONTACT_ICONS.get(c["kind"], "•")
        lines.append(f"{i}. {icon} {esc(c['value'])}: {status}")
        if c["consent_note"]:
            lines.append(f"    <i>{esc(c['consent_note'])}</i>")
        rows.append(
            [
                btn(f"{i}. 👁 показ вкл/выкл", f"adm:ct:{c['id']}"),
                btn(f"{i}. 🗑 удалить", f"adm:cd:{c['id']}"),
            ]
        )
    rows.append([btn("➕ Добавить контакт", f"adm:ca:{object_id}")])
    rows.append([btn("⬅️ К карточке", f"adm:o:{object_id}")])
    text = "\n".join(lines)
    if prefix:
        text = f"{prefix}\n\n{text}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("adm:c:"))
async def contacts_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    object_id = int(call.data.split(":")[2])
    if not await get_object_admin(object_id):
        await call.answer("Карточка не найдена", show_alert=True)
        return
    text, kb = await contacts_view(object_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:ca:"))
async def contact_add_start(call: CallbackQuery, state: FSMContext):
    object_id = int(call.data.split(":")[2])
    await state.clear()
    await state.set_state(AddContact.kind)
    await state.update_data(object_id=object_id)
    items = list(CONTACT_KINDS.items())
    rows = [
        [btn(items[i][1], f"adm:ck:{items[i][0]}"), btn(items[i + 1][1], f"adm:ck:{items[i + 1][0]}")]
        for i in range(0, len(items), 2)
    ]
    rows.append([btn("⬅️ Отмена", f"adm:c:{object_id}")])
    await call.message.edit_text(
        "Какой это контакт?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(AddContact.kind, F.data.startswith("adm:ck:"))
async def contact_kind(call: CallbackQuery, state: FSMContext):
    kind = call.data.split(":")[2]
    if kind not in CONTACT_KINDS:
        await call.answer()
        return
    data = await state.get_data()
    await state.update_data(kind=kind)
    await state.set_state(AddContact.value)
    await call.message.edit_text(
        f"{CONTACT_KINDS[kind]}\nНапишите сам контакт сообщением "
        "(номер телефона, @имя, адрес почты или ссылку).",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("⬅️ Отмена", f"adm:c:{data['object_id']}")]]
        ),
    )
    await call.answer()


@router.message(AddContact.value, F.text, ~F.text.startswith("/"))
async def contact_value(message: Message, state: FSMContext):
    await state.update_data(value=message.text.strip()[:255])
    await state.set_state(AddContact.consent)
    data = await state.get_data()
    await message.answer(
        "Владелец разрешил показывать этот контакт пользователям бота?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [btn("✅ Да, разрешил(а)", "adm:cy:1")],
                [btn("🔒 Нет, пока не показывать", "adm:cy:0")],
                [btn("⬅️ Отмена", f"adm:c:{data['object_id']}")],
            ]
        ),
    )


async def save_contact(state: FSMContext, consent: bool, note: str | None) -> int:
    data = await state.get_data()
    await add_contact(data["object_id"], data["kind"], data["value"], consent, note)
    await state.clear()
    return data["object_id"]


@router.callback_query(AddContact.consent, F.data.startswith("adm:cy:"))
async def contact_consent(call: CallbackQuery, state: FSMContext):
    if call.data.split(":")[2] == "1":
        await state.set_state(AddContact.note)
        data = await state.get_data()
        await call.message.edit_text(
            "Где и как владелец разрешил? Например: «в переписке 12.03». "
            "Эта заметка видна только вам.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[btn("⏭ Пропустить", "adm:cx:1")]]
            ),
        )
    else:
        object_id = await save_contact(state, False, None)
        text, kb = await contacts_view(object_id, "Сохранено (пока скрыт).")
        await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.message(AddContact.note, F.text, ~F.text.startswith("/"))
async def contact_note(message: Message, state: FSMContext):
    object_id = await save_contact(state, True, message.text.strip()[:500])
    text, kb = await contacts_view(object_id, "Сохранено.")
    await message.answer(text, reply_markup=kb)


@router.callback_query(AddContact.note, F.data == "adm:cx:1")
async def contact_note_skip(call: CallbackQuery, state: FSMContext):
    object_id = await save_contact(state, True, None)
    text, kb = await contacts_view(object_id, "Сохранено.")
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:ct:"))
async def contact_toggle(call: CallbackQuery):
    object_id = await toggle_contact_consent(int(call.data.split(":")[2]))
    if object_id is None:
        await call.answer("Контакт не найден", show_alert=True)
        return
    text, kb = await contacts_view(object_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer("Готово")


@router.callback_query(F.data.startswith("adm:cd:"))
async def contact_delete(call: CallbackQuery):
    object_id = await delete_contact(int(call.data.split(":")[2]))
    if object_id is None:
        await call.answer("Контакт не найден", show_alert=True)
        return
    text, kb = await contacts_view(object_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer("Удалено")


# ---------- ссылки ----------

LINK_KINDS = {
    "map": "🗺 Карта",
    "blog": "📖 Блог",
    "video": "🎬 Видео",
    "website": "🌐 Сайт",
    "article": "📄 Статья",
    "other": "🔗 Другое",
}


async def links_view(object_id: int, prefix: str = ""):
    card = await get_object_admin(object_id)
    links = await get_links_admin(object_id)
    lines = [
        f"<b>Ссылки: {esc(tr(card['title'], 'ru'))}</b>",
        "В карточке для пользователей ссылки показываются кнопками.",
        "",
    ]
    rows = []
    if not links:
        lines.append("Ссылок пока нет.")
    for i, x in enumerate(links, 1):
        kind = LINK_KINDS.get(x["kind"], LINK_KINDS["other"])
        title = tr(x["title"], "ru")
        shown = f"{kind} ({esc(title)})" if title else kind
        lines.append(f"{i}. {shown}\n    {esc(x['url'])}")
        rows.append([btn(f"{i}. 🗑 удалить", f"adm:ld:{x['id']}")])
    rows.append([btn("➕ Добавить ссылку", f"adm:la:{object_id}")])
    rows.append([btn("⬅️ К карточке", f"adm:o:{object_id}")])
    text = "\n".join(lines)
    if prefix:
        text = f"{prefix}\n\n{text}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("adm:l:"))
async def links_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    object_id = int(call.data.split(":")[2])
    if not await get_object_admin(object_id):
        await call.answer("Карточка не найдена", show_alert=True)
        return
    text, kb = await links_view(object_id)
    await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await call.answer()


@router.callback_query(F.data.startswith("adm:la:"))
async def link_add_start(call: CallbackQuery, state: FSMContext):
    object_id = int(call.data.split(":")[2])
    await state.clear()
    await state.set_state(AddLink.kind)
    await state.update_data(object_id=object_id)
    items = list(LINK_KINDS.items())
    rows = [
        [btn(items[i][1], f"adm:lk:{items[i][0]}"), btn(items[i + 1][1], f"adm:lk:{items[i + 1][0]}")]
        for i in range(0, len(items), 2)
    ]
    rows.append([btn("⬅️ Отмена", f"adm:l:{object_id}")])
    await call.message.edit_text(
        "Какая это ссылка?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(AddLink.kind, F.data.startswith("adm:lk:"))
async def link_kind(call: CallbackQuery, state: FSMContext):
    kind = call.data.split(":")[2]
    if kind not in LINK_KINDS:
        await call.answer()
        return
    data = await state.get_data()
    await state.update_data(kind=kind)
    await state.set_state(AddLink.url)
    await call.message.edit_text(
        f"{LINK_KINDS[kind]}\nОтправьте адрес ссылки сообщением (например, https://...).",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("⬅️ Отмена", f"adm:l:{data['object_id']}")]]
        ),
    )
    await call.answer()


@router.message(AddLink.url, F.text, ~F.text.startswith("/"))
async def link_url(message: Message, state: FSMContext):
    url = message.text.strip()
    if " " in url or "." not in url:
        await message.answer("Это не похоже на ссылку. Отправьте адрес вида https://...")
        return
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    await state.update_data(url=url[:1000])
    await state.set_state(AddLink.title)
    await message.answer(
        "Подпись на кнопке (по-русски). Например: «Мой пост про этот дом». "
        "Если пропустить, будет стандартная надпись («Блог», «Видео» и т. д.).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[btn("⏭ Пропустить", "adm:lt:1")]]),
    )


async def save_link(state: FSMContext, title: str | None) -> int:
    data = await state.get_data()
    await add_link(data["object_id"], data["kind"], data["url"], {"ru": title} if title else None)
    await state.clear()
    return data["object_id"]


@router.message(AddLink.title, F.text, ~F.text.startswith("/"))
async def link_title(message: Message, state: FSMContext):
    object_id = await save_link(state, message.text.strip()[:60])
    text, kb = await links_view(object_id, "Сохранено.")
    await message.answer(text, reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(AddLink.title, F.data == "adm:lt:1")
async def link_title_skip(call: CallbackQuery, state: FSMContext):
    object_id = await save_link(state, None)
    text, kb = await links_view(object_id, "Сохранено.")
    await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await call.answer()


@router.callback_query(F.data.startswith("adm:ld:"))
async def link_delete(call: CallbackQuery):
    object_id = await delete_link(int(call.data.split(":")[2]))
    if object_id is None:
        await call.answer("Ссылка не найдена", show_alert=True)
        return
    text, kb = await links_view(object_id)
    await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await call.answer("Удалено")


# ---------- резервная копия по запросу ----------

async def do_backup(message: Message) -> None:
    await message.answer("Готовлю резервную копию...")
    db_path = await asyncio.to_thread(backup_database, "manual")
    await asyncio.to_thread(prune, "manual", 5)
    await message.answer_document(
        FSInputFile(db_path),
        caption="💾 База данных: карточки, контакты, ссылки, список фото.",
    )
    media_zip = await asyncio.to_thread(zip_media)
    if media_zip:
        try:
            await message.answer_document(FSInputFile(media_zip), caption="🖼 Копии фото")
        finally:
            media_zip.unlink(missing_ok=True)
    else:
        await message.answer(
            "Копии фото в архив не вошли: их ещё нет или они больше 45 МБ. "
            "Они хранятся на сервере в папке media."
        )


@router.message(Command("backup"))
async def backup_cmd(message: Message):
    await do_backup(message)


@router.callback_query(F.data == "adm:backup")
async def backup_cb(call: CallbackQuery):
    await call.answer("Готовлю копию...")
    await do_backup(call.message)


# ---------- видео ----------

@router.callback_query(F.data.startswith("adm:va:"))
async def video_add_start(call: CallbackQuery, state: FSMContext):
    object_id = int(call.data.split(":")[2])
    await state.clear()
    await state.set_state(AddVideo.waiting)
    await state.update_data(object_id=object_id)
    await call.message.edit_text(
        "Отправьте видео сообщением. Лучше короткое (до 1-2 минут).\n"
        "Отправляйте именно как <b>видео</b>, а не как файл. Когда закончите, нажмите «Готово».\n"
        "Пользователям показываются до 3 видео карточки.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("✅ Готово", f"adm:pdone:{object_id}")]]
        ),
    )
    await call.answer()


@router.message(AddVideo.waiting, F.video)
async def video_add(message: Message, state: FSMContext):
    data = await state.get_data()
    object_id = data["object_id"]
    video = message.video
    uid = await add_video(object_id, video.file_id)
    await save_local_video(message.bot, video.file_id, uid, video.file_size)
    await message.answer(
        "✅ Видео добавлено. Можно отправить ещё или нажать «Готово».",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("✅ Готово", f"adm:pdone:{object_id}")]]
        ),
    )


@router.message(AddVideo.waiting, F.document)
async def video_as_file(message: Message):
    await message.answer(
        "Это файл, а не видео. Отправьте ролик как обычное видео "
        "(без галочки «Отправить как файл»)."
    )


@router.callback_query(F.data.startswith("adm:vv:"))
async def video_preview(call: CallbackQuery):
    file_ids = await get_video_ids(int(call.data.split(":")[2]))
    if not file_ids:
        await call.answer("Видео пока нет", show_alert=True)
        return
    await send_videos(call.message, file_ids)
    await call.answer()


@router.callback_query(F.data.startswith("adm:vd:"))
async def video_delete_last(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    ok = await delete_last_video(object_id)
    card = await get_object_admin(object_id)
    await call.message.edit_text(
        photo_menu_text(card),
        reply_markup=photo_menu_kb(object_id, card["photo_count"], card.get("video_count", 0)),
    )
    await call.answer("Удалено" if ok else "Видео нет")


# ---------- поддержка проекта (реквизиты для пожертвований) ----------

DONATE_KEY = "donate_details"


async def donate_view(prefix: str = ""):
    details = await get_setting(DONATE_KEY) or {}
    lines = [
        "<b>Поддержка проекта</b>",
        "Это реквизиты, которые пользователи видят в разделе «Поддержать проект». "
        "Для каждого языка можно указать свои (например, российскую карту для русского "
        "и армянскую для армянского). Если для языка пусто, показывается русский вариант.",
        "",
    ]
    for code in LANGS:
        text = details.get(code)
        lines.append(f"<b>{code.upper()}:</b> " + (f"\n{format_details(text)}" if text else "не задано"))
        lines.append("")
    rows = [[btn(f"✏️ {code.upper()}", f"adm:dn:{code}") for code in LANGS]]
    rows.append([btn("⬅️ В админку", "adm:menu")])
    text = "\n".join(lines).rstrip()
    if prefix:
        text = f"{prefix}\n\n{text}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:don")
async def donate_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await donate_view()
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:dn:"))
async def donate_edit_start(call: CallbackQuery, state: FSMContext):
    code = call.data.split(":")[2]
    if code not in LANGS:
        await call.answer()
        return
    await state.clear()
    await state.set_state(EditDonate.text)
    await state.update_data(code=code)
    await call.message.edit_text(
        f"<b>Реквизиты для языка {code.upper()}</b>\n\n"
        "Напишите текст сообщением. Например:\n"
        "Карта: `0000 0000 0000 0000`\n"
        "Получатель: Имя Ф.\n\n"
        "Всё, что вы возьмёте в обратные кавычки (`), пользователь сможет скопировать "
        "одним нажатием. Номер карты лучше оформлять так.\n\n"
        "Не указывайте срок действия карты и код CVV.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [btn("🗑 Очистить этот язык", f"adm:dc:{code}")],
                [btn("⬅️ Отмена", "adm:don")],
            ]
        ),
    )
    await call.answer()


@router.message(EditDonate.text, F.text, ~F.text.startswith("/"))
async def donate_save(message: Message, state: FSMContext):
    data = await state.get_data()
    code = data["code"]
    details = await get_setting(DONATE_KEY) or {}
    details[code] = message.text.strip()[:1500]
    await set_setting(DONATE_KEY, details)
    await state.clear()
    text, kb = await donate_view("Сохранено. Так это увидят пользователи, см. ниже.")
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("adm:dc:"))
async def donate_clear(call: CallbackQuery, state: FSMContext):
    code = call.data.split(":")[2]
    await state.clear()
    details = await get_setting(DONATE_KEY) or {}
    details.pop(code, None)
    await set_setting(DONATE_KEY, details or None)
    text, kb = await donate_view("Очищено.")
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


# ---------- остановки маршрута ----------

async def stops_view(route_id: int, prefix: str = ""):
    card = await get_object_admin(route_id)
    stops = await get_route_stops_admin(route_id)
    lines = [
        f"<b>Остановки: {esc(tr(card['title'], 'ru'))}</b>",
        "Порядок в списке = порядок прохождения маршрута. "
        "Пользователи видят только остановки со статусом «проверено».",
        "",
    ]
    rows = []
    if not stops:
        lines.append("Остановок пока нет.")
    for i, st in enumerate(stops, 1):
        mark = STATUS_LABELS.get(st["status"], "?").split()[0]
        lines.append(f"{i}. {mark} {esc(tr(st['title'], 'ru'))}")
        rows.append(
            [
                btn(f"{i} ⬆️", f"adm:su:{st['stop_id']}"),
                btn(f"{i} ⬇️", f"adm:sd:{st['stop_id']}"),
                btn(f"{i} 🗑", f"adm:sx:{st['stop_id']}"),
            ]
        )
    rows.append([btn("➕ Добавить остановку", f"adm:sa:{route_id}")])
    rows.append([btn("⬅️ К карточке", f"adm:o:{route_id}")])
    text = "\n".join(lines)
    if prefix:
        text = f"{prefix}\n\n{text}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("adm:s:"))
async def stops_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    route_id = int(call.data.split(":")[2])
    if not await get_object_admin(route_id):
        await call.answer("Карточка не найдена", show_alert=True)
        return
    text, kb = await stops_view(route_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:sa:"))
async def stop_add_choose_category(call: CallbackQuery):
    route_id = int(call.data.split(":")[2])
    rows = [
        [btn(category_label(c), f"adm:sc:{route_id}:{c['key']}")]
        for c in await get_categories()
        if c["key"] != "routes"
    ]
    rows.append([btn("⬅️ Отмена", f"adm:s:{route_id}")])
    await call.message.edit_text(
        "Из какого раздела выбрать место?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:sc:"))
async def stop_add_choose_place(call: CallbackQuery):
    _, _, raw_route, key = call.data.split(":")
    route_id = int(raw_route)
    objects = await list_objects_admin(key)
    rows = [
        [
            btn(
                f"{STATUS_LABELS.get(o['status'], '?').split()[0]} {tr(o['title'], 'ru')}",
                f"adm:sp:{route_id}:{o['id']}",
            )
        ]
        for o in objects
    ]
    rows.append([btn("⬅️ К разделам", f"adm:sa:{route_id}")])
    text = "Выберите место (📝 черновик, ✅ проверено, 🙈 скрыто):"
    if not objects:
        text = "В этом разделе пока нет карточек."
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:sp:"))
async def stop_add_place(call: CallbackQuery):
    _, _, raw_route, raw_place = call.data.split(":")
    route_id = int(raw_route)
    added = await add_route_stop(route_id, int(raw_place))
    text, kb = await stops_view(route_id, "Остановка добавлена." if added else "Это место уже в маршруте.")
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:su:"))
async def stop_up(call: CallbackQuery):
    route_id = await move_route_stop(int(call.data.split(":")[2]), -1)
    if route_id is None:
        await call.answer("Остановка не найдена", show_alert=True)
        return
    text, kb = await stops_view(route_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:sd:"))
async def stop_down(call: CallbackQuery):
    route_id = await move_route_stop(int(call.data.split(":")[2]), 1)
    if route_id is None:
        await call.answer("Остановка не найдена", show_alert=True)
        return
    text, kb = await stops_view(route_id)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:sx:"))
async def stop_remove(call: CallbackQuery):
    route_id = await delete_route_stop(int(call.data.split(":")[2]))
    if route_id is None:
        await call.answer("Остановка не найдена", show_alert=True)
        return
    text, kb = await stops_view(route_id, "Остановка убрана из маршрута.")
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer("Убрано")


# ---------- удаление карточки насовсем ----------

@router.callback_query(F.data.startswith("adm:dx:"))
async def delete_ask(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    card = await get_object_admin(object_id)
    if not card:
        await call.answer("Карточка не найдена", show_alert=True)
        return
    await call.message.edit_text(
        f"Удалить карточку «{esc(tr(card['title'], 'ru'))}» <b>навсегда</b>?\n\n"
        "Вместе с ней удалятся фото, видео, контакты, ссылки и остановки маршрутов "
        "(из маршрутов это место тоже пропадёт). Если нужно просто убрать карточку из бота, "
        "лучше нажмите «Скрыть».\n\n"
        "Перед удалением бот сохранит копию базы и пришлёт её вам.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [btn("🗑 Да, удалить навсегда", f"adm:dxy:{object_id}")],
                [btn("⬅️ Нет, оставить", f"adm:o:{object_id}")],
            ]
        ),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:dxy:"))
async def delete_do(call: CallbackQuery):
    object_id = int(call.data.split(":")[2])
    if not await get_object_admin(object_id):
        await call.answer("Карточка уже удалена", show_alert=True)
        return
    await call.answer("Удаляю...")
    backup_path = await asyncio.to_thread(backup_database, "before_delete")
    await asyncio.to_thread(prune, "before_delete", 5)
    info = await delete_object(object_id)
    if info:
        await asyncio.to_thread(delete_local_files, info["media_uids"])
    await call.message.edit_text(
        "Карточка удалена. Копия базы перед удалением отправлена ниже.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [btn("⬅️ К списку", f"adm:lc:{info['category_key']}")] if info else [],
                [btn("⬅️ В админку", "adm:menu")],
            ]
        ),
    )
    try:
        await call.message.answer_document(
            FSInputFile(backup_path), caption="💾 Копия базы перед удалением карточки."
        )
    except Exception:
        pass


# ---------- статистика ----------

STATS_PERIODS = {"7": 7, "30": 30, "0": None}
LANGUAGE_NAMES = {"ru": "Русский", "en": "English", "hy": "Հայերեն", None: "ещё не выбрали"}


async def stats_view(period: str):
    days = STATS_PERIODS.get(period, 30)
    label = f"за {days} дн." if days else "за всё время"
    users = await get_user_stats()
    totals = await get_event_totals(days)
    categories = await get_categories()

    lines = [
        f"<b>📊 Статистика</b> ({label})",
        "Ваши собственные нажатия не учитываются.",
        "",
        f"<b>Пользователи:</b> всего {users['total']}",
        f"заходили за сутки: {users['active_1']}, за неделю: {users['active_7']}, "
        f"за месяц: {users['active_30']}",
    ]
    langs = ", ".join(
        f"{LANGUAGE_NAMES.get(code, code)}: {n}"
        for code, n in sorted(users["by_language"].items(), key=lambda x: -x[1])
    )
    if langs:
        lines.append(f"Языки: {langs}")

    sections = sorted(
        (
            (totals.get(f"section:{c['key']}", 0), category_label(c))
            for c in categories
            if totals.get(f"section:{c['key']}", 0)
        ),
        reverse=True,
    )
    if sections:
        lines += ["", "<b>Открывали разделы:</b>"]
        lines += [f"• {esc(name)}: {n}" for n, name in sections]

    card_counts = sorted(
        ((n, int(key.split(":")[1])) for key, n in totals.items() if key.startswith("card:")),
        reverse=True,
    )[:10]
    if card_counts:
        titles = await get_titles([card_id for _, card_id in card_counts])
        lines += ["", "<b>Популярные карточки:</b>"]
        for n, card_id in card_counts:
            title = tr(titles.get(card_id, {}), "ru") or f"№{card_id} (удалена)"
            lines.append(f"• {esc(title)}: {n}")

    lines += [
        "",
        "<b>Другое:</b>",
        f"• запусков бота (/start): {totals.get('start', 0)}",
        f"• нажатий «Что рядом»: {totals.get('nearby', 0)}, поисков по геопозиции: {totals.get('nearby_search', 0)}",
        f"• открывали «Поддержать проект»: {totals.get('donate', 0)}",
    ]
    rows = [
        [
            btn(("✓ " if period == code else "") + name, f"adm:stats:{code}")
            for code, name in (("7", "7 дней"), ("30", "30 дней"), ("0", "Всё время"))
        ],
        [btn("⬅️ В админку", "adm:menu")],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("adm:stats:"))
async def stats_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await stats_view(call.data.split(":")[2])
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception:
        pass  # то же содержимое: Telegram не даёт изменить сообщение на такое же
    await call.answer()
