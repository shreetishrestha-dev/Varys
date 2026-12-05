"""Single place that decides which chat model and embedding model the app uses.

Everything that needs an LLM or embeddings should call get_llm() / get_embeddings()
instead of instantiating a provider class directly. See config.py for the env vars.
"""

from config import (
    LLM_PROVIDER,
    GROQ_API_KEY,
    GROQ_MODEL,
    GROQ_PIPELINE_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    LLM_MODEL,
    EMBEDDING_PROVIDER,
    OLLAMA_EMBED_MODEL,
    OPENAI_EMBEDDING_MODEL,
)

PURPOSES = ("chat", "pipeline")


def get_llm(purpose: str, temperature: float = 0):
    """purpose: "chat" for interactive answers, "pipeline" for background enrichment/inserts.

    On Groq the two use different models, because rate limits are per model and a pipeline
    run would otherwise use up the quota the chat needs.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"purpose must be one of {PURPOSES}, got {purpose!r}")

    if LLM_PROVIDER == "groq":
        from langchain_groq import ChatGroq

        if not GROQ_API_KEY:
            raise RuntimeError("LLM_PROVIDER=groq but GROQ_API_KEY is not set in .env")
        model = GROQ_MODEL if purpose == "chat" else GROQ_PIPELINE_MODEL
        # The pipeline runs in the background and can wait out rate limits. Chat has someone
        # waiting: retry briefly, then fail with a clear message (see POST /chat).
        max_retries = 2 if purpose == "chat" else 6
        return ChatGroq(model=model, temperature=temperature, api_key=GROQ_API_KEY, max_retries=max_retries)

    if LLM_PROVIDER == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=OLLAMA_MODEL, base_url=OLLAMA_BASE_URL, temperature=temperature)

    if LLM_PROVIDER == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=LLM_MODEL, temperature=temperature)

    raise ValueError(f"Unknown LLM_PROVIDER '{LLM_PROVIDER}' (expected groq, ollama or openai)")


def is_rate_limit_error(error: Exception) -> bool:
    """True for a provider 429 (Groq and OpenAI SDK errors carry status_code)."""
    return getattr(error, "status_code", None) == 429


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
    else:
        llm = f"{LLM_PROVIDER}:{ {'ollama': OLLAMA_MODEL, 'openai': LLM_MODEL}.get(LLM_PROVIDER, '?') }"
    emb_model = {"ollama": OLLAMA_EMBED_MODEL, "openai": OPENAI_EMBEDDING_MODEL}.get(EMBEDDING_PROVIDER, "?")
    return f"LLM={llm}  embeddings={EMBEDDING_PROVIDER}:{emb_model}"
