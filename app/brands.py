"""G2: per-brand configuration (tone, allowed actions, languages), strictly tenant-scoped.

Unconfigured brands fall back cleanly to the default policy (all four actions, all four languages,
friendly tone). Stored in Postgres so operators can change a brand's rules live from the console.
"""
from __future__ import annotations

from dataclasses import dataclass

VALID_TONES = frozenset({"friendly", "formal", "concise"})
VALID_ACTIONS = frozenset({"reattempt", "address_update", "prepaid", "rto"})
VALID_LANGS = frozenset({"en", "hinglish", "hi", "ta"})

DEFAULT_ACTIONS = frozenset(VALID_ACTIONS)
DEFAULT_LANGS = ("en", "hinglish", "hi", "ta")


@dataclass(frozen=True)
class BrandConfig:
    brand: str
    tone: str = "friendly"
    allowed_actions: frozenset[str] = DEFAULT_ACTIONS
    languages: tuple[str, ...] = DEFAULT_LANGS


def list_brands(conn, tenant_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT brand, tone, allowed_actions, languages, updated_at
           FROM brand_configs WHERE tenant_id = %s ORDER BY lower(brand)""",
        (tenant_id,),
    ).fetchall()
    return [
        {
            "brand": r["brand"],
            "tone": r["tone"],
            "allowed_actions": list(r["allowed_actions"]),
            "languages": list(r["languages"]),
            "updated_at": r["updated_at"].isoformat(),
        }
        for r in rows
    ]


def get_brand(conn, tenant_id: int, brand: str | None) -> BrandConfig | None:
    if not brand:
        return None
    row = conn.execute(
        """SELECT brand, tone, allowed_actions, languages
           FROM brand_configs WHERE tenant_id = %s AND lower(brand) = lower(%s)""",
        (tenant_id, brand.strip()),
    ).fetchone()
    if row is None:
        return None
    return BrandConfig(
        brand=row["brand"],
        tone=row["tone"],
        allowed_actions=frozenset(a for a in row["allowed_actions"] if a in VALID_ACTIONS),
        languages=tuple(l for l in row["languages"] if l in VALID_LANGS) or DEFAULT_LANGS,
    )


def upsert_brand(
    conn,
    tenant_id: int,
    brand: str,
    tone: str,
    allowed_actions: list[str],
    languages: list[str],
) -> dict:
    clean_brand = brand.strip()
    if not clean_brand:
        raise ValueError("brand name required")
    if tone not in VALID_TONES:
        raise ValueError(f"unknown tone: {tone}")
    actions = sorted({a for a in allowed_actions if a in VALID_ACTIONS})
    langs = [l for l in languages if l in VALID_LANGS]
    if not langs:
        raise ValueError("at least one supported language required")
    # Preserve order while deduplicating
    langs = list(dict.fromkeys(langs))
    row = conn.execute(
        """INSERT INTO brand_configs (tenant_id, brand, tone, allowed_actions, languages, updated_at)
           VALUES (%s, %s, %s, %s, %s, now())
           ON CONFLICT (tenant_id, brand) DO UPDATE
             SET tone = EXCLUDED.tone,
                 allowed_actions = EXCLUDED.allowed_actions,
                 languages = EXCLUDED.languages,
                 updated_at = now()
           RETURNING brand, tone, allowed_actions, languages, updated_at""",
        (tenant_id, clean_brand, tone, actions, langs),
    ).fetchone()
    return {
        "brand": row["brand"],
        "tone": row["tone"],
        "allowed_actions": list(row["allowed_actions"]),
        "languages": list(row["languages"]),
        "updated_at": row["updated_at"].isoformat(),
    }


def delete_brand(conn, tenant_id: int, brand: str) -> bool:
    cur = conn.execute(
        "DELETE FROM brand_configs WHERE tenant_id = %s AND lower(brand) = lower(%s)",
        (tenant_id, brand.strip()),
    )
    return cur.rowcount > 0
