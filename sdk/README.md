# agenttrace (SDK)

Client SDK for [AgentTrace](https://github.com/eklavya2201/agenttrace) — wrap any agent loop and ship spans to an AgentTrace server over HTTP.

```bash
pip install -e sdk           # from the repo root (PyPI publish pending)
```

## Setup

```bash
# mint an ingest key on your AgentTrace server
curl -X POST http://localhost:8000/api/keys
# -> {"key": "at_..."}

export AGENTTRACE_ENDPOINT=http://localhost:8000   # default
export AGENTTRACE_API_KEY=at_...
```

## Usage

```python
from agenttrace import AgentTracer, traced, traced_client

tracer = AgentTracer("research: quantum computing")

# manual steps — identical API to the server-side tracer
with tracer.step("llm_call", "plan", model="claude-opus-5") as s:
    s.log(input=prompt, output=text, tokens_in=120, tokens_out=300)

# decorate tool functions
@traced("tool_call")
def web_search(query): ...

# or wrap the Anthropic client once — every messages.create is logged
# with model, tokens and cost automatically
import anthropic
client = traced_client(anthropic.Anthropic())

tracer.finish()
```

**Fail-open by design**: spans buffer locally and POST in the background; if the collector is down you get one warning and your agent runs unaffected.
