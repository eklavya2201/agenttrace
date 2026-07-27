from types import SimpleNamespace

import pytest

from agenttrace import AgentTracer, cost, traced, traced_client


@pytest.fixture
def capture(monkeypatch):
    """Make _post synchronous and capture every payload instead of hitting HTTP."""
    payloads = []
    monkeypatch.setattr(AgentTracer, "_post", lambda self, payload: payloads.append(payload))
    monkeypatch.setattr(AgentTracer, "_flush_async", lambda self: self._flush())
    return payloads


def test_steps_buffer_and_flush_on_finish(capture):
    tracer = AgentTracer("sdk run", meta={"env": "test"})
    with tracer.step("llm_call", "plan", model="claude-opus-5") as s:
        s.log(input="q", output="a", tokens_in=5, tokens_out=7)
    with tracer.step("final", "done") as s:
        s.log(output="result")
    tracer.finish()

    final = capture[-1]
    assert final["trace"]["id"] == tracer.id
    assert final["trace"]["status"] == "completed"
    assert final["trace"]["ended"] is not None
    assert [(s["idx"], s["type"]) for s in final["steps"]] == [(1, "llm_call"), (2, "final")]
    assert final["steps"][0]["tokens_in"] == 5


def test_step_error_recorded_and_exception_propagates(capture):
    tracer = AgentTracer("failing run")
    with pytest.raises(ValueError):
        with tracer.step("tool_call", "boom"):
            raise ValueError("kaput")
    tracer.finish("failed")

    final = capture[-1]
    assert final["trace"]["status"] == "failed"
    step = final["steps"][0]
    assert step["status"] == "error"
    assert "kaput" in step["output"]


def test_payload_truncated_to_preview(capture):
    tracer = AgentTracer("big payload")
    with tracer.step("tool_call", "read") as s:
        s.log(output="x" * 10_000)
    tracer.finish()
    assert len(capture[-1]["steps"][0]["output"]) == 4000


def test_fail_open_when_collector_down(monkeypatch):
    monkeypatch.setattr(AgentTracer, "_flush_async", lambda self: None)
    tracer = AgentTracer("offline run", endpoint="http://127.0.0.1:1")
    with tracer.step("final", "done"):
        pass
    with pytest.warns(UserWarning, match="could not reach collector"):
        assert tracer.finish() == tracer.id  # never raises


def test_traced_decorator_uses_current_tracer(capture):
    tracer = AgentTracer("decorated run")

    @traced("tool_call")
    def add(a, b):
        return a + b

    assert add(2, 3) == 5
    tracer.finish()
    step = capture[-1]["steps"][0]
    assert (step["type"], step["name"]) == ("tool_call", "add")
    assert step["input"] == "2, 3"
    assert step["output"] == "5"


def test_traced_without_tracer_is_noop():
    from agenttrace.tracer import _current
    _current.set(None)

    @traced
    def mul(a, b):
        return a * b

    assert mul(3, 4) == 12  # runs untraced, no error


def test_traced_client_logs_model_tokens_cost(capture):
    tracer = AgentTracer("anthropic run")

    response = SimpleNamespace(
        usage=SimpleNamespace(input_tokens=1000, output_tokens=500),
        content=[SimpleNamespace(type="text", text="hello back")],
    )
    fake = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: response))

    client = traced_client(fake)
    result = client.messages.create(
        model="claude-opus-5", max_tokens=100,
        messages=[{"role": "user", "content": "hello"}],
    )
    assert result is response
    tracer.finish()

    step = capture[-1]["steps"][0]
    assert step["model"] == "claude-opus-5"
    assert step["tokens_in"] == 1000
    assert step["output"] == "hello back"
    assert step["cost"] == pytest.approx(cost("claude-opus-5", 1000, 500))


def test_cost_table_and_prefix_match():
    assert cost("claude-opus-5", 1_000_000, 0) == 5.00
    assert cost("claude-sonnet-5", 0, 1_000_000) == 15.00
    assert cost("claude-haiku-4-5-20251001", 1_000_000, 1_000_000) == 6.00  # prefix match
    assert cost("some-unknown-model", 1000, 1000) == 0.0
    assert cost(None, 1000, 1000) == 0.0
