import json
import os
from tqdm import tqdm
from chains.preprocessing_chain import get_preprocessing_chain
from langsmith import trace
from config import LANGSMITH_PROJECT
from services.known_mentions import mention_key, known_mention_keys


def preprocess_mentions(company: str) -> int:
    """Enrich only the mentions that are new since the last run. Returns how many failed
    (they are left out of the file, so the next run sees them as new and retries them).

    Mentions already in the DB are skipped, and ones enriched by an earlier run (but not yet
    stored, e.g. a failed insert) reuse that enrichment, so a re-scrape of an existing company
    only spends LLM calls on the diff. The output file is merged, not overwritten, so it keeps
    every enriched mention ever seen for the company.
    """
    input_file = f"data/processed/reddit_mentions_{company}.json"
    output_file = f"data/processed/enriched_mentions_{company}.json"

    with open(input_file, "r", encoding="utf-8") as f:
        data = [item for item in json.load(f) if item.get("text")]

    enriched_dict = {}
    if os.path.exists(output_file):
        with open(output_file, "r", encoding="utf-8") as f:
            enriched_dict = {mention_key(item["text"]): item for item in json.load(f) if item.get("text")}

    known = known_mention_keys(company)
    new_items = {}
    for item in data:
        key = mention_key(item["text"])
        if key not in known:
            new_items.setdefault(key, item)
    to_enrich = {key: item for key, item in new_items.items() if key not in enriched_dict}

    print(
        f"🔎 Diff for {company}: {len(data)} scraped, {len(data) - len(new_items)} already in DB, "
        f"{len(new_items)} new ({len(new_items) - len(to_enrich)} reuse earlier enrichment, "
        f"{len(to_enrich)} need the LLM)"
    )

    with trace(
        name="preprocess_mentions",
        metadata={
            "company": company,
            "input_file": input_file,
            "output_file": output_file,
            "num_mentions": len(data),
            "num_to_enrich": len(to_enrich),
        },
        tags=["preprocessing", "mentions"],
        project_name=LANGSMITH_PROJECT,
    ):
        chain = get_preprocessing_chain(company)
        failed = 0

        for key, item in tqdm(to_enrich.items(), desc="Preprocessing"):
            with trace(
                name="preprocess_single_mention",
                metadata={"mention_key": key, "text": item.get("text")},
                tags=["mention"],
            ):
                try:
                    result = chain.invoke({"text": item["text"]})
                except Exception as e:
                    # Leave it out of the file; the next run will see it as new and retry.
                    print(f"❌ Failed to preprocess a mention, will retry next run: {e}")
                    failed += 1
                    continue
                cleaned = {
                    k: value.content if hasattr(value, "content") else value
                    for k, value in result.items()
                }
                enriched_dict[key] = {**item, **cleaned}
                # Checkpoint after every mention: if the run is stopped or crashes, the next run
                # reuses this enrichment instead of paying for the LLM calls again.
                _save(enriched_dict, output_file)

    _save(enriched_dict, output_file)
    print(f"✅ Preprocessing complete. {output_file} now holds {len(enriched_dict)} enriched mentions")
    if failed:
        print(f"⚠️ {failed} of {len(to_enrich)} mentions could not be enriched; the next run retries them")
    return failed


def _save(enriched_dict: dict, output_file: str):
    tmp_file = f"{output_file}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(list(enriched_dict.values()), f, indent=2, ensure_ascii=False)
    os.replace(tmp_file, output_file)  # atomic: a kill mid-write can't leave a truncated file
