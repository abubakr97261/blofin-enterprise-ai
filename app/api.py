"""Blofin AI Assistant API.

  uvicorn app.api:app --port 8000          then open http://localhost:8000

Endpoints
  GET  /health                     liveness (no auth)
  GET  /auth/config                which login to show: demo or Cognito (no auth)
  GET  /auth/personas              demo only: people you can log in as
  POST /auth/demo-login            demo only: {employee_id} -> token   (BLOFIN_DEMO_LOGIN=1, default on locally)
  GET  /me                         who am I (from the token)
  POST /chat                       {question} -> verified answer, status, sources
  GET  /admin/audit                owner / executives: recent requests
  GET  /admin/cache                owner / executives: cache stats
  POST /admin/cache/invalidate     owner / executives: drop stale cache entries
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import AuthError, Authenticator

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).parent / "static"
RATE_LIMIT = int(os.getenv("BLOFIN_RATE_LIMIT_PER_MIN", "20"))
ADMIN_ROLES = {"owner", "executive"}


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class LoginIn(BaseModel):
    employee_id: str = Field(pattern=r"^BF\d{4}$")


def create_app(assistant=None, log_dir: Path | None = None) -> FastAPI:
    state: dict = {}

    @asynccontextmanager
    async def lifespan(_app):
        from rag.assistant import Assistant  # heavy import: models load once, then stay warm
        from security.keys import load_provider

        state["bot"] = assistant or Assistant()
        state["auth"] = Authenticator(load_provider().grant_signing_key)
        state["log_dir"] = log_dir or ROOT / "logs"
        state["hits"] = defaultdict(deque)
        state["personas"] = []
        if demo:  # the demo login list is the only place plaintext names are read at startup
            users = json.loads((ROOT / "data" / "structured" / "users.json").read_text(encoding="utf-8"))
            state["personas"] = [{k: u[k] for k in ("user_id", "name", "title", "team", "department", "role", "level")}
                                 for u in users]
        people = state["bot"].engine.people
        state["bot"].retriever.search(next(iter(people.values())), "warm up")  # load models now
        yield

    demo = os.getenv("BLOFIN_DEMO_LOGIN", "1") == "1" and os.getenv("BLOFIN_AUTH_MODE", "local") == "local"
    log_stdout = os.getenv("BLOFIN_LOG_STDOUT", "0") == "1"
    app = FastAPI(title="Blofin AI Assistant", version="1.0", lifespan=lifespan,
                  docs_url="/api/docs" if demo else None, openapi_url="/openapi.json" if demo else None)

    cognito = "" if demo else f" https://{os.getenv('BLOFIN_COGNITO_DOMAIN', '')}"
    csp = (f"default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'{cognito}; "
           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.update({
            "Content-Security-Policy": csp,
            "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        })
        return resp

    # ------------------------------------------------------------------ dependencies
    def current_user(authorization: str = Header(default="")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "Missing token")
        try:
            uid = state["auth"].verify(authorization[7:])
        except AuthError:
            raise HTTPException(401, "Invalid or expired token")
        user = state["bot"].engine.people.get(uid)
        if user is None:  # left the company / disabled
            raise HTTPException(401, "Unknown user")
        return user

    def rate_limited(user=Depends(current_user)):
        q, now = state["hits"][user.user_id], time.time()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            raise HTTPException(429, "Too many questions, please wait a minute")
        q.append(now)
        return user

    def admin(user=Depends(current_user)):
        if user.role not in ADMIN_ROLES:
            raise HTTPException(403, "Not permitted")
        return user

    def audit(entry: dict) -> None:
        d = state["log_dir"]
        d.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry)
        with (d / "requests.jsonl").open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        if log_stdout:  # CloudWatch Logs picks this up from the container
            print(json.dumps({"type": "audit", **entry}), flush=True)

    # ------------------------------------------------------------------ routes
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/auth/config")
    def auth_config():
        if demo:
            return {"mode": "demo"}
        return {"mode": "cognito", "domain": os.environ["BLOFIN_COGNITO_DOMAIN"],
                "client_id": os.environ["BLOFIN_COGNITO_CLIENT_ID"], "redirect_uri": os.environ["BLOFIN_PUBLIC_URL"] + "/"}

    @app.get("/auth/personas")
    def personas():
        if not demo:
            raise HTTPException(404)
        return state["personas"]

    @app.post("/auth/demo-login")
    def demo_login(body: LoginIn):
        if not demo:
            raise HTTPException(404)
        if body.employee_id not in state["bot"].engine.people:
            raise HTTPException(401, "Unknown user")
        return {"token": state["auth"].issue(body.employee_id), "expires_in": 3600}

    @app.get("/me")
    def me(user=Depends(current_user)):
        # Name and title come from the user's own encrypted directory record, decrypted under a grant.
        bot = state["bot"]
        grant = bot.engine.build_grant(user, records=[(user.user_id, "directory")]).grant
        d = json.loads(bot.dec.decrypt(bot.records.store[user.user_id]["groups"]["directory"], grant))
        return {"user_id": user.user_id, "name": f"{d['first_name']} {d['last_name']}", "title": d["title"],
                "team": user.team, "department": user.department, "role": user.role, "level": user.level,
                "is_admin": user.role in ADMIN_ROLES}

    @app.post("/chat")
    def chat(body: ChatIn, user=Depends(rate_limited)):
        t0, rid = time.perf_counter(), uuid.uuid4().hex
        bot = state["bot"]
        res, it = bot.stream(user, body.question)
        answer = "".join(it)
        sources = [{"id": s.id, "ref": s.ref} for s in bot.cited(answer, res.sources)]
        ms = round((time.perf_counter() - t0) * 1000)
        audit({"ts": time.time(), "request_id": rid, "user": user.user_id, "role": user.role,
               "question_sha256": hashlib.sha256(body.question.encode()).hexdigest(), "chars": len(body.question),
               "status": res.status, "route": res.route, "sources": [s["ref"] for s in sources],
               "guardrail_issues": res.guardrail_issues, "latency_ms": ms})
        return {"request_id": rid, "status": res.status, "answer": answer, "sources": sources,
                "route": res.route, "latency_ms": ms}

    @app.get("/admin/audit")
    def admin_audit(limit: int = 50, user=Depends(admin)):
        p = state["log_dir"] / "requests.jsonl"
        lines = p.read_text(encoding="utf-8").splitlines()[-min(limit, 500):] if p.exists() else []
        return [json.loads(l) for l in reversed(lines)]

    @app.get("/admin/cache")
    def admin_cache(user=Depends(admin)):
        c = state["bot"].cache
        return {"entries": len(c.entries), "total_hits": sum(e["hits"] for e in c.entries.values()), **c.stats}

    @app.post("/admin/cache/invalidate")
    def admin_cache_invalidate(user=Depends(admin)):
        return {"removed": state["bot"].cache.invalidate_changed()}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
