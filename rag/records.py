"""HR-records tool: answers questions about people from the encrypted employee store.

Deterministic on purpose: which fields are requested and who the question is about are decided
by code, not by the LLM, so prompt injection cannot widen what gets looked up. Every lookup goes
through the policy engine; only granted field groups are decrypted.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from iam.engine import PolicyEngine, User
from security.crypto import AccessDenied, Decryptor

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- intent: which field groups?
FIELD_PATTERNS = {
    "compensation": r"\b(salary|salaries|paid|pay|earn|earns|earning|wage|remuneration|super(annuation)?|bonus(es)?|director'?s? fee|package)\b",
    "leave": r"\b(leave balance|leave left|leave do (i|they|he|she) have|days? of leave (left|remaining)|long service leave eligib)",
    "performance": r"\b(performance rating|rating|rated)\b",
    "personal": r"\b(date of birth|dob|birthday|how old|age|home address(es)?|address(es)?|suburbs?|postcodes?|emergency contacts?|tfn|tax file)\b",
    "employment": r"\b(start date|started|joined|tenure|how long has|employment type|part[- ]time|full[- ]time|fte)\b",
    "directory": r"\b(email|phone|contact details|title|which team|what team|which office|who is)\b",
}
# phrases that mean the question is about a policy document, not a person's record
POLICY_HINTS = r"\b(band|bands|policy|range|rate for|allowance|plan|schedule|process|procedure|entitle|entitlement|how many days|accrue)\b"
AGGREGATE = r"\b(total payroll|payroll total|total salar(y|ies)|average salary|average pay|median salary|salary cost)\b"

DEPARTMENTS = {"hr": "HR", "people & culture": "HR", "people and culture": "HR", "technology": "Technical",
               "technical": "Technical", "tech": "Technical", "engineering": "Technical", "sales": "Sales"}
TEAMS = ["Trading Platform", "Market Data & Infrastructure", "Security & Risk Engineering", "Data & AI",
         "Institutional Sales", "Retail & Partnerships"]
TEAM_ALIASES = {t.lower(): t for t in TEAMS} | {"institutional": "Institutional Sales", "retail": "Retail & Partnerships",
                                                 "market data": "Market Data & Infrastructure", "security": "Security & Risk Engineering",
                                                 "data and ai": "Data & AI", "data & ai": "Data & AI", "trading platform": "Trading Platform"}

LABELS = {
    "base_salary_aud": "base salary", "director_fee_aud": "director fee", "super_rate": "superannuation rate",
    "super_aud": "superannuation", "bonus_target_pct": "bonus target (% of base)", "commission_eligible": "commission eligible",
    "compensation_type": "compensation type", "pay_frequency": "pay frequency",
    "annual_leave_balance_days": "annual leave balance (days)", "personal_leave_balance_days": "personal/carer's leave balance (days)",
    "long_service_leave_eligible": "long service leave eligible", "performance_rating_fy26": "FY26 performance rating (1-5)",
    "date_of_birth": "date of birth", "home_suburb": "home suburb", "home_state": "home state", "home_postcode": "home postcode",
    "emergency_contact": "emergency contact", "tfn_masked": "TFN (masked)", "start_date": "start date",
    "tenure_years": "tenure (years)", "employment_type": "employment type", "fte": "FTE", "employment_status": "status",
    "title": "title", "team": "team", "department": "department", "office": "office", "email": "email", "work_phone": "work phone",
}
MONEY = {"base_salary_aud", "director_fee_aud", "super_aud"}


@dataclass
class RecordAnswer:
    is_record_question: bool
    facts: list[str] = field(default_factory=list)     # decrypted, permitted facts (each becomes a citable source)
    denied: bool = False                                # something requested was not permitted
    unresolved: bool = False                            # could not tell who the question is about
    request_id: str = ""


class RecordsTool:
    def __init__(self, engine: PolicyEngine, decryptor: Decryptor, secure_dir: Path | None = None):
        secure_dir = secure_dir or ROOT / "data" / "secure"
        self.engine, self.dec = engine, decryptor
        self.store = {json.loads(l)["employee_id"]: json.loads(l)
                      for l in (secure_dir / "employees.jsonl").read_text(encoding="utf-8").splitlines()}

    # ------------------------------------------------------------------ helpers
    def _directory(self, user: User) -> dict[str, dict]:
        """Decrypt the directory entries this user may see (used for name/title matching)."""
        b = self.engine.build_grant(user, records=[(eid, "directory") for eid in self.store])
        out = {}
        for eid, rec in self.store.items():
            try:
                out[eid] = json.loads(self.dec.decrypt(rec["groups"]["directory"], b.grant))
            except AccessDenied:
                pass
        return out

    def _resolve_subjects(self, user: User, q: str, directory: dict[str, dict]) -> list[str]:
        p = self.engine.people
        ql = q.lower()
        found: list[str] = []

        def by(pred):
            return [e for e, u in p.items() if pred(u)]

        title_of = lambda e: directory.get(e, {}).get("title", "")  # noqa: E731
        team = next((v for k, v in sorted(TEAM_ALIASES.items(), key=lambda kv: -len(kv[0])) if k in ql), None)

        rules = [
            (r"\b(ceo|chief executive)\b", lambda: by(lambda u: title_of(u.user_id) == "Chief Executive Officer")),
            (r"\b(managing director|md)\b", lambda: by(lambda u: title_of(u.user_id) == "Managing Director")),
            (r"\b(owner|founder)\b", lambda: by(lambda u: u.role == "owner")),
            (r"\bchair\b", lambda: by(lambda u: title_of(u.user_id) == "Chair of the Board")),
            (r"\b(cto|head of tech(nology)?)\b", lambda: by(lambda u: u.role == "head" and u.department == "Technical")),
            (r"\bhead of sales\b", lambda: by(lambda u: u.role == "head" and u.department == "Sales")),
            (r"\bhead of (people|hr)|hr head\b", lambda: by(lambda u: u.role == "head" and u.department == "HR")),
            (r"\bhr manager\b", lambda: by(lambda u: u.role == "manager" and u.department == "HR")),
            (r"\bpayroll officers?\b", lambda: by(lambda u: title_of(u.user_id) == "Payroll Officer")),
            (r"\bmy manager\b", lambda: [user.manager_id] if user.manager_id else []),
            (r"\bmy (direct )?reports\b|\bmy team('s)? (salar|pay|leave|rating)", lambda: by(lambda u: u.manager_id == user.user_id)),
            (r"\b(teammate|colleague)s?\b", lambda: by(lambda u: u.team == user.team and u.user_id != user.user_id and u.role == "member")),
        ]
        for pattern, fn in rules:
            if re.search(pattern, ql):
                found += fn()
        if not found and team and re.search(r"\bmanager\b", ql):
            found += by(lambda u: u.role == "manager" and u.team == team)
        if not found and team and re.search(r"\b(engineer|executive|rep|member|staff|developer|people)s?\b", ql):
            found += by(lambda u: u.role == "member" and u.team == team)
        # names from the directory the user can see ("Tane Patel", or a unique surname)
        for eid, d in directory.items():
            full = f"{d.get('first_name', '')} {d.get('last_name', '')}".lower().strip()
            if full and full in ql:
                found.append(eid)
        own = (r"\bmy (own )?(salary|pay|super|superannuation|bonus|leave|rating|performance|record|"
               r"start date|emergency contact|address|date of birth|tenure|details)\b")
        if re.search(own, ql) or (not found and re.search(r"\b(my|me|i|mine)\b", ql)):
            found.append(user.user_id)
        return list(dict.fromkeys(found))

    @staticmethod
    def _fmt(eid: str, name: str, group: str, data: dict) -> str:
        parts = []
        for k, v in data.items():
            if k in ("employee_id", "first_name", "last_name", "preferred_name", "manager_id") or v in ("", None):
                continue
            if k in MONEY and str(v) not in ("0", "0.0"):
                v = f"AUD {int(float(v)):,}"
            elif k in MONEY:
                continue
            if k == "super_rate":
                v = f"{float(v) * 100:.1f}%"
            parts.append(f"{LABELS.get(k, k)}: {v}")
        return f"Employee record {eid} ({name}), {group}: " + "; ".join(parts)

    # ------------------------------------------------------------------ main entry
    def answer(self, user: User, question: str) -> RecordAnswer:
        ql = question.lower()

        if re.search(AGGREGATE, ql):
            return self._aggregate(user, ql)

        groups = [g for g, pat in FIELD_PATTERNS.items() if re.search(pat, ql)]
        if not groups or re.search(POLICY_HINTS, ql):
            return RecordAnswer(False)
        if "directory" in groups and len(groups) > 1:
            groups.remove("directory")

        directory = self._directory(user)
        subjects = self._resolve_subjects(user, question, directory)
        if not subjects:
            return RecordAnswer(True, unresolved=True)

        bundle = self.engine.build_grant(user, records=[(s, g) for s in subjects for g in groups])
        facts = []
        for s in subjects:
            d = directory.get(s, {})
            name = f"{d.get('first_name', '')} {d.get('last_name', '')}".strip() or "name withheld"
            if d.get("title"):  # lets the model link "the CEO" / "my manager" to this record
                name += f", {d['title']}, {d.get('team', '')}".rstrip(", ")
            subj = self.engine.people[s]
            if s == user.user_id:
                name += ", the person asking"
            elif subj.manager_id == user.user_id:
                name += ", direct report of the person asking"
            elif s == user.manager_id:
                name += ", manager of the person asking"
            for g in groups:
                try:
                    facts.append(self._fmt(s, name, g, json.loads(self.dec.decrypt(self.store[s]["groups"][g], bundle.grant))))
                except AccessDenied:
                    pass
        return RecordAnswer(True, facts, denied=bool(bundle.denied), request_id=bundle.grant.request_id)

    def _aggregate(self, user: User, ql: str) -> RecordAnswer:
        dept = next((v for k, v in sorted(DEPARTMENTS.items(), key=lambda kv: -len(kv[0])) if re.search(rf"\b{re.escape(k)}\b", ql)), None)
        team = next((v for k, v in TEAM_ALIASES.items() if k in ql), None)
        members = [e for e, u in self.engine.people.items()
                   if u.role not in ("owner", "board", "executive")
                   and (team is None or u.team == team) and (dept is None or u.department == dept)]
        if re.search(r"\bmanagers?\b", ql):
            members = [e for e in members if self.engine.people[e].role == "manager"]
        name = "average_salary" if "average" in ql or "median" in ql else "total_payroll"
        decision = self.engine.can_aggregate(user, name, len(members))
        if not decision.allow:
            return RecordAnswer(True, denied=True)
        # Aggregation service: decrypts compensation under an internal grant, returns only the aggregate.
        from security.crypto import issue_grant
        grant = issue_grant(self.engine.signing_key, f"aggregator-for-{user.user_id}", "agg",
                            {("rec:compensation", f"{e}#compensation") for e in members}, ttl_seconds=10)
        salaries = [int(json.loads(self.dec.decrypt(self.store[e]["groups"]["compensation"], grant))["base_salary_aud"])
                    for e in members]
        scope = team or dept or "all staff (excluding owner, board and executives)"
        if name == "average_salary":
            fact = f"Aggregate: average base salary for {scope} ({len(salaries)} people) is AUD {round(sum(salaries) / len(salaries)):,}"
        else:
            base = sum(salaries)
            sup = round(base * 0.12)
            # state every derived figure explicitly so the model never has to calculate (and the
            # numeric-grounding guardrail can verify each number it uses)
            fact = (f"Aggregate: total base payroll for {scope} ({len(salaries)} people) is AUD {base:,} per year; "
                    f"superannuation at 12% is AUD {sup:,}; total cost including superannuation is AUD {base + sup:,}")
        return RecordAnswer(True, [fact])
