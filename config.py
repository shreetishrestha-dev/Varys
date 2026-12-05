import os
from dotenv import load_dotenv

load_dotenv()

# --- LLM provider -----------------------------------------------------------
# LLM_PROVIDER: "groq" | "ollama" | "openai".
# If unset, Groq is used when GROQ_API_KEY is present, otherwise local Ollama.
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or ("groq" if GROQ_API_KEY else "ollama")).lower()

# Groq's free-tier limits (tokens/min, requests/day) are per model, so chat and the background
# pipeline use different models: a long enrichment run can't starve the chat of quota.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")  # chat (RAG answers)
GROQ_PIPELINE_MODEL = os.getenv("GROQ_PIPELINE_MODEL", "qwen/qwen3.8-27b")  # preprocessing + insert agent

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct")
# Ollama's default context window (4K tokens on a 16 GB machine) is smaller than a RAG prompt
# with 12 retrieved chunks, and Ollama silently drops the start of a prompt that doesn't fit.
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "16384"))

# LLM_FALLBACK: "ollama" | "none". With Groq, a call Groq refuses over a rate/usage limit is
# answered by local Ollama (OLLAMA_MODEL) instead of failing. See services/llm.py.
LLM_FALLBACK = os.getenv("LLM_FALLBACK", "ollama").lower()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
LLM_MODEL = os.getenv("GPT_MODEL", "gpt-4.1-nano")  # only used when LLM_PROVIDER=openai

# --- Embeddings -------------------------------------------------------------
# EMBEDDING_PROVIDER: "ollama" | "openai". Groq has no embeddings API.
# Changing this requires rebuilding every vector store (dimensions differ).
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "ollama").lower()
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
OPENAI_EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-ada-002")

VECTOR_DB_PATH = "embeddings/vector_store/"

REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID")
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT")

LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY")
LANGCHAIN_TRACING_V2 = os.getenv("LANGCHAIN_TRACING_V2", "true")
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "Varys")

DB_CONNECTION_URL = os.getenv("DB_CONNECTION_URL")
