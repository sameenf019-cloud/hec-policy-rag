"""
main.py - HEC Policy Multi-Agent RAG: FastAPI backend

Endpoints:
  POST /api/chat      -> runs Router -> Auditor -> Citation pipeline
  GET  /api/policies  -> list of indexed policies
  POST /api/upload    -> upload a PDF and index it
  GET  /api/health    -> simple status check

Run from the backend/ folder with the venv active:
    uvicorn main:app --reload --port 8000
Interactive docs: http://127.0.0.1:8000/docs
"""

import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agents import LLMError, run_pipeline
from ingest import DOCS_DIR, get_collection, get_embedder, ingest_pdf, list_indexed_policies


# ----------------------------------------------------------------------------
# Startup: load the embedding model once, so the first request is not slow
# ----------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        get_embedder()
        get_collection()
    except Exception as error:
        print(f"[startup] warm-up failed (the first request will load lazily): {error}")
    yield


app = FastAPI(title="HEC Policy Multi-Agent RAG", version="1.0.0", lifespan=lifespan)

# Allow the React (Vite) dev server to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------------------------------------------------------
# Request models
# ----------------------------------------------------------------------------
class ChatTurn(BaseModel):
    role: str = Field(..., description="'user' or 'assistant'")
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    policy_ids: Optional[List[str]] = None   # None or [] = search all policies
    history: Optional[List[ChatTurn]] = None  # previous chat messages (for follow-ups)


# ----------------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------------
@app.get("/api/health")
def health():
    collection = get_collection()
    return {"status": "ok", "chunks_indexed": collection.count()}


@app.get("/api/policies")
def policies():
    return {"policies": list_indexed_policies()}


@app.post("/api/chat")
def chat(req: ChatRequest):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message is empty.")

    policy_ids = req.policy_ids or None
    if policy_ids:
        valid = {p["policy_id"] for p in list_indexed_policies()}
        unknown = [p for p in policy_ids if p not in valid]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown policy_id: {', '.join(unknown)}")

    history = [turn.model_dump() for turn in (req.history or [])]

    try:
        return run_pipeline(message, policy_ids=policy_ids, history=history)
    except LLMError as error:
        raise HTTPException(status_code=503, detail=str(error))


@app.post("/api/upload")
def upload(
    file: UploadFile = File(...),
    policy_id: Optional[str] = Form(None),
    policy_name: Optional[str] = Form(None),
):
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    target = DOCS_DIR / filename
    with target.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        stats = ingest_pdf(target, policy_id=policy_id or None, policy_name=policy_name or None)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except Exception as error:
        raise HTTPException(status_code=500, detail=f"Indexing failed: {error}")

    return {"message": "Policy indexed successfully.", "policy": stats}