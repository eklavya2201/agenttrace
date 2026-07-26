import pytest

from app import store
from app.tracer import AgentTracer


@pytest.fixture(autouse=True)
def clean():
    store.init()
    store.reset()
    yield


def test_trace_records_steps_in_order():
    tracer = AgentTracer("test run")
    with tracer.step("llm_call", "plan", model="claude-sonnet-5") as s:
        s.log(input="prompt", output="a plan", tokens_in=100, tokens_out=50, cost=0.001)
    with tracer.step("tool_call", "web_search") as s:
        s.log(input="query", output="results")
    tracer.finish()

    trace = store.get_trace(tracer.id)
    assert trace["status"] == "completed"
    assert trace["steps"] == 2
    assert [s["name"] for s in trace["trace_steps"]] == ["plan", "web_search"]
    assert trace["trace_steps"][0]["model"] == "claude-sonnet-5"
    assert trace["tokens"] == 150
    assert trace["cost"] == pytest.approx(0.001)


def test_step_exception_recorded_as_error_and_propagates():
    tracer = AgentTracer("failing run")
    with pytest.raises(ValueError):
        with tracer.step("tool_call", "broken_tool"):
            raise ValueError("tool exploded")
    tracer.finish("failed")

    trace = store.get_trace(tracer.id)
    assert trace["status"] == "failed"
    assert trace["errors"] == 1
    step = trace["trace_steps"][0]
    assert step["status"] == "error"
    assert "tool exploded" in step["output"]


def test_unknown_step_type_rejected():
    tracer = AgentTracer("bad type")
    with pytest.raises(ValueError):
        tracer.step("teleport", "nope")


def test_long_payloads_truncated():
    tracer = AgentTracer("big io")
    with tracer.step("llm_call", "huge") as s:
        s.log(input="x" * 100_000, output="y" * 100_000)
    tracer.finish()
    step = store.get_trace(tracer.id)["trace_steps"][0]
    assert len(step["input"]) <= 4000
    assert len(step["output"]) <= 4000


def test_latency_measured_when_not_supplied():
    tracer = AgentTracer("timing")
    with tracer.step("decision", "pick"):
        pass
    tracer.finish()
    assert store.get_trace(tracer.id)["trace_steps"][0]["latency_ms"] >= 0
