import hashlib
import secrets
import time
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import demo_agent, store
from .tracer import PREVIEW_CHARS

app = FastAPI(title="AgentTrace API")
store.init()


class RunRequest(BaseModel):
    question: str


class IngestStep(BaseModel):
    type: Literal["llm_call", "tool_call", "thinking", "decision", "final"]
    name: str
    idx: int | None = None
    model: str | None = None
    input: str | None = None
    output: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    latency_ms: int = 0
    status: Literal["ok", "error"] = "ok"


class IngestTrace(BaseModel):
    id: str
    name: str
    status: Literal["running", "completed", "failed"] = "running"
    started: float | None = None
    ended: float | None = None
    meta: dict = {}


class IngestRequest(BaseModel):
    trace: IngestTrace
    steps: list[IngestStep] = []


def _require_ingest_key(authorization: str | None) -> None:
    if not authorization or not authorization.startswith("Bearer at_"):
        raise HTTPException(401, "missing or malformed ingest key (Authorization: Bearer at_...)")
    key_hash = hashlib.sha256(authorization.removeprefix("Bearer ").encode()).hexdigest()
    if not store.ingest_key_valid(key_hash):
        raise HTTPException(401, "invalid ingest key")


@app.get("/api/health")
def health():
    return {"status": "ok", "mock": demo_agent.MOCK}


@app.post("/api/run")
def run_agent(req: RunRequest):
    if not req.question.strip():
        raise HTTPException(400, "question is empty")
    trace_id = demo_agent.run(req.question.strip())
    return {"trace_id": trace_id}


@app.post("/api/keys")
def mint_key():
    """Mint an ingest key. Shown once — only its hash is stored.

    Open until Phase 3 adds accounts; keys scope what external apps may ingest.
    """
    key = "at_" + secrets.token_hex(16)
    store.add_ingest_key(
        "key_" + secrets.token_hex(6),
        hashlib.sha256(key.encode()).hexdigest(),
    )
    return {"key": key}


@app.post("/api/ingest")
def ingest(req: IngestRequest, authorization: str | None = Header(None)):
    _require_ingest_key(authorization)
    t = req.trace
    store.upsert_trace(t.id, t.name, t.status, t.started or time.time(), t.ended, t.meta)
    next_idx = store.step_count(t.id) + 1
    for i, s in enumerate(req.steps):
        store.add_step(
            t.id,
            s.idx if s.idx is not None else next_idx + i,
            type=s.type,
            name=s.name,
            model=s.model,
            input=s.input[:PREVIEW_CHARS] if s.input else s.input,
            output=s.output[:PREVIEW_CHARS] if s.output else s.output,
            tokens_in=s.tokens_in,
            tokens_out=s.tokens_out,
            cost=s.cost,
            latency_ms=s.latency_ms,
            status=s.status,
        )
    return {"trace_id": t.id, "steps_ingested": len(req.steps)}


@app.get("/api/traces")
def traces():
    return store.list_traces()


@app.get("/api/traces/{trace_id}")
def trace_detail(trace_id: str):
    trace = store.get_trace(trace_id)
    if not trace:
        raise HTTPException(404, "Trace not found")
    return trace


@app.post("/api/reset")
def reset():
    store.reset()
    return {"status": "reset"}


# Serve the viewer from the same origin (mounted after the API routes)
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
