import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean():
    store.reset()
    yield


def _mint() -> str:
    return client.post("/api/keys").json()["key"]


def _auth(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def _payload(status="completed"):
    return {
        "trace": {"id": "tr_ext000000001", "name": "external run",
                  "status": status, "meta": {"sdk": "test"}},
        "steps": [
            {"idx": 1, "type": "llm_call", "name": "plan", "model": "claude-sonnet-5",
             "input": "plan it", "output": "the plan", "tokens_in": 10, "tokens_out": 20,
             "cost": 0.00033, "latency_ms": 900},
            {"idx": 2, "type": "final", "name": "deliver answer", "output": "done"},
        ],
    }


def test_minted_key_has_expected_prefix():
    assert _mint().startswith("at_")


def test_ingest_rejects_missing_key():
    assert client.post("/api/ingest", json=_payload()).status_code == 401


def test_ingest_rejects_invalid_key():
    r = client.post("/api/ingest", json=_payload(), headers=_auth("at_" + "0" * 32))
    assert r.status_code == 401


def test_ingest_with_valid_key_creates_trace():
    r = client.post("/api/ingest", json=_payload(), headers=_auth(_mint()))
    assert r.status_code == 200
    assert r.json() == {"trace_id": "tr_ext000000001", "steps_ingested": 2}

    detail = client.get("/api/traces/tr_ext000000001").json()
    assert detail["status"] == "completed"
    assert detail["meta"] == {"sdk": "test"}
    assert [s["type"] for s in detail["trace_steps"]] == ["llm_call", "final"]
    assert detail["tokens"] == 30
    assert detail["cost"] == pytest.approx(0.00033)


def test_ingest_batches_accumulate_and_finish():
    key = _mint()
    first = {"trace": {"id": "tr_batch0000001", "name": "batched run"},
             "steps": [{"idx": 1, "type": "thinking", "name": "start"}]}
    client.post("/api/ingest", json=first, headers=_auth(key))

    second = {"trace": {"id": "tr_batch0000001", "name": "batched run",
                        "status": "completed", "ended": 1234.5},
              "steps": [{"idx": 2, "type": "final", "name": "done"}]}
    client.post("/api/ingest", json=second, headers=_auth(key))

    detail = client.get("/api/traces/tr_batch0000001").json()
    assert detail["status"] == "completed"
    assert [s["idx"] for s in detail["trace_steps"]] == [1, 2]


def test_ingest_assigns_idx_when_missing():
    key = _mint()
    payload = {"trace": {"id": "tr_noidx0000001", "name": "no idx"},
               "steps": [{"type": "thinking", "name": "a"}, {"type": "final", "name": "b"}]}
    client.post("/api/ingest", json=payload, headers=_auth(key))
    detail = client.get("/api/traces/tr_noidx0000001").json()
    assert [s["idx"] for s in detail["trace_steps"]] == [1, 2]


def test_late_running_batch_does_not_regress_terminal_status():
    # the SDK's initial async "running" registration can land after finish()
    key = _mint()
    done = {"trace": {"id": "tr_race00000001", "name": "racy run",
                      "status": "completed", "ended": 99.9}, "steps": []}
    client.post("/api/ingest", json=done, headers=_auth(key))

    late = {"trace": {"id": "tr_race00000001", "name": "racy run", "status": "running"},
            "steps": []}
    client.post("/api/ingest", json=late, headers=_auth(key))

    detail = client.get("/api/traces/tr_race00000001").json()
    assert detail["status"] == "completed"
    assert detail["ended"] == 99.9


def test_ingest_rejects_unknown_step_type():
    key = _mint()
    payload = {"trace": {"id": "tr_bad000000001", "name": "bad"},
               "steps": [{"type": "teleport", "name": "nope"}]}
    assert client.post("/api/ingest", json=payload, headers=_auth(key)).status_code == 422
