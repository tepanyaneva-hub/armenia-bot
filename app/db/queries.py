"""Запросы к базе данных.

Публично показываются только объекты со статусом «verified» (проверено),
а контакты только с отметкой «владелец разрешил».
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import (
    STATUS_DRAFT,
    STATUS_HIDDEN,
    STATUS_VERIFIED,
    Category,
    Contact,
    GuideObject,
    Link,
    Media,
    Region,
    RouteStop,
    Setting,
    StatsDaily,
    User,
)
from app.db.session import SessionLocal


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------- пользователи ----------

async def get_language(telegram_id: int) -> str | None:
    """Язык пользователя или None, если он ещё не выбирал."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(User.language).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def set_language(telegram_id: int, language: str) -> None:
    async with SessionLocal() as session:
        result = await session.execute(select(User).where(User.telegram_id == telegram_id))
        user = result.scalar_one_or_none()
        if user is None:
            session.add(User(telegram_id=telegram_id, language=language))
        else:
            user.language = language
            user.updated_at = _now()
        await session.commit()


# ---------- каталог ----------

def _category_dict(c: Category) -> dict:
    return {
        "id": c.id,
        "key": c.key,
        "icon": c.icon or "",
        "name": c.name or {},
        "intro": c.intro or {},
    }


async def get_categories() -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Category)
            .where(Category.is_active.is_(True))
            .order_by(Category.sort_order, Category.id)
        )
        return [_category_dict(c) for c in result.scalars().all()]


async def get_category(key: str) -> dict | None:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Category).where(Category.key == key, Category.is_active.is_(True))
        )
        category = result.scalar_one_or_none()
        return _category_dict(category) if category else None


async def get_objects(category_key: str) -> list[dict]:
    """Проверенные объекты категории для списка."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(GuideObject.id, GuideObject.title)
            .join(Category, GuideObject.category_id == Category.id)
            .where(Category.key == category_key, GuideObject.status == STATUS_VERIFIED)
            .order_by(GuideObject.sort_order, GuideObject.id)
        )
        return [{"id": row.id, "title": row.title or {}} for row in result.all()]


async def get_object_card(object_id: int) -> dict | None:
    """Полная карточка проверенного объекта или None."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(GuideObject).where(
                GuideObject.id == object_id, GuideObject.status == STATUS_VERIFIED
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        category = await session.get(Category, obj.category_id)
        region = await session.get(Region, obj.region_id) if obj.region_id else None
        contacts = (
            await session.execute(
                select(Contact)
                .where(Contact.object_id == obj.id, Contact.consent_given.is_(True))
                .order_by(Contact.sort_order, Contact.id)
            )
        ).scalars().all()
        links = (
            await session.execute(
                select(Link).where(Link.object_id == obj.id).order_by(Link.sort_order, Link.id)
            )
        ).scalars().all()
        photos = (
            await session.execute(
                select(Media.file_ref)
                .where(
                    Media.object_id == obj.id,
                    Media.kind == "photo",
                    Media.permission_confirmed.is_(True),
                )
                .order_by(Media.sort_order, Media.id)
                .limit(10)
            )
        ).scalars().all()
        videos = (
            await session.execute(
                select(Media.file_ref)
                .where(
                    Media.object_id == obj.id,
                    Media.kind == "video",
                    Media.permission_confirmed.is_(True),
                )
                .order_by(Media.sort_order, Media.id)
                .limit(3)
            )
        ).scalars().all()
        stop_rows = (
            await session.execute(
                select(GuideObject.id, GuideObject.title, GuideObject.lat, GuideObject.lon)
                .join(RouteStop, RouteStop.place_id == GuideObject.id)
                .where(RouteStop.route_id == obj.id, GuideObject.status == STATUS_VERIFIED)
                .order_by(RouteStop.position, RouteStop.id)
            )
        ).all()
        return {
            "id": obj.id,
            "stops": [
                {"id": r.id, "title": r.title or {}, "lat": r.lat, "lon": r.lon}
                for r in stop_rows
            ],
            "photos": list(photos),
            "videos": list(videos),
            "category_key": category.key if category else "",
            "title": obj.title or {},
            "subtitle": obj.subtitle or {},
            "description": obj.description or {},
            "address": obj.address or {},
            "lat": obj.lat,
            "lon": obj.lon,
            "region": (region.name or {}) if region else {},
            "contacts": [{"kind": c.kind, "value": c.value} for c in contacts],
            "links": [{"kind": x.kind, "url": x.url, "title": x.title or {}} for x in links],
        }


async def get_nearby_candidates() -> list[dict]:
    """Проверенные объекты с координатами (для «Что рядом»)."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(
                GuideObject.id,
                GuideObject.title,
                GuideObject.lat,
                GuideObject.lon,
                Category.key,
                Category.icon,
                Category.name,
            )
            .join(Category, GuideObject.category_id == Category.id)
            .where(
                GuideObject.status == STATUS_VERIFIED,
                GuideObject.lat.is_not(None),
                GuideObject.lon.is_not(None),
            )
        )
        return [
            {
                "id": r.id,
                "title": r.title or {},
                "lat": r.lat,
                "lon": r.lon,
                "category_key": r.key,
                "category_icon": r.icon or "",
                "category_name": r.name or {},
            }
            for r in result.all()
        ]


async def get_counts() -> dict:
    """Сколько чего в базе (для строки в журнале при запуске)."""
    async with SessionLocal() as session:
        async def count(model, *conditions):
            query = select(func.count(model.id))
            for cond in conditions:
                query = query.where(cond)
            return (await session.execute(query)).scalar_one()

        return {
            "regions": await count(Region),
            "categories": await count(Category),
            "objects": await count(GuideObject),
            "verified": await count(GuideObject, GuideObject.status == STATUS_VERIFIED),
        }


# ---------- админка ----------

async def get_regions() -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Region).where(Region.is_active.is_(True)).order_by(Region.id)
        )
        return [
            {"id": r.id, "kind": r.kind, "parent_id": r.parent_id, "name": r.name or {}}
            for r in result.scalars().all()
        ]


async def create_object(
    *, category_id: int, region_id: int | None, title: dict, description: dict | None,
    address: dict | None, lat: float | None, lon: float | None,
) -> int:
    """Создаёт карточку как черновик и возвращает её номер."""
    async with SessionLocal() as session:
        obj = GuideObject(
            category_id=category_id,
            region_id=region_id,
            title=title,
            description=description,
            address=address,
            lat=lat,
            lon=lon,
            status=STATUS_DRAFT,
        )
        session.add(obj)
        await session.commit()
        return obj.id


async def list_objects_admin(category_key: str) -> list[dict]:
    """Все карточки раздела, в том числе черновики и скрытые."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(GuideObject.id, GuideObject.title, GuideObject.status)
            .join(Category, GuideObject.category_id == Category.id)
            .where(Category.key == category_key)
            .order_by(GuideObject.id)
        )
        return [
            {"id": r.id, "title": r.title or {}, "status": r.status} for r in result.all()
        ]


async def get_object_admin(object_id: int) -> dict | None:
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return None
        category = await session.get(Category, obj.category_id)
        region = await session.get(Region, obj.region_id) if obj.region_id else None
        photo_count = (
            await session.execute(
                select(func.count(Media.id)).where(
                    Media.object_id == obj.id, Media.kind == "photo"
                )
            )
        ).scalar_one()
        video_count = (
            await session.execute(
                select(func.count(Media.id)).where(
                    Media.object_id == obj.id, Media.kind == "video"
                )
            )
        ).scalar_one()
        stop_count = (
            await session.execute(
                select(func.count(RouteStop.id)).where(RouteStop.route_id == obj.id)
            )
        ).scalar_one()
        consent_flags = (
            await session.execute(
                select(Contact.consent_given).where(Contact.object_id == obj.id)
            )
        ).scalars().all()
        link_count = (
            await session.execute(
                select(func.count(Link.id)).where(Link.object_id == obj.id)
            )
        ).scalar_one()
        return {
            "id": obj.id,
            "photo_count": photo_count,
            "video_count": video_count,
            "stop_count": stop_count,
            "contact_count": len(consent_flags),
            "contact_public": sum(1 for flag in consent_flags if flag),
            "link_count": link_count,
            "status": obj.status,
            "category_key": category.key if category else "",
            "category_icon": (category.icon or "") if category else "",
            "category_name": (category.name or {}) if category else {},
            "region": (region.name or {}) if region else {},
            "title": obj.title or {},
            "description": obj.description or {},
            "address": obj.address or {},
            "lat": obj.lat,
            "lon": obj.lon,
        }


async def set_object_status(object_id: int, status: str) -> bool:
    if status not in (STATUS_DRAFT, STATUS_VERIFIED, STATUS_HIDDEN):
        return False
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return False
        obj.status = status
        await session.commit()
        return True


async def set_object_text(object_id: int, field: str, lang: str, value: str | None) -> bool:
    """Меняет (или очищает, если value=None) текст карточки на одном языке.
    field: title, description или address. Название нельзя оставить пустым."""
    if field not in ("title", "description", "address"):
        return False
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return False
        current = dict(getattr(obj, field) or {})
        if value:
            current[lang] = value
        else:
            current.pop(lang, None)
        if field == "title" and not current:
            return False
        setattr(obj, field, current or None)
        await session.commit()
        return True


async def set_object_location(object_id: int, lat: float | None, lon: float | None) -> bool:
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return False
        obj.lat = lat
        obj.lon = lon
        await session.commit()
        return True


async def set_object_region(object_id: int, region_id: int | None) -> bool:
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return False
        obj.region_id = region_id
        await session.commit()
        return True


# ---------- фото (админка) ----------

async def add_photo(object_id: int, file_id: str) -> str:
    """Добавляет фото к карточке (свои снимки: автор и разрешение не запрашиваются).
    Возвращает uid записи."""
    async with SessionLocal() as session:
        count = (
            await session.execute(
                select(func.count(Media.id)).where(
                    Media.object_id == object_id, Media.kind == "photo"
                )
            )
        ).scalar_one()
        media = Media(
            object_id=object_id,
            kind="photo",
            storage="telegram",
            file_ref=file_id,
            permission_confirmed=True,
            is_cover=(count == 0),
            sort_order=count,
        )
        session.add(media)
        await session.commit()
        return media.uid


async def get_photo_ids(object_id: int) -> list[str]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media.file_ref)
            .where(Media.object_id == object_id, Media.kind == "photo")
            .order_by(Media.sort_order, Media.id)
            .limit(10)
        )
        return list(result.scalars().all())


async def delete_last_photo(object_id: int) -> bool:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media)
            .where(Media.object_id == object_id, Media.kind == "photo")
            .order_by(Media.sort_order.desc(), Media.id.desc())
            .limit(1)
        )
        media = result.scalar_one_or_none()
        if media is None:
            return False
        await session.delete(media)
        await session.commit()
        return True


async def delete_all_photos(object_id: int) -> int:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media).where(Media.object_id == object_id, Media.kind == "photo")
        )
        items = result.scalars().all()
        for item in items:
            await session.delete(item)
        await session.commit()
        return len(items)


# ---------- контакты и ссылки (админка) ----------

async def get_contacts_admin(object_id: int) -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Contact).where(Contact.object_id == object_id).order_by(Contact.sort_order, Contact.id)
        )
        return [
            {
                "id": c.id,
                "kind": c.kind,
                "value": c.value,
                "consent_given": bool(c.consent_given),
                "consent_note": c.consent_note or "",
            }
            for c in result.scalars().all()
        ]


async def add_contact(
    object_id: int, kind: str, value: str, consent_given: bool, consent_note: str | None
) -> int:
    async with SessionLocal() as session:
        contact = Contact(
            object_id=object_id,
            kind=kind,
            value=value,
            consent_given=consent_given,
            consent_date=_now() if consent_given else None,
            consent_note=consent_note,
        )
        session.add(contact)
        await session.commit()
        return contact.id


async def toggle_contact_consent(contact_id: int) -> int | None:
    """Переключает «владелец разрешил показывать». Возвращает номер карточки."""
    async with SessionLocal() as session:
        contact = await session.get(Contact, contact_id)
        if contact is None:
            return None
        contact.consent_given = not contact.consent_given
        contact.consent_date = _now() if contact.consent_given else None
        await session.commit()
        return contact.object_id


async def delete_contact(contact_id: int) -> int | None:
    async with SessionLocal() as session:
        contact = await session.get(Contact, contact_id)
        if contact is None:
            return None
        object_id = contact.object_id
        await session.delete(contact)
        await session.commit()
        return object_id


async def get_links_admin(object_id: int) -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Link).where(Link.object_id == object_id).order_by(Link.sort_order, Link.id)
        )
        return [
            {"id": x.id, "kind": x.kind, "url": x.url, "title": x.title or {}}
            for x in result.scalars().all()
        ]


async def add_link(object_id: int, kind: str, url: str, title: dict | None) -> int:
    async with SessionLocal() as session:
        link = Link(object_id=object_id, kind=kind, url=url, title=title)
        session.add(link)
        await session.commit()
        return link.id


async def delete_link(link_id: int) -> int | None:
    async with SessionLocal() as session:
        link = await session.get(Link, link_id)
        if link is None:
            return None
        object_id = link.object_id
        await session.delete(link)
        await session.commit()
        return object_id


# ---------- видео (админка) ----------

async def add_video(object_id: int, file_id: str) -> str:
    """Добавляет видео к карточке. Возвращает uid записи."""
    async with SessionLocal() as session:
        count = (
            await session.execute(
                select(func.count(Media.id)).where(
                    Media.object_id == object_id, Media.kind == "video"
                )
            )
        ).scalar_one()
        media = Media(
            object_id=object_id,
            kind="video",
            storage="telegram",
            file_ref=file_id,
            permission_confirmed=True,
            sort_order=count,
        )
        session.add(media)
        await session.commit()
        return media.uid


async def get_video_ids(object_id: int) -> list[str]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media.file_ref)
            .where(Media.object_id == object_id, Media.kind == "video")
            .order_by(Media.sort_order, Media.id)
            .limit(3)
        )
        return list(result.scalars().all())


async def delete_last_video(object_id: int) -> bool:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media)
            .where(Media.object_id == object_id, Media.kind == "video")
            .order_by(Media.sort_order.desc(), Media.id.desc())
            .limit(1)
        )
        media = result.scalar_one_or_none()
        if media is None:
            return False
        await session.delete(media)
        await session.commit()
        return True


async def delete_all_videos(object_id: int) -> int:
    async with SessionLocal() as session:
        result = await session.execute(
            select(Media).where(Media.object_id == object_id, Media.kind == "video")
        )
        items = result.scalars().all()
        for item in items:
            await session.delete(item)
        await session.commit()
        return len(items)


# ---------- настройки проекта ----------

async def get_setting(key: str) -> dict | None:
    async with SessionLocal() as session:
        setting = await session.get(Setting, key)
        return dict(setting.value) if setting else None


async def set_setting(key: str, value: dict | None) -> None:
    """Сохраняет настройку. Пустое значение (None или {}) удаляет её."""
    async with SessionLocal() as session:
        setting = await session.get(Setting, key)
        if not value:
            if setting is not None:
                await session.delete(setting)
        elif setting is None:
            session.add(Setting(key=key, value=value))
        else:
            setting.value = value
            setting.updated_at = _now()
        await session.commit()


# ---------- остановки маршрута (админка) ----------

async def get_route_stops_admin(route_id: int) -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(RouteStop.id, RouteStop.place_id, GuideObject.title, GuideObject.status)
            .join(GuideObject, GuideObject.id == RouteStop.place_id)
            .where(RouteStop.route_id == route_id)
            .order_by(RouteStop.position, RouteStop.id)
        )
        return [
            {"stop_id": r.id, "place_id": r.place_id, "title": r.title or {}, "status": r.status}
            for r in result.all()
        ]


async def add_route_stop(route_id: int, place_id: int) -> bool:
    """Добавляет место в конец маршрута. False, если оно уже в маршруте."""
    if route_id == place_id:
        return False
    async with SessionLocal() as session:
        existing = (
            await session.execute(
                select(RouteStop.id).where(
                    RouteStop.route_id == route_id, RouteStop.place_id == place_id
                )
            )
        ).first()
        if existing:
            return False
        count = (
            await session.execute(
                select(func.count(RouteStop.id)).where(RouteStop.route_id == route_id)
            )
        ).scalar_one()
        session.add(RouteStop(route_id=route_id, place_id=place_id, position=count))
        await session.commit()
        return True


async def move_route_stop(stop_id: int, direction: int) -> int | None:
    """Сдвигает остановку выше (-1) или ниже (+1). Возвращает номер маршрута."""
    async with SessionLocal() as session:
        stop = await session.get(RouteStop, stop_id)
        if stop is None:
            return None
        route_id = stop.route_id
        stops = (
            await session.execute(
                select(RouteStop)
                .where(RouteStop.route_id == route_id)
                .order_by(RouteStop.position, RouteStop.id)
            )
        ).scalars().all()
        idx = next(i for i, s in enumerate(stops) if s.id == stop_id)
        new_idx = idx + direction
        if 0 <= new_idx < len(stops):
            stops[idx], stops[new_idx] = stops[new_idx], stops[idx]
        for i, s in enumerate(stops):
            s.position = i
        await session.commit()
        return route_id


async def delete_route_stop(stop_id: int) -> int | None:
    async with SessionLocal() as session:
        stop = await session.get(RouteStop, stop_id)
        if stop is None:
            return None
        route_id = stop.route_id
        await session.delete(stop)
        await session.flush()
        rest = (
            await session.execute(
                select(RouteStop)
                .where(RouteStop.route_id == route_id)
                .order_by(RouteStop.position, RouteStop.id)
            )
        ).scalars().all()
        for i, s in enumerate(rest):
            s.position = i
        await session.commit()
        return route_id


# ---------- удаление карточки насовсем ----------

async def delete_object(object_id: int) -> dict | None:
    """Удаляет карточку вместе с контактами, ссылками, фото/видео и остановками маршрутов.
    Возвращает раздел и идентификаторы файлов (чтобы удалить их копии с сервера)."""
    async with SessionLocal() as session:
        obj = await session.get(GuideObject, object_id)
        if obj is None:
            return None
        category = await session.get(Category, obj.category_id)
        uids = (
            await session.execute(select(Media.uid).where(Media.object_id == object_id))
        ).scalars().all()
        info = {"category_key": category.key if category else "", "media_uids": list(uids)}
        await session.execute(delete(Contact).where(Contact.object_id == object_id))
        await session.execute(delete(Link).where(Link.object_id == object_id))
        await session.execute(delete(Media).where(Media.object_id == object_id))
        await session.execute(
            delete(RouteStop).where(
                (RouteStop.route_id == object_id) | (RouteStop.place_id == object_id)
            )
        )
        await session.delete(obj)
        await session.commit()
        return info


# ---------- статистика ----------

async def record_event(telegram_id: int, key: str | None) -> None:
    """Отмечает визит пользователя и (если есть ключ) прибавляет дневной счётчик."""
    now = _now()
    async with SessionLocal() as session:
        user = (
            await session.execute(select(User).where(User.telegram_id == telegram_id))
        ).scalar_one_or_none()
        if user is None:
            session.add(User(telegram_id=telegram_id, language=None, last_seen=now))
        else:
            user.last_seen = now
        if key:
            stmt = (
                sqlite_insert(StatsDaily)
                .values(day=now.date().isoformat(), key=key, count=1)
                .on_conflict_do_update(
                    index_elements=["day", "key"],
                    set_={"count": StatsDaily.count + 1},
                )
            )
            await session.execute(stmt)
        await session.commit()


async def get_user_stats() -> dict:
    now = _now()
    async with SessionLocal() as session:
        async def count_users(*conditions):
            query = select(func.count(User.id))
            for cond in conditions:
                query = query.where(cond)
            return (await session.execute(query)).scalar_one()

        by_language = (
            await session.execute(select(User.language, func.count(User.id)).group_by(User.language))
        ).all()
        return {
            "total": await count_users(),
            "active_1": await count_users(User.last_seen >= now - timedelta(days=1)),
            "active_7": await count_users(User.last_seen >= now - timedelta(days=7)),
            "active_30": await count_users(User.last_seen >= now - timedelta(days=30)),
            "by_language": {lang: n for lang, n in by_language},
        }


async def get_event_totals(days: int | None) -> dict[str, int]:
    """Суммы счётчиков за последние days дней (None = за всё время)."""
    async with SessionLocal() as session:
        query = select(StatsDaily.key, func.sum(StatsDaily.count)).group_by(StatsDaily.key)
        if days:
            cutoff = (_now() - timedelta(days=days)).date().isoformat()
            query = query.where(StatsDaily.day >= cutoff)
        return {key: int(total or 0) for key, total in (await session.execute(query)).all()}


async def get_titles(ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    async with SessionLocal() as session:
        result = await session.execute(
            select(GuideObject.id, GuideObject.title).where(GuideObject.id.in_(ids))
        )
        return {r.id: r.title or {} for r in result.all()}
