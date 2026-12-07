"""Запросы к базе данных.

Публично показываются только объекты со статусом «verified» (проверено),
а контакты только с отметкой «владелец разрешил».
"""
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db.models import (
    STATUS_VERIFIED,
    Category,
    Contact,
    GuideObject,
    Link,
    Region,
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
        return {
            "id": obj.id,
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
