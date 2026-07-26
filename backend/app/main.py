from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import demo_agent, store

app = FastAPI(title="AgentTrace API")
store.init()


class RunRequest(BaseModel):
    question: str


@app.get("/api/health")
def health():
    return {"status": "ok", "mock": demo_agent.MOCK}


@app.post("/api/run")
def run_agent(req: RunRequest):
    if not req.question.strip():
        raise HTTPException(400, "question is empty")
    trace_id = demo_agent.run(req.question.strip())
    return {"trace_id": trace_id}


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
