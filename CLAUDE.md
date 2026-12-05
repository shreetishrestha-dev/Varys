# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Varys is a company-intelligence app. It scrapes Reddit (mostly Nepali tech subreddits) for mentions of a company, enriches each mention with LLM chains (cleanup → translation → type → sentiment and keywords), stores them in Postgres, builds a FAISS vector store for each company, and serves a dashboard plus a RAG chat. The backend is Python (FastAPI + LangChain) at the repo root. The LLM is Groq or local Ollama, and embeddings come from local Ollama (see `services/llm.py`). The frontend is React in `varys-frontend/`.

Deployed as: frontend on Netlify (`varysnp.netlify.app`) and backend on Render. The original Supabase Postgres projects no longer exist, so local development uses Homebrew Postgres (`brew services start postgresql@17`, DB `varys`).

## Commands

Backend (run from the repo root, because every data, prompt and vector-store path is relative to the working directory):

```bash
source varys-venv/bin/activate          # existing venv (Python 3.13)
pip install -r requirements.txt
uvicorn api.app:app --reload            # API on http://localhost:8000

# Ingestion pipeline for one company (stages can also be run individually)
python main.py "<Company>" --all --limit 10
python main.py "<Company>" --scrape | --gather | --preprocess | --populate-agent | --embed | --rag-retriever

# Rebuild only the vector store
python -m services.embed_mentions_from_db "<Company>"

# Restore an empty DB from data/processed/enriched_mentions_*.json (no LLM calls) + rebuild vector stores
python -m scripts.seed_db_from_json [Company ...] [--no-embed]
```

Frontend (`cd varys-frontend`):

```bash
npm install
npm run dev       # http://localhost:5173 (the README has the two ports swapped)
npm run lint
npm run build
```

There is no test suite. `pytest` is listed in requirements, but the repo has no tests.


## Environment

Root `.env` (loaded by `config.py`). LLM: `LLM_PROVIDER` (`groq`|`ollama`|`openai`; if unset, `groq` when `GROQ_API_KEY` is set, otherwise `ollama`), `GROQ_API_KEY`, `GROQ_MODEL` (chat, default `openai/gpt-oss-120b`), `GROQ_PIPELINE_MODEL` (preprocessing + insert agent, default `qwen/qwen3.8-27b`; kept separate because Groq rate limits are per model and a pipeline run would otherwise starve the chat; callers pick one with `get_llm("chat" | "pipeline")`), `OLLAMA_MODEL` (default `qwen2.5:7b-instruct`), `OLLAMA_BASE_URL`, `OLLAMA_NUM_CTX` (default 16384; Ollama's own default of 4K on a 16 GB Mac silently truncates RAG prompts). `LLM_FALLBACK` (`ollama`|`none`, default `ollama`): on Groq, a call refused with 429 (rate/usage limit) or 413 (request over the per-minute token cap) is answered by local `OLLAMA_MODEL` instead. After a 429 that process skips Groq for that model until the wait Groq names is over (Retry-After header or "try again in 7m30s"), so a used-up daily quota doesn't cost retries on every call. It's built with LangChain `with_fallbacks` over a `ChatGroq` subclass in `services/llm.py`. On a 16 GB Mac, chat answers via Ollama take 1–2 minutes. Embeddings: `EMBEDDING_PROVIDER` (default `ollama`), `OLLAMA_EMBED_MODEL` (default `nomic-embed-text`). Groq has no embeddings API. Changing the embedding model invalidates every store under `vectorstores/`, so rebuild them. The stores built with OpenAI ada-002 were moved to `vectorstores/_openai_ada002_backup/`. Ollama must be running (`ollama serve`) for embeddings even when the LLM is Groq. All code gets models from `services/llm.get_llm()` / `get_embeddings()`; never instantiate a provider class directly. Other vars: `OPENAI_API_KEY`/`GPT_MODEL` (only for `LLM_PROVIDER=openai`), `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT`, LangSmith/LangChain tracing vars, and `DB_CONNECTION_URL` (Postgres, required). The SQL is Postgres-specific (`DISTINCT ON`, `::text ILIKE`, `SERIAL`), so SQLite will not work.

`varys-frontend/.env` holds `VITE_API_BASE_URL`, which defaults to `http://localhost:8000`. A new frontend origin must also be added to the CORS `allow_origins` list in `api/app.py`.

## Architecture

### Pipeline stages (`main.py`)

Each stage reads the output of the one before it, either from files or from the database:

1. **scrape**: `scrapers/reddit_scraper.py` (PRAW, a fixed subreddit list and review keywords) → `data/raw/reddit_<Company>.json` Every Reddit API call goes through `RedditScraper._call`: paced about 1s apart, and retried on 429, 5xx and network errors with exponential backoff and equal jitter (honoring `Retry-After` / `x-ratelimit-reset`). A call that still fails after 6 attempts is skipped, not fatal. `run_scraping.reddit_scrape_lock()` (an `flock` on `data/raw/.reddit_scrape.lock`) lets only one pipeline scrape at a time, because all runs share one Reddit app's rate limit. `REDDIT_USER_AGENT` must stay unique and descriptive (app name, version and the Reddit username, as it is now); Reddit throttles generic agents harder.
2. **gather**: `services/run_pipeline.py` → `gather_reddit_mentions.py` splits posts and comments into mentions that contain the company name → `data/processed/reddit_mentions_<Company>.json`
3. **preprocess**: `services/preprocess_mentions.py` runs `chains/preprocessing_chain.py` only on mentions that are new → merged into `data/processed/enriched_mentions_<Company>.json` (the file accumulates across runs and is never overwritten). See "Re-runs take the diff" below.
4. **populate**: `services/populate_mentions_agentically.py` sends each mention through a tool-calling agent (`agents/mention_insert_agent.py` with `prompts/db_transformer_prompt.txt`). The agent never sees or echoes the full row. It gets a short mention ID (`m3`), the preprocessing sentiment and keywords, and the text cut to 1500 characters. It calls `insert_mention(mention_id, sentiment, keywords, rating)`, and the tool looks up the full mention it was given through `set_current_mention` (one at a time, so a wrong ID is rejected). Echoing whole posts as tool arguments burned Groq's output-token limit and caused most of Qwen's garbled tool calls. The DB write itself is `insert_mention_row`, which skips any row whose `(company, text)` already exists; `scripts/seed_db_from_json.py` calls it directly with no LLM. This makes one LLM call per row. The stored `type` is always the gather stage's `post`/`comment`. Older rows also contain LLM labels (`question`, `complaint`, …) from earlier agent versions.
5. **embed**: `services/embed_mentions_from_db.py` reads `mentions` back from the DB → FAISS store at `vectorstores/<company.lower()>_mentions`. Mentions are split into ~2000-character chunks first, because `nomic-embed-text` is capped at 2048 tokens

`config.VECTOR_DB_PATH` is unused. The real vector-store path is hard-coded in `embed_mentions_from_db.py` and `services/rag/retriever.py`, and the two must stay in sync.

**Re-runs take the diff.** Running the pipeline again for an existing company (the UI's "Check for new mentions" button, or `main.py <Company> --all`) re-scrapes, then only spends LLM calls on mentions that are not in the DB yet. `services/known_mentions.py` matches mentions on whitespace/case-normalized text (`mention_key`) against the DB, which is the source of truth. Preprocessing skips known mentions and reuses an earlier enrichment from the file when there is one. Populate sends only rows that aren't in the DB through the agent and retries each up to 3 times (models sometimes emit malformed tool calls or reply without calling the tool; success is read from the tool's `✅`/`⚠️` output). Rows that still fail stay in the enriched file and are retried on the next run without new preprocessing calls. `insert_mention` is `return_direct`, so each insert is one LLM call.

How the preprocessing chain behaves: `preprocess_prompt → translate_prompt → classify_prompt → parallel(sentiment_prompt, keywords_prompt)`. Prompts are plain `PromptTemplate` files in `prompts/` that use `{text}`, `{company_name}` and `{type}`. The chain returns only `sentiment` and `keywords`. The LLM-classified type feeds the sentiment prompt and is then dropped, so the stored `type` is the `post`/`comment` value set in the gather stage. `keywords` comes back as a comma-separated string, and the populate stage splits it into a list.

### Status tracking and the API trigger

`POST /run-script` in `api/app.py` starts `main.py <company> --limit=N --all` with `subprocess.Popen`, using the server's own interpreter (`sys.executable`) and working directory. It returns 409 if this API process already has a running pipeline for that company (tracked in memory, so a restart clears it), and it sets the status to "Started" before responding. Output goes to `logs/<company>_<ts>.log`. `main.py` writes progress strings ("Started", "Scraping Completed", …, "RAG Retriever Ready", then "Completed", "Completed with N items left" or "Failed") to the `companies` table through `services/companies.set_company_status`. The frontend's `ProcessingMonitor` polls `/company/status`, `/companies/active-processes` and `/logs/...`, so those status strings are a contract between `main.py` and the UI. `main.py` writes every status even when a stage was skipped. "Completed with N items left" (`services/companies.completed_status`) means N mentions failed to enrich or insert (usually rate limits); the next run retries them. The frontend treats any status starting with "Completed" as finished (`isRunFinished` in `src/lib/pipelineStatus.js`), and `/companies/active-processes` excludes them.

### Database

Tables are created with raw SQL in `services/db_setup.py` (`setup_tables()` runs when `main.py` is imported), not with SQLAlchemy metadata. There are three tables: `mentions`, `companies` and `chat_sessions`. The ORM models (`models/`) are used only for `companies` and `chat_sessions`. They don't share a declarative `Base`, and `Company` maps `name` as its primary key even though the table has a `SERIAL id`. `GET /companies` returns `DISTINCT company FROM mentions`, not rows from the `companies` table. Most read endpoints run raw SQL through `services.db_setup.engine`.

### RAG chat

`services/rag/chat.py` loads the session history from `chat_sessions` and builds a `ConversationalRetrievalChain` over the company's FAISS retriever (k=5). It then stores both the user turn and the AI turn back to the DB. A company's chat fails until its vector store exists. `agents/retrieval_agent.py` is not wired into the API. `/mentions` calls the `retrieve_mentions` tool directly.

### Frontend

React 19 + Vite 7 + Tailwind v4 + shadcn/ui (new-york style, JSX not TSX). The `@` alias points to `src/`, and shadcn primitives live in `src/components/ui/`. There is a single route, `/`, which renders `pages/Dashboard.jsx`: a tabbed view over `CompanySelector`, `DataView`, `Visualizations` (recharts), `ChatInterface`, `AddCompanyForm` and `ProcessingMonitor`. All backend calls go through `src/api/appApi.js`.

### Stale code

`scripts/monthly_run.py` imports a `scrape` function that does not exist in `scrapers/reddit_scraper.py`, so it does not run as written. Use `main.py` instead.
