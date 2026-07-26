import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean():
    store.reset()
    yield


def test_health_reports_mock_mode():
    r = client.get("/api/health").json()
    assert r["status"] == "ok"
    assert r["mock"] is True


def test_run_produces_full_trace():
    r = client.post("/api/run", json={"question": "How does RAG work?"})
    assert r.status_code == 200
    trace_id = r.json()["trace_id"]

    detail = client.get(f"/api/traces/{trace_id}").json()
    assert detail["status"] == "completed"
    types = [s["type"] for s in detail["trace_steps"]]
    # plan → decision → 2 searches → synthesis → final
    assert types == ["llm_call", "decision", "tool_call", "tool_call", "llm_call", "final"]
    assert detail["cost"] > 0
    assert detail["tokens"] > 0
    assert detail["errors"] == 0


def test_list_traces_shows_aggregates():
    client.post("/api/run", json={"question": "SQL vs NoSQL?"})
    traces = client.get("/api/traces").json()
    assert len(traces) == 1
    assert traces[0]["steps"] == 6
    assert traces[0]["cost"] > 0


def test_empty_question_rejected():
    assert client.post("/api/run", json={"question": "  "}).status_code == 400


def test_unknown_trace_404():
    assert client.get("/api/traces/tr_nope").status_code == 404


def test_reset_clears_everything():
    client.post("/api/run", json={"question": "test"})
    client.post("/api/reset")
    assert client.get("/api/traces").json() == []
