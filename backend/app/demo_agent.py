"""A small research agent used to generate traces.

Mock mode (no API key): scripted episode with realistic tokens/latency — the
tracing pipeline is identical. Real mode: actual Claude calls for planning and
synthesis; the search "tool" stays local so runs cost fractions of a cent.
"""
import os

import anthropic

from .tracer import AgentTracer

MOCK = not os.getenv("ANTHROPIC_API_KEY")

PLANNER_MODEL = "claude-sonnet-5"
SYNTH_MODEL = "claude-opus-4-8"

# (input $/MTok, output $/MTok)
_PRICES = {"claude-sonnet-5": (3.00, 15.00), "claude-opus-4-8": (5.00, 25.00)}

_client = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _cost(model: str, tokens_in: int, tokens_out: int) -> float:
    inp, out = _PRICES[model]
    return round((tokens_in * inp + tokens_out * out) / 1_000_000, 8)


def _search(query: str) -> str:
    """Local 'web search' tool — canned corpus so demo runs are self-contained."""
    return (
        f"[result 1] Overview article covering '{query}' with key definitions and context.\n"
        f"[result 2] Technical deep-dive on '{query}' including trade-offs and benchmarks.\n"
        f"[result 3] Recent discussion thread comparing practical approaches to '{query}'."
    )


def _llm(model: str, prompt: str, max_tokens: int) -> tuple[str, int, int]:
    response = _get_client().messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    text = next(b.text for b in response.content if b.type == "text")
    return text, response.usage.input_tokens, response.usage.output_tokens


def run(question: str) -> str:
    """Run one research episode; returns the trace id."""
    tracer = AgentTracer(f"research: {question[:60]}", meta={"question": question, "mock": MOCK})
    try:
        # 1. Plan
        plan_prompt = (
            f"You are a research agent. For the question below, list exactly two short web "
            f"search queries (one per line, nothing else) that together would answer it.\n\n"
            f"Question: {question}"
        )
        with tracer.step("llm_call", "plan searches", model=PLANNER_MODEL) as s:
            if MOCK:
                plan = f"{question} overview\n{question} trade-offs and best practices"
                s.log(input=plan_prompt, output=plan, tokens_in=len(plan_prompt) // 4,
                      tokens_out=24, cost=_cost(PLANNER_MODEL, len(plan_prompt) // 4, 24),
                      latency_ms=1150)
            else:
                plan, t_in, t_out = _llm(PLANNER_MODEL, plan_prompt, 256)
                s.log(input=plan_prompt, output=plan, tokens_in=t_in, tokens_out=t_out,
                      cost=_cost(PLANNER_MODEL, t_in, t_out))

        queries = [q.strip("-• ").strip() for q in plan.splitlines() if q.strip()][:2]

        # 2. Decide + search
        with tracer.step("decision", "select tools") as s:
            s.log(output=f"web_search x{len(queries)}: {queries}", latency_ms=3 if MOCK else None)

        snippets = []
        for q in queries:
            with tracer.step("tool_call", "web_search") as s:
                result = _search(q)
                snippets.append(result)
                s.log(input=q, output=result, latency_ms=340 if MOCK else None)

        # 3. Synthesize
        synth_prompt = (
            f"Question: {question}\n\nSearch results:\n" + "\n\n".join(snippets) +
            "\n\nWrite a concise, well-structured answer (under 200 words) using the results."
        )
        with tracer.step("llm_call", "synthesize answer", model=SYNTH_MODEL) as s:
            if MOCK:
                answer = (
                    f"Here's what the research shows about \"{question}\": the overview sources "
                    "establish the core definitions, while the technical deep-dives highlight the "
                    "practical trade-offs. In short, start from first principles, compare the main "
                    "approaches on cost and complexity, and validate the choice against a small "
                    "benchmark before committing. (Demo mode: this synthesis is simulated — the "
                    "trace you are viewing, including every timing and cost figure, is real.)"
                )
                s.log(input=synth_prompt, output=answer, tokens_in=len(synth_prompt) // 4,
                      tokens_out=95, cost=_cost(SYNTH_MODEL, len(synth_prompt) // 4, 95),
                      latency_ms=3400)
            else:
                answer, t_in, t_out = _llm(SYNTH_MODEL, synth_prompt, 1024)
                s.log(input=synth_prompt, output=answer, tokens_in=t_in, tokens_out=t_out,
                      cost=_cost(SYNTH_MODEL, t_in, t_out))

        # 4. Final
        with tracer.step("final", "deliver answer") as s:
            s.log(output=answer, latency_ms=1 if MOCK else None)

        tracer.finish("completed")
    except Exception:
        tracer.finish("failed")
        raise
    return tracer.id
