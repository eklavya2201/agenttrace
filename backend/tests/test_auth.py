from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

CREDS = {"email": "ada@example.com", "password": "hunter2hunter2"}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_signup_returns_working_token_and_default_project():
    r = client.post("/api/auth/signup", json=CREDS)
    assert r.status_code == 200
    token = r.json()["token"]

    me = client.get("/api/auth/me", headers=_bearer(token))
    assert me.json()["email"] == "ada@example.com"

    projects = client.get("/api/projects", headers=_bearer(token)).json()
    assert [p["name"] for p in projects] == ["Default"]


def test_duplicate_email_rejected():
    client.post("/api/auth/signup", json=CREDS)
    assert client.post("/api/auth/signup", json=CREDS).status_code == 409


def test_login_checks_password():
    client.post("/api/auth/signup", json=CREDS)
    ok = client.post("/api/auth/login", json=CREDS)
    assert ok.status_code == 200
    bad = client.post("/api/auth/login",
                      json={**CREDS, "password": "wrong-password"})
    assert bad.status_code == 401


def test_short_password_rejected():
    r = client.post("/api/auth/signup",
                    json={"email": "b@example.com", "password": "short"})
    assert r.status_code == 422


def test_protected_routes_reject_bad_tokens():
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/projects",
                      headers=_bearer("not-a-jwt")).status_code == 401
