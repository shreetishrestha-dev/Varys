"""Restore the database from already-enriched mentions in data/processed/, without LLM calls.

Use this when the DB is new/empty but data/processed/enriched_mentions_<Company>.json
already exists (e.g. after moving to a fresh Postgres). It does what the populate stage
does, minus the agent: rows are inserted directly, duplicates are skipped. Then it
rebuilds each company's FAISS store with the currently configured embeddings.

Usage (from the repo root):
    python -m scripts.seed_db_from_json                 # every company with a JSON file
    python -m scripts.seed_db_from_json Leapfrog F1Soft # just these
    python -m scripts.seed_db_from_json --no-embed      # DB only
"""

import argparse
import glob
import json
import os

from schemas.mention import Mention
from services.companies import set_company_status
from services.db_setup import setup_tables
from services.embed_mentions_from_db import build_vectorstore_from_db
from tools.mention_insert_tool import insert_mention_row

PREFIX = "data/processed/enriched_mentions_"


def available_companies():
    return sorted(os.path.basename(p)[len(os.path.basename(PREFIX)):-len(".json")]
                  for p in glob.glob(f"{PREFIX}*.json"))


def seed_company(company: str) -> int:
    with open(f"{PREFIX}{company}.json", "r", encoding="utf-8") as f:
        mentions = json.load(f)

    inserted = 0
    for mention in mentions:
        mention["company"] = company
        if isinstance(mention.get("keywords"), str):
            mention["keywords"] = [kw.strip() for kw in mention["keywords"].split(",") if kw.strip()]
        try:
            result = insert_mention_row(Mention(**mention))  # direct DB insert, no LLM
            inserted += result.startswith("✅")
        except Exception as e:
            print(f"  ❌ skipped a row for {company}: {e}")
    return inserted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("companies", nargs="*", help="Defaults to every enriched_mentions_*.json")
    parser.add_argument("--no-embed", action="store_true", help="Skip rebuilding vector stores")
    args = parser.parse_args()

    setup_tables()
    companies = args.companies or available_companies()

    for company in companies:
        with open(f"{PREFIX}{company}.json", "r", encoding="utf-8") as f:
            if not json.load(f):
                print(f"⏭️  {company}: file is empty, skipping")
                continue
        inserted = seed_company(company)
        print(f"📥 {company}: {inserted} new rows")
        if not args.no_embed:
            build_vectorstore_from_db(company)  # no-op with a warning if the company has 0 rows
        set_company_status(company, "Completed")


if __name__ == "__main__":
    main()
