"""Client-side AgentTracer: same step API as the server, but spans buffer
locally and POST to the collector's /api/ingest — asynchronously and fail-open,
so a down collector never breaks the agent being traced.
"""
import json
import os
import threading
import time
import urllib.request
import uuid
import warnings
from contextvars import ContextVar

PREVIEW_CHARS = 4000
STEP_TYPES = ("llm_call", "tool_call", "thinking", "decision", "final")
FLUSH_EVERY = 20  # steps buffered before an async flush

_current: ContextVar["AgentTracer | None"] = ContextVar("agenttrace_current", default=None)


def current_tracer() -> "AgentTracer | None":
    return _current.get()


class _Step:
    def __init__(self, tracer: "AgentTracer", type_: str, name: str, model: str | None):
        self.tracer = tracer
        self.type = type_
        self.name = name
        self.model = model
        self.fields: dict = {}
        self._start = 0.0

    def log(self, **fields) -> None:
        for key in ("input", "output"):
            if key in fields and fields[key] is not None:
                fields[key] = str(fields[key])[:PREVIEW_CHARS]
        self.fields.update(fields)

    def __enter__(self) -> "_Step":
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        latency_ms = self.fields.pop("latency_ms", None)
        if latency_ms is None:
            latency_ms = int((time.perf_counter() - self._start) * 1000)
        status = "error" if exc_type else "ok"
        if exc_type and "output" not in self.fields:
            self.fields["output"] = f"{exc_type.__name__}: {exc}"[:PREVIEW_CHARS]
        self.tracer._add_step({
            "type": self.type,
            "name": self.name,
            "model": self.model,
            "latency_ms": latency_ms,
            "status": status,
            **self.fields,
        })
        return False  # never swallow exceptions


class AgentTracer:
    def __init__(self, name: str, meta: dict | None = None,
                 endpoint: str | None = None, api_key: str | None = None):
        self.endpoint = (endpoint or os.getenv("AGENTTRACE_ENDPOINT", "http://localhost:8000")).rstrip("/")
        self.api_key = api_key or os.getenv("AGENTTRACE_API_KEY", "")
        self.id = "tr_" + uuid.uuid4().hex[:12]
        self.name = name
        self.meta = meta or {}
        self.started = time.time()
        self.ended: float | None = None
        self._status = "running"
        self._idx = 0
        self._finished = False
        self._pending: list[dict] = []
        self._lock = threading.Lock()
        self._warned = False
        _current.set(self)
        self._flush_async()  # register the trace so the viewer shows it as running

    def step(self, type_: str, name: str, model: str | None = None) -> _Step:
        if type_ not in STEP_TYPES:
            raise ValueError(f"unknown step type {type_!r}; expected one of {STEP_TYPES}")
        return _Step(self, type_, name, model)

    def finish(self, status: str = "completed") -> str:
        if not self._finished:
            self._finished = True
            self._status = status
            self.ended = time.time()
            self._flush()  # final flush is synchronous so short scripts don't lose data
        return self.id

    def _add_step(self, fields: dict) -> None:
        with self._lock:
            self._idx += 1
            self._pending.append({"idx": self._idx, **fields})
            full = len(self._pending) >= FLUSH_EVERY
        if full:
            self._flush_async()

    def _flush_async(self) -> None:
        threading.Thread(target=self._flush, daemon=True).start()

    def _flush(self) -> None:
        with self._lock:
            steps, self._pending = self._pending, []
        self._post({
            "trace": {
                "id": self.id,
                "name": self.name,
                "status": self._status,
                "started": self.started,
                "ended": self.ended,
                "meta": self.meta,
            },
            "steps": steps,
        })

    def _post(self, payload: dict) -> None:
        try:
            request = urllib.request.Request(
                self.endpoint + "/api/ingest",
                data=json.dumps(payload).encode(),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.api_key,
                },
                method="POST",
            )
            urllib.request.urlopen(request, timeout=5)
        except Exception as exc:
            if not self._warned:
                self._warned = True
                warnings.warn(f"agenttrace: could not reach collector at {self.endpoint} "
                              f"({exc}); tracing disabled for this run, agent unaffected")
