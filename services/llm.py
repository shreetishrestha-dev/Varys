"""Single place that decides which chat model and embedding model the app uses.

Everything that needs an LLM or embeddings should call get_llm() / get_embeddings()
instead of instantiating a provider class directly. See config.py for the env vars.
"""

import re
import time
from functools import cache
from typing import Optional

from config import (
    LLM_PROVIDER,
    LLM_FALLBACK,
    GROQ_API_KEY,
    GROQ_MODEL,
    GROQ_PIPELINE_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
    LLM_MODEL,
    EMBEDDING_PROVIDER,
    OLLAMA_EMBED_MODEL,
    OPENAI_EMBEDDING_MODEL,
)

PURPOSES = ("chat", "pipeline")

# How long to stay off Groq after a 429 that doesn't say how long to wait.
DEFAULT_COOLDOWN = 60


class LLMLimitError(Exception):
    """The provider refused a call over a rate or usage limit, or we are still waiting one out.
    get_llm() falls back to Ollama on exactly this error."""

    def __init__(self, message: str, retry_after: Optional[int] = None):
        super().__init__(message)
        self.retry_after = retry_after


def get_llm(purpose: str, temperature: float = 0):
    """purpose: "chat" for interactive answers, "pipeline" for background enrichment/inserts.

    On Groq the two use different models, because rate limits are per model and a pipeline
    run would otherwise use up the quota the chat needs. With LLM_FALLBACK=ollama (the
    default), a call Groq refuses over a limit is answered by local Ollama instead.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"purpose must be one of {PURPOSES}, got {purpose!r}")

    if LLM_PROVIDER == "groq":
        if not GROQ_API_KEY:
            raise RuntimeError("LLM_PROVIDER=groq but GROQ_API_KEY is not set in .env")
        model = GROQ_MODEL if purpose == "chat" else GROQ_PIPELINE_MODEL
        # The pipeline runs in the background and can wait out short per-minute limits, which
        # keeps it on the faster Groq model. Chat has someone waiting: retry briefly.
        max_retries = 2 if purpose == "chat" else 6
        if LLM_FALLBACK != "ollama":
            from langchain_groq import ChatGroq

            return ChatGroq(model=model, temperature=temperature, api_key=GROQ_API_KEY, max_retries=max_retries)
        groq = _groq_with_cooldown_class()(
            model=model, temperature=temperature, api_key=GROQ_API_KEY, max_retries=max_retries
        )
        # with_fallbacks passes bind_tools() etc. through to both models, so agents work too.
        return groq.with_fallbacks([_ollama(temperature)], exceptions_to_handle=(LLMLimitError,))

    if LLM_PROVIDER == "ollama":
        return _ollama(temperature)

    if LLM_PROVIDER == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=LLM_MODEL, temperature=temperature)

    raise ValueError(f"Unknown LLM_PROVIDER '{LLM_PROVIDER}' (expected groq, ollama or openai)")


def _ollama(temperature: float):
    from langchain_ollama import ChatOllama

    return ChatOllama(model=OLLAMA_MODEL, base_url=OLLAMA_BASE_URL, temperature=temperature, num_ctx=OLLAMA_NUM_CTX)


# Per Groq model: time.monotonic() until which calls skip Groq and go straight to the fallback.
# Groq's daily token limit is a rolling window, so once it's hit every call would fail the
# same way (after the SDK's retries) until the wait Groq names is over. Per process: the
# pipeline subprocess and the API each find out on their own.
_cooldown_until: dict[str, float] = {}


def _check_cooldown(model: str):
    remaining = _cooldown_until.get(model, 0) - time.monotonic()
    if remaining > 0:
        raise LLMLimitError(f"Groq {model} is rate-limited for {remaining:.0f}s more", retry_after=round(remaining))


def _limit_error(model: str, error: Exception) -> Optional[LLMLimitError]:
    """The LLMLimitError to raise for a Groq error, or None if it isn't a limit."""
    status = getattr(error, "status_code", None)
    if status == 429:
        wait = retry_after_seconds(error) or DEFAULT_COOLDOWN
        _cooldown_until[model] = time.monotonic() + wait
        print(f"⚠️ Groq limit reached for {model}; using local Ollama ({OLLAMA_MODEL}) for the next {wait}s: {str(error)[:200]}")
        return LLMLimitError(str(error), retry_after=wait)
    if status == 413:
        # One request bigger than the per-minute token limit (e.g. a long RAG prompt). It would
        # never fit, so fall back for this call only; other calls can still use Groq.
        print(f"⚠️ Request too large for Groq {model}; using local Ollama for this call")
        return LLMLimitError(str(error))
    return None


@cache  # one class, however many models get_llm() builds
def _groq_with_cooldown_class():
    from langchain_groq import ChatGroq

    class ChatGroqWithCooldown(ChatGroq):
        """ChatGroq that turns limit errors into LLMLimitError (so with_fallbacks can catch
        them) and skips Groq while a limit is being waited out. ChatGroq has no async
        methods of its own (they run these in a thread), so overriding the sync ones covers all."""

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            _check_cooldown(self.model_name)
            try:
                return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
            except Exception as e:
                limit = _limit_error(self.model_name, e)
                if limit is None:
                    raise
                raise limit from e

        def _stream(self, messages, stop=None, run_manager=None, **kwargs):
            # Agents stream. A limit error comes before the first chunk, which is when
            # with_fallbacks can still switch models.
            _check_cooldown(self.model_name)
            try:
                yield from super()._stream(messages, stop=stop, run_manager=run_manager, **kwargs)
            except Exception as e:
                limit = _limit_error(self.model_name, e)
                if limit is None:
                    raise
                raise limit from e

    return ChatGroqWithCooldown


_TRY_AGAIN_RE = re.compile(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", re.IGNORECASE)


def retry_after_seconds(error: Exception) -> Optional[int]:
    """How long the provider asked us to wait, from LLMLimitError, the Retry-After header,
    or Groq's message ("Please try again in 7m30.5s"). None if it didn't say."""
    if isinstance(error, LLMLimitError):
        return error.retry_after
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return max(1, round(float(headers.get("retry-after"))))
    except (TypeError, ValueError):
        pass
    match = _TRY_AGAIN_RE.search(str(error))
    if match and any(match.groups()):
        hours, minutes, seconds = (float(g or 0) for g in match.groups())
        return max(1, round(hours * 3600 + minutes * 60 + seconds))
    return None


def is_rate_limit_error(error: Exception) -> bool:
    """True for a provider 429 (Groq and OpenAI SDK errors carry status_code) or LLMLimitError."""
    return isinstance(error, LLMLimitError) or getattr(error, "status_code", None) == 429


def get_embeddings():
    if EMBEDDING_PROVIDER == "ollama":
        from langchain_ollama import OllamaEmbeddings

        # nomic-embed-text is capped at 2048 tokens in Ollama; long mentions are chunked
        # before embedding in services/embed_mentions_from_db.py.
        return OllamaEmbeddings(model=OLLAMA_EMBED_MODEL, base_url=OLLAMA_BASE_URL)

    if EMBEDDING_PROVIDER == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model=OPENAI_EMBEDDING_MODEL)

    raise ValueError(f"Unknown EMBEDDING_PROVIDER '{EMBEDDING_PROVIDER}' (expected ollama or openai)")


def describe() -> str:
    if LLM_PROVIDER == "groq":
        llm = f"groq chat={GROQ_MODEL} pipeline={GROQ_PIPELINE_MODEL}"
        if LLM_FALLBACK == "ollama":
            llm += f" (fallback on limits: ollama:{OLLAMA_MODEL})"
    else:
        llm = f"{LLM_PROVIDER}:{ {'ollama': OLLAMA_MODEL, 'openai': LLM_MODEL}.get(LLM_PROVIDER, '?') }"
    emb_model = {"ollama": OLLAMA_EMBED_MODEL, "openai": OPENAI_EMBEDDING_MODEL}.get(EMBEDDING_PROVIDER, "?")
    return f"LLM={llm}  embeddings={EMBEDDING_PROVIDER}:{emb_model}"
