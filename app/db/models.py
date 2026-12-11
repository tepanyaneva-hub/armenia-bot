"""Описание таблиц базы данных.

Идея: всё, что может расти (регионы, категории, объекты), хранится как данные,
а не зашито в код. Тексты лежат в JSON-полях вида {"ru": "...", "en": "...", "hy": "..."},
поэтому новые языки и поля добавляются без переделки структуры.
Таблицы не привязаны к Telegram, их можно использовать для мобильного приложения.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    func,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

STATUS_DRAFT = "draft"  # черновик, пользователям не показывается
STATUS_VERIFIED = "verified"  # проверено, показывается
STATUS_HIDDEN = "hidden"  # скрыто (вместо удаления)


def new_uid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    language: Mapped[str | None] = mapped_column(String(5), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Region(Base):
    """Дерево регионов: страна -> область -> город."""

    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(36), unique=True, default=new_uid)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(16), default="city", server_default="city")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    name: Mapped[dict] = mapped_column(JSON)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Category(Base):
    """Категории объектов (места, мастера, люди...). Новые добавляются записью."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(36), unique=True, default=new_uid)
    key: Mapped[str] = mapped_column(String(32), unique=True)
    icon: Mapped[str | None] = mapped_column(String(8), nullable=True)
    name: Mapped[dict] = mapped_column(JSON)
    intro: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class GuideObject(Base):
    """Любая карточка: место, мастер, человек, маршрут, полезная заметка."""

    __tablename__ = "objects"
    __table_args__ = (
        Index("ix_objects_category_status", "category_id", "status"),
        Index("ix_objects_region", "region_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(36), unique=True, default=new_uid)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    title: Mapped[dict] = mapped_column(JSON)
    subtitle: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    description: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    address: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default=STATUS_DRAFT, server_default=STATUS_DRAFT
    )
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # особые поля категории
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Contact(Base):
    """Контакт объекта. Показывается только если владелец дал разрешение."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16), default="other", server_default="other")
    value: Mapped[str] = mapped_column(String(255))
    label: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    consent_given: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    consent_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consent_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Link(Base):
    """Ссылки: карты, блог, видео, сайт, статьи."""

    __tablename__ = "links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16), default="other", server_default="other")
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Media(Base):
    """Фото и видео с авторством и разрешением на использование."""

    __tablename__ = "media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(36), unique=True, default=new_uid)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8), default="photo", server_default="photo")
    # где лежит файл: telegram (file_id), local (путь в папке media), external (ссылка)
    storage: Mapped[str] = mapped_column(
        String(16), default="telegram", server_default="telegram"
    )
    file_ref: Mapped[str] = mapped_column(String(1000))
    author_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    author_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license: Mapped[str | None] = mapped_column(String(255), nullable=True)
    permission_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    permission_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    caption: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_cover: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class RouteStop(Base):
    """Остановки маршрута: ссылка на существующие места по порядку."""

    __tablename__ = "route_stops"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    place_id: Mapped[int] = mapped_column(ForeignKey("objects.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    note: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Setting(Base):
    """Настройки проекта: ключ -> значение (например, реквизиты для пожертвований)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class StatsDaily(Base):
    """Обезличенные дневные счётчики: сколько раз за день случилось событие."""

    __tablename__ = "stats_daily"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
