from typing import List, Optional
from langchain_core.tools import tool
from sqlalchemy import text
from services.db_setup import engine
from schemas.mention import Mention
from langsmith import trace
import json
import logging

# The mention the insert agent is working on, keyed by a short ID ("m3"). The agent passes
# only that ID and its short judgments (sentiment, keywords, rating); the tool supplies the
# full text itself. Making the LLM echo a whole Reddit post as tool-call arguments cost
# hundreds of output tokens per row (Groq's free tier caps output tokens per minute), and
# long arguments were where Qwen garbled its tool calls.
# Only one mention is registered at a time, so an ID copied from the wrong mention is
# rejected instead of attaching one mention's labels to another's text.
_current: dict[str, Mention] = {}


def set_current_mention(mention_id: str, mention: Mention):
    _current.clear()
    _current[mention_id] = mention


def clear_current_mention():
    _current.clear()


def insert_mention_row(data: Mention) -> str:
    """Insert one mention into PostgreSQL, skipping it if (company, text) already exists.
    No LLM involved; the populate agent and scripts/seed_db_from_json.py both end here."""
    try:
        with trace(
            name="insert_mention_tool",
            metadata={"company": data.company, "type": data.type, "sentiment": data.sentiment, "keywords": data.keywords},
            tags=["tool", "db", "insert"]
        ):
            with engine.begin() as conn:
                result = conn.execute(
                    text("SELECT 1 FROM mentions WHERE company = :company AND text = :text LIMIT 1"),
                    {"company": data.company, "text": data.text}
                ).fetchone()

                if result:
                    return f"⚠️ Mention for {data.company} already exists. Skipped."

                conn.execute(
                    text("""
                        INSERT INTO mentions (company, source, type, sentiment, keywords, text, translated, rating)
                        VALUES (:company, :source, :type, :sentiment, :keywords, :text, :translated, :rating)
                    """),
                    {
                        "company": data.company,
                        "source": data.source,
                        "type": data.type,
                        "sentiment": data.sentiment,
                        "keywords": json.dumps(data.keywords),
                        "text": data.text,
                        "translated": data.translated,
                        "rating": data.rating,
                    }
                )
        return f"✅ Inserted mention for {data.company}"
    except Exception as e:
        logging.error(f"Failed to insert mention for text: {getattr(data, 'text', '[no text]')}. Error: {e}")
        return f"❌ Failed to insert mention for {getattr(data, 'company', '[no company]')}"


# return_direct: the agent's job ends once the row is written, so the tool's message is the
# final answer. This saves the follow-up LLM call ("Inserted ...") on every mention.
@tool(return_direct=True, parse_docstring=True)
def insert_mention(
    mention_id: str,
    sentiment: str,
    keywords: List[str],
    rating: Optional[float] = None,
) -> str:
    """Save the mention with this ID to the database, with your sentiment, keywords and rating.

    Args:
        mention_id: The mention's ID exactly as given, for example "m3". The tool already has its text.
        sentiment: Exactly one of "positive", "neutral" or "negative".
        keywords: 3 to 5 short keywords or themes, each as its own string.
        rating: A numeric rating only if the text states one (for example 4.5), otherwise null.
    """
    stored = _current.get(mention_id.strip())
    if stored is None:
        return f"❌ Unknown mention_id {mention_id!r}"
    # Rebuilt through Mention (not model_copy) so validation runs: a wordy sentiment is
    # still reduced to one label.
    data = Mention(**{
        **stored.model_dump(),
        "sentiment": sentiment,
        "keywords": [kw.strip() for kw in keywords if kw and kw.strip()] or stored.keywords,
        "rating": rating,
    })
    return insert_mention_row(data)
