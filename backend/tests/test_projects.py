import time

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _user(email: str) -> str:
    r = client.post("/api/auth/signup",
                    json={"email": email, "password": "correct-horse-battery"})
    return r.json()["token"]


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _default_project(token: str) -> str:
    return client.get("/api/projects", headers=_bearer(token)).json()[0]["id"]


def _mint(token: str, project_id: str) -> str:
    r = client.post(f"/api/projects/{project_id}/keys", json={"label": "ci"},
                    headers=_bearer(token))
    return r.json()["key"]


def _ingest(key: str, trace_id: str, started: float | None = None) -> object:
    trace = {"id": trace_id, "name": "run", "status": "completed"}
    if started is not None:
        trace["started"] = started
    return client.post("/api/ingest", json={"trace": trace, "steps": []},
                       headers={"Authorization": f"Bearer {key}"})


def test_users_see_only_their_own_projects_and_traces():
    alice, bob = _user("alice@example.com"), _user("bob@example.com")
    ap, bp = _default_project(alice), _default_project(bob)

    assert _ingest(_mint(alice, ap), "tr_alice0000001").status_code == 200
    assert _ingest(_mint(bob, bp), "tr_bob000000001").status_code == 200

    a_projects = client.get("/api/projects", headers=_bearer(alice)).json()
    assert [p["id"] for p in a_projects] == [ap]

    a_traces = client.get(f"/api/traces?project={ap}", headers=_bearer(alice)).json()
    assert [t["id"] for t in a_traces] == ["tr_alice0000001"]

    # Alice cannot list Bob's project or read his trace
    assert client.get(f"/api/traces?project={bp}",
                      headers=_bearer(alice)).status_code == 404
    assert client.get("/api/traces/tr_bob000000001",
                      headers=_bearer(alice)).status_code == 404
    # ...and account traces are not public
    assert client.get("/api/traces/tr_bob000000001").status_code == 401


def test_project_traces_require_login():
    alice = _user("alice@example.com")
    ap = _default_project(alice)
    assert client.get(f"/api/traces?project={ap}").status_code == 401


def test_revoked_key_stops_ingesting():
    alice = _user("alice@example.com")
    ap = _default_project(alice)
    key = _mint(alice, ap)
    assert _ingest(key, "tr_before000001").status_code == 200

    key_id = client.get(f"/api/projects/{ap}/keys", headers=_bearer(alice)).json()[0]["id"]
    r = client.delete(f"/api/projects/{ap}/keys/{key_id}", headers=_bearer(alice))
    assert r.status_code == 200

    assert _ingest(key, "tr_after0000001").status_code == 401


def test_trace_id_cannot_be_hijacked_across_projects():
    alice, bob = _user("alice@example.com"), _user("bob@example.com")
    a_key = _mint(alice, _default_project(alice))
    b_key = _mint(bob, _default_project(bob))

    assert _ingest(a_key, "tr_shared000001").status_code == 200
    assert _ingest(b_key, "tr_shared000001").status_code == 409


def test_retention_prunes_old_traces():
    alice = _user("alice@example.com")
    r = client.post("/api/projects", json={"name": "short-lived", "retention_days": 1},
                    headers=_bearer(alice))
    project_id = r.json()["id"]
    key = _mint(alice, project_id)

    _ingest(key, "tr_ancient00001", started=time.time() - 3 * 86400)
    _ingest(key, "tr_fresh0000001")

    traces = client.get(f"/api/traces?project={project_id}",
                        headers=_bearer(alice)).json()
    assert [t["id"] for t in traces] == ["tr_fresh0000001"]


def test_legacy_demo_flow_untouched_by_accounts():
    alice = _user("alice@example.com")
    key = _mint(alice, _default_project(alice))
    _ingest(key, "tr_account00001")

    # anonymous key minting + ingest still lands in the public legacy list
    legacy_key = client.post("/api/keys").json()["key"]
    _ingest(legacy_key, "tr_legacy000001")
    public = client.get("/api/traces").json()
    assert [t["id"] for t in public] == ["tr_legacy000001"]

    # public reset clears only the demo project
    client.post("/api/reset")
    assert client.get("/api/traces").json() == []
    kept = client.get(f"/api/traces?project={_default_project(alice)}",
                      headers=_bearer(alice)).json()
    assert [t["id"] for t in kept] == ["tr_account00001"]
