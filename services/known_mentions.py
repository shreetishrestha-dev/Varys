"""What the DB already holds for a company, so a re-scrape only pays LLM cost for new mentions.

The DB is the source of truth (the files under data/ are local and may be missing or stale).
Mentions are matched on whitespace/case-normalized text, the same identity the insert tool
uses to skip duplicates.
"""

import hashlib

from sqlalchemy import text as sql_text

from services.db_setup import engine


def mention_key(text: str) -> str:
    normalized = " ".join((text or "").split()).lower()
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def known_mention_keys(company: str) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            sql_text("SELECT text FROM mentions WHERE company = :company"),
            {"company": company},
        ).fetchall()
    return {mention_key(row[0]) for row in rows}
