"""Constants and baseline category definitions for multi-tenant org configuration."""

from __future__ import annotations

from uuid import UUID

DEFAULT_TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")
DEFAULT_TENANT_SLUG = "default"
DEFAULT_TENANT_NAME = "Default Organization"
GLOBAL_CATEGORY_SCOPE = "*"

CANONICAL_ARCHETYPES: tuple[str, ...] = (
    "lodging",
    "meals",
    "travel",
    "airfare",
    "ground_transport",
    "telecom",
    "office_supplies",
    "software",
    "training",
    "client_entertainment",
    "allowance",
    "generic",
)

SUPPORTED_TAX_REGIMES: tuple[str, ...] = (
    "india_gst",
    "us_sales_tax",
    "eu_vat",
    "none",
)

SUPPORTED_FIELD_KINDS: tuple[str, ...] = (
    "field",
    "declaration",
    "attachment",
)

SUPPORTED_FIELD_TYPES: tuple[str, ...] = (
    "text",
    "textarea",
    "number",
    "money",
    "date",
    "date_range",
    "boolean",
    "select",
    "multi_select",
    "lookup",
    "user_search",
    "gstin",
    "file",
)

SUPPORTED_WIDGET_HINTS: tuple[str, ...] = (
    "input",
    "textarea",
    "number",
    "currency",
    "date_picker",
    "date_range_picker",
    "dropdown",
    "select_cards",
    "checkbox",
    "toggle",
    "lookup_search",
    "directory_search",
    "file_dropzone",
)

SUPPORTED_PER_UNIT_BASES: tuple[str, ...] = (
    "total",
    "per_night",
    "per_day",
    "per_person",
    "per_km",
)

DEFAULT_CATEGORY_DEFINITIONS: tuple[dict[str, object], ...] = (
    {
        "code": "meals",
        "label": "Meals",
        "canonical_archetype": "meals",
        "aliases": ["meal", "dining", "food", "breakfast", "lunch", "dinner"],
        "display_order": 10,
    },
    {
        "code": "lodging",
        "label": "Lodging",
        "canonical_archetype": "lodging",
        "aliases": ["hotel", "accommodation", "stay", "apartment"],
        "display_order": 20,
    },
    {
        "code": "travel",
        "label": "Travel",
        "canonical_archetype": "travel",
        "aliases": ["trip", "itinerary", "business travel"],
        "display_order": 30,
    },
    {
        "code": "airfare",
        "label": "Airfare",
        "canonical_archetype": "airfare",
        "aliases": ["flight", "airline", "plane ticket"],
        "display_order": 40,
    },
    {
        "code": "ground_transport",
        "label": "Ground transport",
        "canonical_archetype": "ground_transport",
        "aliases": ["cab", "taxi", "uber", "lyft", "rail", "train", "metro", "fuel", "parking", "toll"],
        "display_order": 50,
    },
    {
        "code": "telecom",
        "label": "Telecom & Internet",
        "canonical_archetype": "telecom",
        "aliases": ["internet", "wifi", "broadband", "mobile", "phone"],
        "display_order": 60,
    },
    {
        "code": "office_supplies",
        "label": "Office supplies",
        "canonical_archetype": "office_supplies",
        "aliases": ["stationery", "supplies"],
        "display_order": 70,
    },
    {
        "code": "software",
        "label": "Software",
        "canonical_archetype": "software",
        "aliases": ["saas", "subscription", "cloud", "license"],
        "display_order": 80,
    },
    {
        "code": "training",
        "label": "Training",
        "canonical_archetype": "training",
        "aliases": ["course", "conference", "certification", "education"],
        "display_order": 90,
    },
    {
        "code": "client_entertainment",
        "label": "Client entertainment",
        "canonical_archetype": "client_entertainment",
        "aliases": ["client dinner", "client meal", "hospitality", "hosting"],
        "display_order": 100,
    },
    {
        "code": "other",
        "label": "Other",
        "canonical_archetype": "generic",
        "aliases": ["misc", "miscellaneous"],
        "display_order": 999,
    },
)
