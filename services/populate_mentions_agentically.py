import json
from agents.mention_insert_agent import agent_executor
from schemas.mention import Mention
from services.db_setup import create_mentions_table
from services.known_mentions import mention_key, known_mention_keys
from tools.mention_insert_tool import set_current_mention, clear_current_mention
from langsmith import trace

# Some models (e.g. Qwen 3.8 on Groq) intermittently emit a malformed tool call, such as a
# garbled tool name, which the provider rejects. Failures are random per call, so retrying
# fixes them. A retry after a successful insert is harmless: the tool skips duplicates.
MAX_ATTEMPTS = 3

# The agent only needs the text to judge sentiment/keywords and spot a rating; the tool
# stores the full text. Long posts are cut to keep input tokens (Groq's daily cap) down.
AGENT_TEXT_CHARS = 1500


def populate_mentions(company: str) -> int:
    """Insert enriched mentions the DB doesn't have yet. Returns how many failed to insert
    (they stay in the enriched file and are retried on the next run)."""
    create_mentions_table()  # Ensure the table exists

    path = f"data/processed/enriched_mentions_{company}.json"

    with open(path, "r", encoding="utf-8") as f:
        mentions = json.load(f)

    # The enriched file accumulates across runs; only send rows the DB doesn't have yet
    # through the agent, so a re-scrape doesn't spend LLM calls re-inserting old mentions.
    known = known_mention_keys(company)
    pending = [m for m in mentions if m.get("text") and mention_key(m["text"]) not in known]
    print(f"🔎 {len(mentions) - len(pending)} of {len(mentions)} enriched mentions already in DB; inserting {len(pending)} new")

    failed = 0
    with trace(
        name="populate_mentions_agentically",
        metadata={"company": company, "mention_count": len(pending)},
        tags=["population", "agent", "mentions"]
    ):
        for i, mention in enumerate(pending):
            print(f"\n🔄 Inserting mention {i+1}/{len(pending)}...")
            mention["company"] = company
            if isinstance(mention.get("keywords"), str):
                mention["keywords"] = [kw.strip() for kw in mention["keywords"].split(",") if kw.strip()]

            try:
                parsed = Mention(**mention)
            except Exception as e:
                # Not counted as left over: a malformed row fails the same way on every run.
                print(f"❌ Invalid mention {i+1}, skipping: {e}")
                continue

            if not _insert_with_retries(parsed, i):
                failed += 1

    if failed:
        print(f"⚠️ {failed} of {len(pending)} mentions were not inserted; the next run retries them")
    return failed


def _agent_input(mention_id: str, parsed: Mention) -> dict:
    text = parsed.text
    if len(text) > AGENT_TEXT_CHARS:
        text = text[:AGENT_TEXT_CHARS] + " …"
    return {
        "mention_id": mention_id,
        "company": parsed.company,
        "sentiment": parsed.sentiment,  # already reduced to one label by Mention
        "keywords": ", ".join(parsed.keywords or []) or "(none)",
        "text": text,
    }


def _insert_with_retries(parsed: Mention, i: int) -> bool:
    """Run the insert agent for one mention. True once the row is in the DB."""
    mention_id = f"m{i+1}"
    set_current_mention(mention_id, parsed)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                with trace(
                    name="insert_single_mention",
                    metadata={"mention_id": mention_id, "company": parsed.company, "type": parsed.type, "attempt": attempt},
                    tags=["mention", "insert"]
                ):
                    output = str(agent_executor.invoke(_agent_input(mention_id, parsed)).get("output", ""))
                # insert_mention is return_direct, so the output is the tool's own message
                # unless the model answered without calling it (or called it wrongly).
                if output.startswith(("✅", "⚠️")):
                    return True
                problem = f"agent did not insert it: {output[:150]!r}"
            except Exception as e:
                problem = str(e)[:150]
            if attempt == MAX_ATTEMPTS:
                print(f"❌ Failed to insert mention {i+1} after {MAX_ATTEMPTS} attempts (will retry next run): {problem}")
            else:
                print(f"⚠️ Attempt {attempt} failed for mention {i+1}, retrying: {problem}")
        return False
    finally:
        clear_current_mention()
