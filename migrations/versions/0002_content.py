"""контент: регионы, категории, объекты, контакты, ссылки, медиа, маршруты

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04
"""
import uuid

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _uid(kind: str, key: str) -> str:
    """Постоянный идентификатор: одинаковый на любом компьютере и сервере."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"armenia-iznutri:{kind}:{key}"))


def _timestamps():
    return [
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    regions = op.create_table(
        "regions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("uid", sa.String(36), nullable=False, unique=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False, server_default="city"),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("regions.id"), nullable=True),
        sa.Column("name", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
    )

    categories = op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("uid", sa.String(36), nullable=False, unique=True),
        sa.Column("key", sa.String(32), nullable=False, unique=True),
        sa.Column("icon", sa.String(8), nullable=True),
        sa.Column("name", sa.JSON(), nullable=False),
        sa.Column("intro", sa.JSON(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
    )

    op.create_table(
        "objects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("uid", sa.String(36), nullable=False, unique=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("region_id", sa.Integer(), sa.ForeignKey("regions.id"), nullable=True),
        sa.Column("title", sa.JSON(), nullable=False),
        sa.Column("subtitle", sa.JSON(), nullable=True),
        sa.Column("description", sa.JSON(), nullable=True),
        sa.Column("address", sa.JSON(), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_objects_category_status", "objects", ["category_id", "status"])
    op.create_index("ix_objects_region", "objects", ["region_id"])

    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "object_id", sa.Integer(), sa.ForeignKey("objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False, server_default="other"),
        sa.Column("value", sa.String(255), nullable=False),
        sa.Column("label", sa.JSON(), nullable=True),
        sa.Column("consent_given", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("consent_date", sa.DateTime(), nullable=True),
        sa.Column("consent_note", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "object_id", sa.Integer(), sa.ForeignKey("objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False, server_default="other"),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("title", sa.JSON(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "media",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("uid", sa.String(36), nullable=False, unique=True),
        sa.Column(
            "object_id", sa.Integer(), sa.ForeignKey("objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(8), nullable=False, server_default="photo"),
        sa.Column("storage", sa.String(16), nullable=False, server_default="telegram"),
        sa.Column("file_ref", sa.String(1000), nullable=False),
        sa.Column("author_name", sa.String(255), nullable=True),
        sa.Column("author_url", sa.String(1000), nullable=True),
        sa.Column("source", sa.String(255), nullable=True),
        sa.Column("license", sa.String(255), nullable=True),
        sa.Column("permission_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("permission_note", sa.Text(), nullable=True),
        sa.Column("caption", sa.JSON(), nullable=True),
        sa.Column("is_cover", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "route_stops",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "route_id", sa.Integer(), sa.ForeignKey("objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "place_id", sa.Integer(), sa.ForeignKey("objects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.JSON(), nullable=True),
    )

    # --- Начальные справочники: регионы и категории (это не контент, а структура) ---
    op.bulk_insert(
        regions,
        [
            {"id": 1, "uid": _uid("region", "armenia"), "code": "armenia", "kind": "country",
             "parent_id": None, "sort_order": 0,
             "name": {"ru": "Армения", "en": "Armenia", "hy": "Հայաստան"}},
            {"id": 2, "uid": _uid("region", "shirak"), "code": "shirak", "kind": "province",
             "parent_id": 1, "sort_order": 1,
             "name": {"ru": "Ширакская область", "en": "Shirak Province", "hy": "Շիրակի մարզ"}},
            {"id": 3, "uid": _uid("region", "lori"), "code": "lori", "kind": "province",
             "parent_id": 1, "sort_order": 2,
             "name": {"ru": "Лорийская область", "en": "Lori Province", "hy": "Լոռու մարզ"}},
            {"id": 4, "uid": _uid("region", "gyumri"), "code": "gyumri", "kind": "city",
             "parent_id": 2, "sort_order": 0,
             "name": {"ru": "Гюмри", "en": "Gyumri", "hy": "Գյումրի"}},
        ],
    )

    op.bulk_insert(
        categories,
        [
            {"id": 1, "uid": _uid("category", "places"), "key": "places", "icon": "📍",
             "sort_order": 1,
             "name": {"ru": "Места", "en": "Places", "hy": "Վայրեր"},
             "intro": {
                 "ru": "Что посмотреть в Гюмри, Ширакской области и Лори.",
                 "en": "What to see in Gyumri, Shirak and Lori.",
                 "hy": "Ինչ տեսնել Գյումրիում, Շիրակում և Լոռիում։"}},
            {"id": 2, "uid": _uid("category", "routes"), "key": "routes", "icon": "🗺",
             "sort_order": 2,
             "name": {"ru": "Маршруты", "en": "Routes", "hy": "Երթուղիներ"},
             "intro": {
                 "ru": "Готовые маршруты по региону.",
                 "en": "Ready-made routes around the region.",
                 "hy": "Պատրաստի երթուղիներ տարածաշրջանում։"}},
            {"id": 3, "uid": _uid("category", "people"), "key": "people", "icon": "👥",
             "sort_order": 3,
             "name": {"ru": "Люди Армении", "en": "People of Armenia", "hy": "Հայաստանի մարդիկ"},
             "intro": {
                 "ru": "Истории людей, с которыми я встречалась.",
                 "en": "Stories of people I have met.",
                 "hy": "Մարդկանց պատմություններ, ում հետ հանդիպել եմ։"}},
            {"id": 4, "uid": _uid("category", "masters"), "key": "masters", "icon": "🛠",
             "sort_order": 4,
             "name": {"ru": "Мастера", "en": "Craftspeople", "hy": "Վարպետներ"},
             "intro": {
                 "ru": "Мастера и ремесленники региона.",
                 "en": "Craftspeople and artisans of the region.",
                 "hy": "Տարածաշրջանի վարպետներն ու արհեստավորները։"}},
            {"id": 5, "uid": _uid("category", "info"), "key": "info", "icon": "ℹ️",
             "sort_order": 5,
             "name": {"ru": "Полезная информация", "en": "Useful information",
                      "hy": "Օգտակար տեղեկություններ"},
             "intro": {
                 "ru": "Практические советы для путешественников.",
                 "en": "Practical tips for travelers.",
                 "hy": "Գործնական խորհուրդներ ճանապարհորդների համար։"}},
        ],
    )


def downgrade() -> None:
    op.drop_table("route_stops")
    op.drop_table("media")
    op.drop_table("links")
    op.drop_table("contacts")
    op.drop_index("ix_objects_region", table_name="objects")
    op.drop_index("ix_objects_category_status", table_name="objects")
    op.drop_table("objects")
    op.drop_table("categories")
    op.drop_table("regions")
