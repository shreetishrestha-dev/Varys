import re
from pydantic import BaseModel, field_validator
from typing import Optional, List

_SENTIMENT_RE = re.compile(r"\b(positive|negative|neutral)\b", re.IGNORECASE)
# "Sentiment: neutral", "**Sentiment**: neutral", "Sentiment about X: **neutral**"
_LABELLED_RE = re.compile(r"sentiment[^:\n]{0,40}:[\s*]*(positive|negative|neutral)\b", re.IGNORECASE)


class Mention(BaseModel):
    company: str
    source: str
    type: str
    sentiment: str
    keywords: Optional[List[str]] = []
    text: str
    translated: Optional[str] = None
    rating: Optional[float] = None

    @field_validator("sentiment", mode="before")
    @classmethod
    def normalize_sentiment(cls, v):
        # LLMs often wrap the label in an explanation, before it (GPT: "...\n\nSentiment: neutral")
        # or after it (Qwen: "Sentiment: positive\n\n**Reasoning:** ... not negative ...").
        # The dashboard groups by this column, so keep only the label: prefer an explicit
        # "Sentiment: X", else the last bare label word, else neutral.
        s = str(v or "")
        labelled = _LABELLED_RE.search(s)
        if labelled:
            return labelled.group(1).lower()
        matches = _SENTIMENT_RE.findall(s)
        return matches[-1].lower() if matches else "neutral"
