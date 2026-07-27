"""AgentTrace client SDK — trace any agent, ship spans to an AgentTrace server.

    from agenttrace import AgentTracer, traced, traced_client

    tracer = AgentTracer("my agent run")          # AGENTTRACE_ENDPOINT / AGENTTRACE_API_KEY
    with tracer.step("llm_call", "plan", model="claude-opus-5") as s:
        s.log(input=prompt, output=text, tokens_in=10, tokens_out=20)
    tracer.finish()
"""
from .decorators import traced
from .instrument import traced_client
from .pricing import MODEL_PRICES, cost
from .tracer import AgentTracer, STEP_TYPES, current_tracer

__version__ = "0.1.0"
__all__ = ["AgentTracer", "traced", "traced_client", "current_tracer",
           "cost", "MODEL_PRICES", "STEP_TYPES", "__version__"]
