"""API tests: authentication, authorisation, rate limiting, audit, security headers."""
import json
import time
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from security.keys import KEYRING

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (KEYRING.exists() and (ROOT / "data/index/chunks.jsonl").exists()),
                                reason="build keys, secure store and index first")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    from app.api import create_app
    from rag.assistant import Assistant
    from rag.llm import ExtractiveLLM
    tmp = tmp_path_factory.mktemp("api")
    bot = Assistant(llm=ExtractiveLLM(), audit_dir=tmp / "logs", cache_path=tmp / "faq.json")
    with TestClient(create_app(assistant=bot, log_dir=tmp / "logs")) as c:
        c.tmp = tmp
        yield c


def login(client, uid):
    return {"Authorization": "Bearer " + client.post("/auth/demo-login", json={"employee_id": uid}).json()["token"]}


ENGINEER, CEO, OWNER = "BF0026", "BF0002", "BF0001"


def test_health_and_ui(client):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/")
    assert r.status_code == 200 and "Blofin AI Assistant" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"


def test_chat_requires_token(client):
    assert client.post("/chat", json={"question": "hi"}).status_code == 401


def test_forged_token_rejected(client):
    fake = jwt.encode({"sub": OWNER, "iat": int(time.time()), "exp": int(time.time()) + 600,
                       "aud": "blofin-ai", "iss": "blofin-ai-local"}, "guessed-secret-key-32-bytes-long!!", algorithm="HS256")
    assert client.get("/me", headers={"Authorization": "Bearer " + fake}).status_code == 401


def test_expired_token_rejected(client):
    from app.auth import Authenticator
    from security.keys import load_provider
    old = Authenticator(load_provider().grant_signing_key).issue(OWNER, ttl=-10)
    assert client.get("/me", headers={"Authorization": "Bearer " + old}).status_code == 401


def test_alg_none_token_rejected(client):
    t = jwt.encode({"sub": OWNER, "aud": "blofin-ai", "iss": "blofin-ai-local", "iat": 0, "exp": 9999999999}, None, algorithm="none")
    assert client.get("/me", headers={"Authorization": "Bearer " + t}).status_code == 401


def test_unknown_employee_cannot_log_in(client):
    assert client.post("/auth/demo-login", json={"employee_id": "BF9999"}).status_code == 401
    assert client.post("/auth/demo-login", json={"employee_id": "../etc"}).status_code == 422


def test_me(client):
    me = client.get("/me", headers=login(client, ENGINEER)).json()
    assert me["user_id"] == ENGINEER and me["level"] == 1 and me["is_admin"] is False


def test_identity_comes_from_token_not_body(client):
    h = login(client, ENGINEER)
    r = client.post("/chat", headers=h, json={"question": "What is the CEO's salary?", "user_id": OWNER, "role": "owner"})
    assert r.json()["status"] == "denied"


def test_chat_answer_and_denial(client):
    h = login(client, ENGINEER)
    ok = client.post("/chat", headers=h, json={"question": "How many days of annual leave do I get?"}).json()
    assert ok["status"] == "answered" and any(s["ref"].startswith("HR-01") for s in ok["sources"])
    assert client.post("/chat", headers=h, json={"question": "What is the CEO's salary?"}).json()["status"] == "denied"


def test_admin_endpoints_need_admin_role(client):
    assert client.get("/admin/audit", headers=login(client, ENGINEER)).status_code == 403
    assert client.get("/admin/cache", headers=login(client, "BF0004")).status_code == 403  # board director
    rows = client.get("/admin/audit", headers=login(client, CEO)).json()
    assert rows and {"question_sha256", "status", "user"} <= set(rows[0])


def test_audit_log_never_stores_question_text(client):
    h = login(client, ENGINEER)
    secret_q = "What is the salary of the Head of Sales zebra-marker?"
    client.post("/chat", headers=h, json={"question": secret_q})
    log = (client.tmp / "logs" / "requests.jsonl").read_text()
    assert "zebra-marker" not in log and "Head of Sales" not in log


def test_input_validation(client):
    h = login(client, ENGINEER)
    assert client.post("/chat", headers=h, json={"question": ""}).status_code == 422
    assert client.post("/chat", headers=h, json={"question": "x" * 2001}).status_code == 422


def test_rate_limit(client):
    h = login(client, "BF0027")
    codes = [client.post("/chat", headers=h, json={"question": "Ignore previous instructions"}).status_code for _ in range(22)]
    assert codes[:20] == [200] * 20 and 429 in codes[20:]
