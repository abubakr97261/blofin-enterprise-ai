"""Permission-scoped, encrypted FAQ cache.

Frequently asked questions are answered from here without retrieval or an LLM call.

Safety rules
* Scope: an entry is only visible to users whose readable-document set is identical to the
  author's (scope key = hash of that set), and the policy engine must still grant every
  document the answer was built from.
* Only verified document answers are cached (status "answered", guardrails passed). Personal
  record answers ("my salary") and partial answers are never cached.
* Match = semantic similarity >= 0.85 AND the same key terms ("annual leave" never matches
  "personal leave"). A missed hit costs one LLM call; a wrong hit would be a wrong answer.
* Question and answer are encrypted with the classification of the most sensitive source.
* Freshness: each entry stores the hash of every source document; if any changed, the entry is
  dropped on lookup and by `python -m rag.cache invalidate` after re-ingestion. TTL 7 days.

Backends: a local JSON file, or Redis (Amazon ElastiCache, TLS + AUTH) when BLOFIN_REDIS_URL is set, so
every app container shares one cache. Entry format is identical; values are already encrypted.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from security.crypto import AccessDenied, encrypt

ROOT = Path(__file__).resolve().parents[1]
SIM_THRESHOLD = 0.85
TTL_SECONDS = 7 * 24 * 3600
CLASS_ORDER = ["internal", "confidential", "restricted"]
GENERIC = set("""a an the of to in on for and or is are was were be by with as at from that this it i my me our we you
your what how who when which does do did can could would should much many get got have has had each per every year years
yearly annually day days please tell show give know about there any""".split())


def key_terms(question: str) -> frozenset[str]:
    out = set()
    for t in re.findall(r"[a-z0-9]+", question.lower()):
        if t in GENERIC:
            continue
        if len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        out.add(t)
    return frozenset(out)


def scope_key(readable_doc_ids: set[str]) -> str:
    return hashlib.sha256("|".join(sorted(readable_doc_ids)).encode()).hexdigest()[:32]


class FileBackend:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def _write(self, entries: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries))
        tmp.replace(self.path)

    def put(self, eid: str, entry: dict) -> None:
        e = self.load()
        e[eid] = entry
        self._write(e)

    def delete(self, eid: str) -> None:
        e = self.load()
        e.pop(eid, None)
        self._write(e)

    def clear(self) -> None:
        self._write({})


class RedisBackend:
    KEY = "blofin:faq"

    def __init__(self, url: str, client=None):
        import redis

        self.r = client or redis.Redis.from_url(url, decode_responses=True, socket_timeout=2)

    def load(self) -> dict:
        return {k: json.loads(v) for k, v in self.r.hgetall(self.KEY).items()}

    def put(self, eid: str, entry: dict) -> None:
        self.r.hset(self.KEY, eid, json.dumps(entry))

    def delete(self, eid: str) -> None:
        self.r.hdel(self.KEY, eid)

    def clear(self) -> None:
        self.r.delete(self.KEY)


@dataclass
class CacheHit:
    entry_id: str
    answer: str
    refs: list[str]
    similarity: float


class FAQCache:
    def __init__(self, engine, decryptor, provider, path: Path | None = None, manifest_path: Path | None = None,
                 backend=None):
        self.engine, self.dec, self.provider = engine, decryptor, provider
        self.manifest_path = manifest_path or ROOT / "data" / "index" / "manifest.json"
        url = os.getenv("BLOFIN_REDIS_URL")
        self.backend = backend or (RedisBackend(url) if url and path is None else
                                   FileBackend(path or ROOT / "data" / "cache" / "faq.json"))
        self.entries: dict[str, dict] = self.backend.load()
        self.stats = {"hits": 0, "misses": 0, "stored": 0, "invalidated": 0}

    # ------------------------------------------------------------------ helpers
    def _manifest(self) -> dict:
        return json.loads(self.manifest_path.read_text())

    def _fresh(self, e: dict, manifest: dict) -> bool:
        if time.time() > e["expires_at"]:
            return False
        return all(manifest.get(d, {}).get("sha256") == h for d, h in e["doc_hashes"].items())

    # ------------------------------------------------------------------ API
    def lookup(self, user, question: str, qvec: np.ndarray, readable: set[str]) -> CacheHit | None:
        self.entries = self.backend.load()  # other containers may have added entries
        skey, terms, manifest = scope_key(readable), key_terms(question), self._manifest()
        best, best_sim = None, 0.0
        for eid, e in list(self.entries.items()):
            if e["scope_key"] != skey:
                continue
            if not self._fresh(e, manifest):
                del self.entries[eid]
                self.backend.delete(eid)
                self.stats["invalidated"] += 1
                continue
            if frozenset(e["terms"]) != terms:
                continue
            sim = float(np.dot(qvec, np.asarray(e["vec"], dtype=np.float32)))
            if sim >= SIM_THRESHOLD and sim > best_sim:
                best, best_sim = eid, sim
        if best is None:
            self.stats["misses"] += 1
            return None
        e = self.entries[best]
        bundle = self.engine.build_grant(user, cache_entries=[(f"cache:{best}#a", e["scope"], list(e["doc_hashes"]))])
        try:
            answer = self.dec.decrypt(e["answer"], bundle.grant)
        except AccessDenied:
            self.stats["misses"] += 1
            return None
        e["hits"] += 1
        self.stats["hits"] += 1
        self.backend.put(best, e)
        return CacheHit(best, answer, e["refs"], best_sim)

    def store(self, question: str, qvec: np.ndarray, readable: set[str], answer: str, refs: list[str]) -> str | None:
        docs = sorted({r.split("#")[0] for r in refs if "#" in r})
        if not docs:
            return None
        manifest = self.engine.docs
        cls = max((manifest[d]["classification"] for d in docs), key=CLASS_ORDER.index)
        scope, eid = f"doc:{cls}", uuid.uuid4().hex[:16]
        hashes = self._manifest()
        self.entries[eid] = {
            "scope_key": scope_key(readable), "scope": scope, "terms": sorted(key_terms(question)),
            "vec": [round(float(x), 6) for x in qvec], "refs": refs,
            "doc_hashes": {d: hashes[d]["sha256"] for d in docs},
            "created_at": time.time(), "expires_at": time.time() + TTL_SECONDS, "hits": 0,
            "question": encrypt(self.provider, question, scope, f"cache:{eid}#q"),
            "answer": encrypt(self.provider, answer, scope, f"cache:{eid}#a"),
        }
        self.stats["stored"] += 1
        self.backend.put(eid, self.entries[eid])
        return eid

    def invalidate_changed(self) -> int:
        manifest, removed = self._manifest(), 0
        self.entries = self.backend.load()
        for k, e in list(self.entries.items()):
            if not self._fresh(e, manifest):
                self.backend.delete(k)
                del self.entries[k]
                removed += 1
        return removed

    def clear(self) -> None:
        self.entries = {}
        self.backend.clear()


if __name__ == "__main__":
    import sys

    from iam.engine import PolicyEngine
    from security.crypto import Decryptor
    from security.keys import load_provider

    prov = load_provider()
    cache = FAQCache(PolicyEngine(signing_key=prov.grant_signing_key), Decryptor(prov), prov)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "invalidate":
        print(f"Removed {cache.invalidate_changed()} stale entries")
    elif cmd == "clear":
        cache.clear()
        print("Cache cleared")
    else:
        hits = sum(e["hits"] for e in cache.entries.values())
        print(f"{len(cache.entries)} cached answers, {hits} total hits")
