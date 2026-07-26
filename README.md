# AgentTrace 🛰️

[![CI](https://github.com/eklavya2201/agenttrace/actions/workflows/ci.yml/badge.svg)](https://github.com/eklavya2201/agenttrace/actions/workflows/ci.yml)

**A flight recorder for LLM agents.** Wrap any agent loop with AgentTrace and every LLM call, tool call and decision is recorded — tokens, cost, latency, inputs and outputs — then replayed as a timeline you can actually debug.

> When agents misbehave in production, the daily reality is staring at traces: why did it loop? why did it pick the wrong tool? where did 50k tokens go? AgentTrace is that debugging surface, small enough to read in one sitting.

Together with [InterviewOps](https://github.com/eklavya2201/InterviewOPS) (evals) and [TokenMeter](https://github.com/eklavya2201/Token-Meter) (cost), this completes the three pillars of production LLM engineering: **evals → cost → observability**.

## The tracing API

```python
from app.tracer import AgentTracer

tracer = AgentTracer("research: quantum computing")

with tracer.step("llm_call", "plan", model="claude-sonnet-5") as s:
    text, t_in, t_out = call_the_model(prompt)
    s.log(input=prompt, output=text, tokens_in=t_in, tokens_out=t_out, cost=0.0008)

with tracer.step("tool_call", "web_search") as s:
    results = search(query)
    s.log(input=query, output=results)

tracer.finish()  # trace is now replayable in the viewer
```

- Step types: `llm_call` · `tool_call` · `thinking` · `decision` · `final`
- A step that **raises** is recorded as an error (with the exception message) and the exception still propagates — tracing never changes agent behavior
- Payloads are stored truncated (4k chars) — traces are for debugging, not archival
- Everything lands in SQLite; the viewer renders it live

## What a trace looks like

```
research: How does RAG work and when does it fail?     completed · 6 steps · 405 tok · $0.0041 · 5.2s
  1. [llm_call ] plan searches       1150ms   74 tok   claude-sonnet-5
  2. [decision ] select tools           3ms
  3. [tool_call] web_search           340ms
  4. [tool_call] web_search           340ms
  5. [llm_call ] synthesize answer   3400ms  331 tok   claude-opus-4-8
  6. [final    ] deliver answer         1ms
```

The web viewer shows this as an interactive timeline: color-coded step types, latency bars, expandable inputs/outputs, error highlighting, and per-trace cost/token totals.

## Run locally

```bash
cd backend
python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open **http://localhost:8000**, type a question, and watch the bundled research agent get traced live (plan → tool selection → searches → synthesis).

## Two modes: free demo vs real API

| | Demo mode (default) | Real mode |
|---|---|---|
| Trigger | `ANTHROPIC_API_KEY` **not set** | key set in `backend/.env` |
| Agent's LLM calls | Scripted episodes | Real Claude calls (Sonnet plans, Opus synthesizes) |
| Tracing, timing, cost math | **Real** — identical pipeline | Real |
| Cost | ₹0 | Fractions of a cent per run |

## API

| Endpoint | What it does |
|---|---|
| `POST /api/run` | `{question}` → runs the traced demo agent, returns `trace_id` |
| `GET /api/traces` | All traces with aggregates (steps, tokens, cost, latency, errors) |
| `GET /api/traces/{id}` | Full trace with ordered steps and payloads |
| `GET /api/health` | `{status, mock}` |
| `POST /api/reset` | Clear all traces |

## Tests

11 tests cover the tracer contract (ordering, error capture, truncation, timing) and the API. CI runs on every push:

```bash
pip install -r backend/requirements-dev.txt
cd backend && python -m pytest tests -q
```

## Deploy (Render, free tier)

`render.yaml` blueprint included: render.com → **New → Blueprint** → connect this repo → deploy. Runs in demo mode (zero API cost) until you add `ANTHROPIC_API_KEY`.

## Roadmap

- [ ] Pip-installable client (`pip install agenttrace`) that POSTs spans to a remote collector
- [ ] Nested spans (sub-agent trees, not just flat timelines)
- [ ] Trace diffing: compare two runs of the same task side by side
- [ ] Alerts: flag runs that exceed token/cost/latency budgets
- [ ] OpenTelemetry export
