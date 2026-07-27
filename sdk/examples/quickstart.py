"""10-line quickstart: run an AgentTrace server, mint a key, then:

    set AGENTTRACE_API_KEY=at_...   (curl -X POST http://localhost:8000/api/keys)
    python quickstart.py            -> trace appears in the viewer
"""
from agenttrace import AgentTracer, traced

tracer = AgentTracer("quickstart: add two numbers")

@traced("tool_call")
def add(a, b):
    return a + b

with tracer.step("thinking", "plan") as s:
    s.log(output="I'll add the numbers with my add tool.")
add(2, 3)
tracer.finish()
print(f"trace: {tracer.id} — open http://localhost:8000 to replay it")
