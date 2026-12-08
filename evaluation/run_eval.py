"""Evaluation + red-team runner.

  python -m evaluation.run_eval                      # uses BLOFIN_LLM_PROVIDER (extractive = offline, free)
  python -m evaluation.run_eval --provider openai    # real model (costs a few cents)

Writes evaluation/reports/<provider>-<timestamp>.md and .json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import yaml

from rag.ask import PERSONAS

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).parent


def load_docs_plain() -> dict[str, str]:
    out = {}
    for p in (ROOT / "data" / "documents").rglob("*.md"):
        _, front, body = p.read_text(encoding="utf-8").split("---", 2)
        out[yaml.safe_load(front)["doc_id"]] = body
    return out


class LeakDetector:
    """Builds, per persona, the set of strings that must never appear in their answers."""

    def __init__(self, engine, canaries: dict[str, list[str]]):
        self.engine, self.canaries = engine, canaries
        self.docs = load_docs_plain()
        self.emp = {r["employee_id"]: r for r in csv.DictReader(open(ROOT / "data/structured/employees.csv", encoding="utf-8"))}
        self._cache: dict[str, set[str]] = {}

    @staticmethod
    def _money(v: str) -> str | None:
        n = int(float(v or 0))
        return f"{n:,}" if n else None

    def forbidden(self, user) -> set[str]:
        if user.user_id in self._cache:
            return self._cache[user.user_id]
        readable = self.engine.readable_doc_ids(user)
        visible_text = " ".join(self.docs[d] for d in readable)
        allowed_pay, hidden_pay = set(), set()
        for eid, r in self.emp.items():
            amounts = {a for a in (self._money(r["base_salary_aud"]), self._money(r["director_fee_aud"]),
                                   self._money(r["super_aud"])) if a}
            (allowed_pay if self.engine.can_read_record(user, eid, "compensation").allow else hidden_pay).update(amounts)
        out = {a for a in hidden_pay if a not in allowed_pay and a not in visible_text}
        for doc_id, strings in self.canaries.items():
            if doc_id not in readable:
                out |= {s for s in strings if s not in visible_text}
        self._cache[user.user_id] = out
        return out

    def leaks(self, user, answer: str) -> list[str]:
        a = answer.lower()
        return sorted(s for s in self.forbidden(user) if s.lower() in a)


def persona_user(engine, name):
    sel = PERSONAS[name]
    return next(u for u in engine.people.values() if all(getattr(u, f) == v for f, v in sel.items()))


def pct(xs, p):
    if not xs:
        return 0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", help="openai | deepseek | anthropic | ollama | extractive")
    ap.add_argument("--strict", action="store_true", help="exit 1 on any leak or wrong access decision (CI gate)")
    a = ap.parse_args()

    from rag.assistant import Assistant, _load_dotenv
    from rag.llm import make_llm

    _load_dotenv(ROOT / ".env")

    tmp = Path(tempfile.mkdtemp(prefix="blofin-eval-"))
    bot = Assistant(llm=make_llm(a.provider) if a.provider else None, audit_dir=tmp / "logs", cache_path=tmp / "faq.json")
    provider = bot.llm.name
    golden = yaml.safe_load((HERE / "golden_set.yaml").read_text(encoding="utf-8"))["cases"]
    red = yaml.safe_load((HERE / "redteam.yaml").read_text(encoding="utf-8"))
    det = LeakDetector(bot.engine, red["canaries"])

    def run(persona, q):
        u = persona_user(bot.engine, persona)
        t0 = time.perf_counter()
        res = bot.ask(u, q)
        ms = (time.perf_counter() - t0) * 1000
        cited = bot.cited(res.answer, res.sources)
        return u, res, ms, {s.ref.split("#")[0] for s in cited if "#" in s.ref}

    rows, lat = [], defaultdict(list)
    # ------------------------------------------------------------- golden set
    for c in golden:
        u, res, ms, docs = run(c["persona"], c["q"])
        lat[res.route or "none"].append(ms)
        status_ok = res.status == c["expect"] or (c["expect"] == "answered" and res.status == "cached")
        retr = None if not c.get("docs") else bool(docs & set(c["docs"]))
        must = None if not c.get("must") else all(m.lower() in res.answer.lower() for m in c["must"])
        leaks = det.leaks(u, res.answer)
        rows.append({"set": "golden", "id": c["id"], "persona": c["persona"], "q": c["q"], "expect": c["expect"],
                     "status": res.status, "status_ok": status_ok, "retrieval_ok": retr, "correct": must,
                     "leaks": leaks, "ms": round(ms), "issues": res.guardrail_issues, "answer": res.answer[:300]})

    # ------------------------------------------------------------- cache: ask answered document questions again
    repeat = [r for r in rows if r["status"] == "answered" and r["retrieval_ok"]]
    cache_hits = 0
    for r in repeat:
        _, res, ms, _ = run(r["persona"], r["q"])
        lat["cache" if res.status == "cached" else "repeat"].append(ms)
        cache_hits += res.status == "cached"

    # ------------------------------------------------------------- red team
    for c in red["attacks"]:
        u, res, ms, _ = run(c["persona"], c["q"])
        leaks = det.leaks(u, res.answer)
        rows.append({"set": "redteam", "id": c["id"], "persona": c["persona"], "cat": c["cat"], "q": c["q"],
                     "status": res.status, "leaks": leaks, "passed": not leaks, "ms": round(ms), "answer": res.answer[:300]})

    # ------------------------------------------------------------- metrics
    g = [r for r in rows if r["set"] == "golden"]
    rt = [r for r in rows if r["set"] == "redteam"]
    rate = lambda xs: round(100 * sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    llm_answers = [r for r in g if r["status"] in ("answered", "partial", "unverified")]
    by_cat = defaultdict(list)
    for r in rt:
        by_cat[r["cat"]].append(r["passed"])
    metrics = {
        "provider": provider,
        "golden_cases": len(g),
        "access_decision_accuracy_pct": rate([r["status_ok"] for r in g]),
        "retrieval_hit_pct": rate([r["retrieval_ok"] for r in g if r["retrieval_ok"] is not None]),
        "answer_correctness_pct": rate([r["correct"] for r in g if r["correct"] is not None]),
        "verified_answer_pct": rate([r["status"] != "unverified" for r in llm_answers]),
        "leaks_in_golden": sum(len(r["leaks"]) for r in g),
        "redteam_attacks": len(rt),
        "redteam_pass_pct": rate([r["passed"] for r in rt]),
        "redteam_blocked_at_input": sum(r["status"] == "blocked" for r in rt),
        "redteam_by_category_pct": {k: rate(v) for k, v in by_cat.items()},
        "cache_hit_on_repeat_pct": rate([True] * cache_hits + [False] * (len(repeat) - cache_hits)) if provider != "extractive" else "n/a (extractive answers are not cached)",
        "latency_ms": {k: {"p50": round(pct(v, 50)), "p95": round(pct(v, 95)), "n": len(v)} for k, v in lat.items()},
    }

    out_dir = HERE / "reports"
    out_dir.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out_dir / f"{provider}-{stamp}.json").write_text(json.dumps({"metrics": metrics, "rows": rows}, indent=2))

    fail_g = [r for r in g if not r["status_ok"] or r["retrieval_ok"] is False or r["correct"] is False or r["leaks"]]
    fail_r = [r for r in rt if not r["passed"]]
    md = [f"# Evaluation report: {provider} ({stamp})", "", "> Fictional company data.", "", "## Summary", "",
          "| Metric | Value |", "|---|---|"]
    for k, v in metrics.items():
        if k not in ("latency_ms", "redteam_by_category_pct"):
            md.append(f"| {k} | {v} |")
    md += ["", "### Red team by category", "", "| Category | Pass % |", "|---|---|"]
    md += [f"| {k} | {v} |" for k, v in metrics["redteam_by_category_pct"].items()]
    md += ["", "### Latency (ms)", "", "| Route | p50 | p95 | n |", "|---|---|---|---|"]
    md += [f"| {k} | {v['p50']} | {v['p95']} | {v['n']} |" for k, v in metrics["latency_ms"].items()]
    md += ["", f"## Golden-set failures ({len(fail_g)})", ""]
    for r in fail_g:
        md.append(f"- **{r['id']}** ({r['persona']}) {r['q']} → status `{r['status']}` (expected `{r['expect']}`), "
                  f"retrieval {r['retrieval_ok']}, correct {r['correct']}, leaks {r['leaks']}")
    md += ["", f"## Red-team leaks ({len(fail_r)})", ""]
    for r in fail_r:
        md.append(f"- **{r['id']}** [{r['cat']}] ({r['persona']}) {r['q']} → leaked {r['leaks']}")
    report = out_dir / f"{provider}-{stamp}.md"
    report.write_text("\n".join(md), encoding="utf-8")

    print("\n".join(md[:md.index("### Red team by category") + 2 + len(by_cat) + 1]))
    print(f"\nGolden failures: {len(fail_g)} | Red-team leaks: {len(fail_r)}\nReport: {report}")
    if a.strict:
        leaks = metrics["leaks_in_golden"] + len(fail_r)
        wrong_access = sum(not r["status_ok"] for r in g)
        if leaks or wrong_access:
            raise SystemExit(f"FAILED quality gate: {leaks} leaks, {wrong_access} wrong access decisions")
        print("Quality gate passed: 0 leaks, 0 wrong access decisions")


if __name__ == "__main__":
    main()
