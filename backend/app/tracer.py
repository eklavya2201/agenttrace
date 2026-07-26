"""AgentTrace core: a tiny tracing API you wrap around any agent loop.

Usage:
    tracer = AgentTracer("research: quantum computing")
    with tracer.step("llm_call", "plan", model="claude-sonnet-5") as s:
        ...call the model...
        s.log(input=prompt, output=text, tokens_in=120, tokens_out=300, cost=0.0008)
    tracer.finish()

Every step records type, name, model, input/output previews, token counts,
cost, latency and status. A step that raises is recorded as an error — the
exception still propagates.
"""
import time
import uuid

from . import store

PREVIEW_CHARS = 4000  # inputs/outputs are stored truncated — traces are for debugging, not archival

STEP_TYPES = ("llm_call", "tool_call", "thinking", "decision", "final")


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
        store.add_step(
            self.tracer.id,
            self.tracer._next_index(),
            type=self.type,
            name=self.name,
            model=self.model,
            latency_ms=latency_ms,
            status=status,
            **self.fields,
        )
        return False  # never swallow exceptions


class AgentTracer:
    def __init__(self, name: str, meta: dict | None = None):
        self.id = "tr_" + uuid.uuid4().hex[:12]
        self.name = name
        self._idx = 0
        self._finished = False
        store.init()
        store.create_trace(self.id, name, meta)

    def _next_index(self) -> int:
        self._idx += 1
        return self._idx

    def step(self, type_: str, name: str, model: str | None = None) -> _Step:
        if type_ not in STEP_TYPES:
            raise ValueError(f"unknown step type {type_!r}; expected one of {STEP_TYPES}")
        return _Step(self, type_, name, model)

    def finish(self, status: str = "completed") -> str:
        if not self._finished:
            store.finish_trace(self.id, status)
            self._finished = True
        return self.id
