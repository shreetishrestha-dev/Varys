from typing import Optional
from requests import Session
from sqlalchemy import text

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from models.companies import Company
from tools.retrieve_mentions_tool import retrieve_mentions

from services.rag.chat import get_rag_response, get_memory
from services.llm import is_rate_limit_error
from services.db_setup import engine
from services.companies import get_company_status, set_company_status

from schemas.chat_input import ChatInput
from schemas.script_run_request import ScriptRunRequest

from config import DB_CONNECTION_URL

import subprocess
import os
import sys
import time

from config import DB_CONNECTION_URL
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "https://varysnp.netlify.app"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def index():
    return {"message": "Company Review API is running 🚀"}

@app.get("/mentions")
def get_mentions(
    company: str = Query(...),
    type: Optional[str] = Query(None),
    sentiment: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    limit: int = Query(10)
):
    input_data = {"company": company, "limit": limit}
    if type is not None:
        input_data["type"] = type
    if sentiment is not None:
        input_data["sentiment"] = sentiment
    if keyword is not None:
        input_data["keyword"] = keyword

    return retrieve_mentions.invoke(input_data)

@app.get("/sentiment-breakdown")
def sentiment_breakdown(company: str):
    query = """
        SELECT sentiment, COUNT(*) as count
        FROM mentions
        WHERE company = :company
        GROUP BY sentiment
        ORDER BY count DESC
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), {"company": company}).fetchall()
        return [{"sentiment": row[0], "count": row[1]} for row in result]
    
@app.get("/mention-types")
def mention_type_breakdown(company: str):
    query = """
        SELECT type, COUNT(*) as count
        FROM mentions
        WHERE company = :company
        GROUP BY type
        ORDER BY count DESC
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), {"company": company}).fetchall()
        return [{"type": row[0], "count": row[1]} for row in result]
    
@app.post("/chat", responses={503: {"description": "The LLM provider is rate-limiting us; retry later"}})
def chat_with_rag(input: ChatInput):
    try:
        answer = get_rag_response(
            company=input.company,
            query=input.query,
            session_id=input.session_id
        )
    except Exception as e:
        if not is_rate_limit_error(e):
            raise
        # Free-tier token/request limits: tell the user plainly instead of a bare 500.
        retry_after = _retry_after_seconds(e)
        when = f"in about {retry_after} seconds" if retry_after else "in a minute"
        raise HTTPException(
            status_code=503,
            detail=f"The AI model is rate-limited right now (Groq free tier). Please try again {when}.",
            headers={"Retry-After": str(retry_after or 60)},
        )
    return {"answer": answer}


def _retry_after_seconds(error: Exception) -> Optional[int]:
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return max(1, round(float(headers.get("retry-after"))))
    except (TypeError, ValueError):
        return None

@app.get("/chat/history")
def get_chat_history(company: str = Query(...), session_id: str = Query(...)):
    history = get_memory(session_id=session_id, company=company)
    return {"history": [{"role": r, "message": m} for r, m in history]}

@app.get("/keywords-breakdown")
def keywords_breakdown(company: str):
    query = """
        SELECT keywords
        FROM mentions
        WHERE company = :company
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), {"company": company}).fetchall()
        keywords = []
        for row in result:
            keywords.extend(row[0] if isinstance(row[0], list) else [])
        from collections import Counter
        counter = Counter(keywords)
        return [{"keyword": k, "count": v} for k, v in counter.most_common()]

@app.get("/companies")
def get_companies():
    query = """
        SELECT DISTINCT company FROM mentions
    """
    with engine.connect() as conn:
        result = conn.execute(text(query)).fetchall()
        return [row[0] for row in result]
    

# Pipelines started by this API process, by company. Used to refuse a second run for a
# company whose pipeline is still going (e.g. a double-clicked "check for new mentions").
# In-memory on purpose: a crashed or restarted server can't leave a company locked.
_running_pipelines: dict[str, subprocess.Popen] = {}

@app.post("/run-script", responses={
    409: {"description": "A pipeline for this company is already running"},
    500: {"description": "The pipeline process could not be started"},
})
def run_company_script(request: ScriptRunRequest):
    """Run the pipeline for a company. Works for new and existing companies: the pipeline
    takes the diff against the DB, so a re-run only enriches and inserts new mentions."""
    running = _running_pipelines.get(request.company)
    if running and running.poll() is None:
        raise HTTPException(status_code=409, detail=f"A pipeline for '{request.company}' is already running.")

    try:
        log_dir = "logs"
        os.makedirs(log_dir, exist_ok=True)
        filename = f"{request.company}_{int(time.time())}.log"
        log_file = os.path.join(log_dir, filename)

        command = [sys.executable, "main.py", request.company, f"--limit={request.limit}", f"--log-file={filename}"]
        if request.all_steps:
            command.append("--all")

        # Unbuffered: with stdout redirected to a file, Python would otherwise hold prints back
        # (~8 KB at a time), and the monitor's log panel would look frozen during long steps.
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        with open(log_file, "w") as f:
            process = subprocess.Popen(command, stdout=f, stderr=subprocess.STDOUT, text=True, env=env)
        _running_pipelines[request.company] = process
        # main.py sets this too, but only after its imports load (a few seconds). Until then a
        # re-run company would still read "Completed" and not show up as active in the monitor.
        set_company_status(request.company, "Started", log_file=filename)

        return {
            "command": " ".join(command),
            "message": f"Script for '{request.company}' started successfully.",
            "pid": process.pid,
            "log_file": log_file,
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.get("/logs/{logfile}")
def get_log_file(logfile: str):
    log_path = os.path.join("logs", logfile)
    if not os.path.isfile(log_path):
        raise HTTPException(status_code=404, detail="Log file not found")
    with open(log_path, "r") as f:
        log_content = f.read()
    return PlainTextResponse(content=log_content)

@app.get("/company/status")
def check_status(company: str):
    return {"status": get_company_status(company)}

@app.get("/chat/all-history")
def get_all_chat_histories(company: str = Query(...)):
    query = """
        SELECT session_id, role, message, timestamp
        FROM chat_sessions
        WHERE company = :company
        ORDER BY session_id, timestamp
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), {"company": company}).fetchall()

    from collections import defaultdict
    grouped = defaultdict(list)
    for session_id, role, message, timestamp in result:
        grouped[session_id].append({
            "role": role,
            "message": message,
            "timestamp": timestamp.isoformat() if hasattr(timestamp, "isoformat") else timestamp
        })

    return {"histories": dict(grouped)}

@app.get("/chat/recent-questions")
def get_recent_questions(company: str = Query(...), limit: int = Query(10)):
    query = """
        SELECT DISTINCT ON (message) message, timestamp
        FROM chat_sessions
        WHERE company = :company AND role = 'user'
        ORDER BY message, timestamp DESC
        LIMIT :limit
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), {"company": company, "limit": limit}).fetchall()
        return {"questions": [row[0] for row in result]}


# New route to fetch active processes from the backend
@app.get("/companies/active-processes")
def get_active_processes():
    query = """
        SELECT name, status, updated_at, log_file
        FROM companies
        WHERE status <> 'Failed' AND status NOT LIKE 'Completed%'  -- incl. "Completed with N items left"
        ORDER BY updated_at DESC
    """
    with engine.connect() as conn:
        result = conn.execute(text(query)).fetchall()
        return [
            {
                "company": row[0],
                "status": row[1],
                "lastUpdated": row[2].isoformat() if hasattr(row[2], "isoformat") else row[2],
                "log_file": row[3],
                "currentStatus": row[1],
                "startTime": row[2],
                "isCompleted": row[1] == "RAG Retriever Ready"
            }
            for row in result
        ]
        
@app.get("/logs/list")
def list_log_files(company: str = Query(...)):
    """List all log files for a specific company"""
    try:
        log_dir = "logs"
        if not os.path.exists(log_dir):
            return []
        
        # Find all log files for this company
        log_files = []
        for filename in os.listdir(log_dir):
            if filename.startswith(f"{company}_") and filename.endswith(".log"):
                log_path = os.path.join(log_dir, filename)
                if os.path.isfile(log_path):
                    # Get file stats
                    stat = os.stat(log_path)
                    log_files.append({
                        "filename": filename,
                        "path": f"logs/{filename}",
                        "size": stat.st_size,
                        "created": stat.st_ctime,
                        "modified": stat.st_mtime
                    })
        
        # Sort by creation time, newest first
        log_files.sort(key=lambda x: x["created"], reverse=True)
        return log_files
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))