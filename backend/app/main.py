import hashlib
import secrets
import time
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

from . import auth, demo_agent, store
from .db import LEGACY_PROJECT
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


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    retention_days: int | None = Field(None, ge=1)


class ProjectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    retention_days: int | None = Field(None, ge=1)


class KeyCreate(BaseModel):
    label: str = ""


def _require_ingest_key(authorization: str | None) -> str:
    """Validate an ingest key and return the project it writes to."""
    if not authorization or not authorization.startswith("Bearer at_"):
        raise HTTPException(401, "missing or malformed ingest key (Authorization: Bearer at_...)")
    key_hash = hashlib.sha256(authorization.removeprefix("Bearer ").encode()).hexdigest()
    project_id = store.ingest_key_project(key_hash)
    if not project_id:
        raise HTTPException(401, "invalid or revoked ingest key")
    return project_id


def _owned_project(project_id: str, user: dict) -> dict:
    project = store.get_project(project_id)
    if not project or project["user_id"] != user["id"]:
        raise HTTPException(404, "project not found")
    return project


def _mint_key(project_id: str, label: str = "") -> str:
    key = "at_" + secrets.token_hex(16)
    store.add_ingest_key(
        "key_" + secrets.token_hex(6),
        hashlib.sha256(key.encode()).hexdigest(),
        label,
        project_id,
    )
    return key


@app.get("/api/health")
def health():
    return {"status": "ok", "mock": demo_agent.MOCK}


@app.post("/api/run")
def run_agent(req: RunRequest):
    if not req.question.strip():
        raise HTTPException(400, "question is empty")
    trace_id = demo_agent.run(req.question.strip())
    return {"trace_id": trace_id}


# --- auth ---

@app.post("/api/auth/signup")
def signup(creds: Credentials):
    user_id = "usr_" + secrets.token_hex(8)
    if not store.create_user(user_id, creds.email.lower(), auth.hash_password(creds.password)):
        raise HTTPException(409, "email already registered")
    store.create_project("proj_" + secrets.token_hex(6), user_id, "Default")
    return {"token": auth.make_token(user_id, creds.email.lower()), "email": creds.email.lower()}


@app.post("/api/auth/login")
def login(creds: Credentials):
    user = store.get_user_by_email(creds.email.lower())
    if not user or not auth.verify_password(creds.password, user["pw_hash"]):
        raise HTTPException(401, "invalid email or password")
    return {"token": auth.make_token(user["id"], user["email"]), "email": user["email"]}


@app.get("/api/auth/me")
def me(user: dict = Depends(auth.current_user)):
    return user


# --- projects & keys ---

@app.get("/api/projects")
def projects(user: dict = Depends(auth.current_user)):
    return store.list_projects(user["id"])


@app.post("/api/projects")
def create_project(req: ProjectCreate, user: dict = Depends(auth.current_user)):
    project_id = "proj_" + secrets.token_hex(6)
    store.create_project(project_id, user["id"], req.name, req.retention_days)
    return store.get_project(project_id)


@app.patch("/api/projects/{project_id}")
def patch_project(project_id: str, req: ProjectPatch,
                  user: dict = Depends(auth.current_user)):
    _owned_project(project_id, user)
    store.update_project(project_id, req.name, req.retention_days,
                         set_retention="retention_days" in req.model_fields_set)
    return store.get_project(project_id)


@app.get("/api/projects/{project_id}/keys")
def project_keys(project_id: str, user: dict = Depends(auth.current_user)):
    _owned_project(project_id, user)
    return store.list_keys(project_id)


@app.post("/api/projects/{project_id}/keys")
def mint_project_key(project_id: str, req: KeyCreate,
                     user: dict = Depends(auth.current_user)):
    _owned_project(project_id, user)
    return {"key": _mint_key(project_id, req.label)}


@app.delete("/api/projects/{project_id}/keys/{key_id}")
def revoke_key(project_id: str, key_id: str, user: dict = Depends(auth.current_user)):
    _owned_project(project_id, user)
    if not store.revoke_key(project_id, key_id):
        raise HTTPException(404, "key not found")
    return {"revoked": key_id}


@app.post("/api/keys")
def mint_key():
    """Mint an ingest key into the public legacy project. Shown once — only its
    hash is stored. Kept for pre-account (Phase 2) clients; new apps should mint
    per-project keys via POST /api/projects/{id}/keys.
    """
    return {"key": _mint_key(LEGACY_PROJECT)}


# --- ingest & traces ---

@app.post("/api/ingest")
def ingest(req: IngestRequest, authorization: str | None = Header(None)):
    project_id = _require_ingest_key(authorization)
    t = req.trace
    try:
        store.upsert_trace(t.id, t.name, t.status, t.started or time.time(),
                           t.ended, t.meta, project_id)
    except PermissionError:
        raise HTTPException(409, "trace id already exists in another project")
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
    store.prune_expired(project_id)
    return {"trace_id": t.id, "steps_ingested": len(req.steps)}


@app.get("/api/traces")
def traces(project: str | None = None, authorization: str | None = Header(None)):
    if project is None:
        return store.list_traces(LEGACY_PROJECT)
    user = auth.user_from_token(authorization)
    if not user:
        raise HTTPException(401, "login required")
    _owned_project(project, user)
    return store.list_traces(project)


@app.get("/api/traces/{trace_id}")
def trace_detail(trace_id: str, authorization: str | None = Header(None)):
    trace = store.get_trace(trace_id)
    if not trace:
        raise HTTPException(404, "Trace not found")
    if trace["project_id"] != LEGACY_PROJECT:
        user = auth.user_from_token(authorization)
        if not user:
            raise HTTPException(401, "login required")
        _owned_project(trace["project_id"], user)
    return trace


@app.post("/api/reset")
def reset():
    """Clear the public demo data. Account projects are untouched."""
    store.reset()
    return {"status": "reset"}


# Serve the viewer from the same origin (mounted after the API routes)
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
