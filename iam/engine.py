"""Policy engine: deny-by-default RBAC + ABAC for documents, employee records and aggregates.

The engine is the only component allowed to issue decryption grants. It never sees plaintext:
it decides from identity attributes (from the login token) and the plaintext access labels kept
beside each encrypted item.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from security.crypto import Grant, issue_grant

ROOT = Path(__file__).resolve().parents[1]
FIELD_GROUP_SCOPE = lambda g: f"rec:{g}"  # noqa: E731


@dataclass(frozen=True)
class User:
    """Identity attributes. In production these come from verified Cognito JWT claims, never from chat text."""
    user_id: str
    role: str
    level: int
    department: str
    team: str
    manager_id: str = ""
    name: str = ""
    title: str = ""

    @staticmethod
    def from_dict(d: dict) -> "User":
        return User(d.get("user_id") or d["employee_id"], d["role"], int(d["level"]), d["department"], d["team"],
                    d.get("manager_id", "") or "", d.get("name", ""), d.get("title", ""))


@dataclass(frozen=True)
class Decision:
    allow: bool
    target: str
    reason: str
    rule: str = ""


@dataclass
class GrantBundle:
    grant: Grant
    decisions: list[Decision] = field(default_factory=list)

    @property
    def denied(self) -> list[Decision]:
        return [d for d in self.decisions if not d.allow]


def _match(attrs: User, cond: dict) -> bool:
    """All conditions in `cond` must hold. Unknown keys deny (fail closed)."""
    for k, v in cond.items():
        if k == "all_staff":
            ok = bool(v)
        elif k == "department":
            ok = attrs.department == v
        elif k == "team":
            ok = attrs.team == v
        elif k == "level_min":
            ok = attrs.level >= int(v)
        elif k == "roles":
            ok = attrs.role in v
        elif k == "role":
            ok = attrs.role == v
        elif k == "users":
            ok = attrs.user_id in v
        else:
            return False
        if not ok:
            return False
    return True


class PolicyEngine:
    def __init__(self, policy_path: Path | None = None, secure_dir: Path | None = None, signing_key: bytes = b"",
                 audit_path: Path | None = None):
        self.policy = yaml.safe_load((policy_path or ROOT / "iam" / "access_policy.yaml").read_text(encoding="utf-8"))
        secure_dir = secure_dir or ROOT / "data" / "secure"
        # Only plaintext routing attributes are read here: never ciphertext, never content.
        self.docs = {}
        for line in (secure_dir / "documents.jsonl").read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            self.docs[d["doc_id"]] = {"access": d["access"], "classification": d["classification"]}
        self.people: dict[str, User] = {}
        for line in (secure_dir / "employees.jsonl").read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            self.people[d["employee_id"]] = User.from_dict(d)
        self.field_groups = list(self.policy["field_groups"])
        self.signing_key = signing_key
        self.audit_path = audit_path

    # ------------------------------------------------------------------ documents
    def can_read_doc(self, user: User, doc_id: str) -> Decision:
        target = f"doc:{doc_id}"
        doc = self.docs.get(doc_id)
        if doc is None:
            return Decision(False, target, "not_found_or_denied")  # same answer as a denial: no existence leak
        if user.role == "owner" and self.policy["documents"].get("owner_override"):
            return Decision(True, target, "owner_override", "owner")
        for i, clause in enumerate(doc["access"]):
            if _match(user, clause):
                return Decision(True, target, "access_clause", f"{doc_id}.access[{i}]")
        return Decision(False, target, "not_found_or_denied")

    def readable_doc_ids(self, user: User) -> set[str]:
        """Used by retrieval as a pre-filter: search never touches other documents."""
        return {d for d in self.docs if self.can_read_doc(user, d).allow}

    # ------------------------------------------------------------------ employee records
    def _subject_in_scope(self, user: User, subject: User, rule: dict) -> bool:
        scope = rule["subjects"]
        if scope == "self":
            ok = subject.user_id == user.user_id
        elif scope == "direct_reports":
            ok = subject.manager_id == user.user_id
        elif scope == "own_department":
            ok = subject.department == user.department
        elif scope.startswith("levels_below:"):
            ok = subject.level < int(scope.split(":")[1])
        elif scope == "all":
            ok = True
        else:
            return False
        if subject.role in rule.get("exclude_subject_roles", []):
            # a person can always see their own record, handled by the `self` rule
            ok = False
        for ex in rule.get("exclude_subjects", []):
            if _match(subject, ex):
                ok = False
        return ok

    def record_field_groups(self, user: User, subject_id: str) -> dict[str, str]:
        """Return {field_group: rule_name} the user may read about subject_id."""
        subject = self.people.get(subject_id)
        if subject is None:
            return {}
        allowed: dict[str, str] = {}
        for rule in self.policy["record_rules"]:
            if _match(user, rule["who"]) and self._subject_in_scope(user, subject, rule):
                for g in rule["fields"]:
                    allowed.setdefault(g, rule["name"])
        return allowed

    def can_read_record(self, user: User, subject_id: str, group: str) -> Decision:
        target = f"record:{subject_id}#{group}"
        rule = self.record_field_groups(user, subject_id).get(group)
        return Decision(rule is not None, target, "record_rule" if rule else "not_found_or_denied", rule or "")

    # ------------------------------------------------------------------ aggregates
    def can_aggregate(self, user: User, name: str, group_size: int) -> Decision:
        target = f"aggregate:{name}"
        if not any(_match(user, c) for c in self.policy["aggregate_access"]):
            return Decision(False, target, "not_permitted")
        if group_size < self.policy["aggregate_min_group_size"]:
            return Decision(False, target, "group_too_small")  # an average of 2 would reveal individual pay
        return Decision(True, target, "aggregate_access")

    # ------------------------------------------------------------------ grants
    def build_grant(self, user: User, docs: list[str] = (), records: list[tuple[str, str]] = (),
                    chunks: list[tuple[str, str]] = (), cache_entries: list[tuple[str, str, list[str]]] = (),
                    request_id: str | None = None, ttl_seconds: int = 60) -> GrantBundle:
        """Evaluate every requested item; sign a grant covering only the allowed ones.

        chunks: (doc_id, chunk_id) pairs from retrieval; each is re-checked against its document.
        """
        request_id = request_id or uuid.uuid4().hex
        decisions, allowed = [], set()
        for doc_id, chunk_id in chunks:
            d = self.can_read_doc(user, doc_id)
            decisions.append(Decision(d.allow, f"chunk:{chunk_id}", d.reason, d.rule))
            if d.allow and chunk_id.startswith(f"{doc_id}#"):
                allowed.add((f"doc:{self.docs[doc_id]['classification']}", chunk_id))
        for rid, scope, doc_ids in cache_entries:
            # a cached answer is readable only if the user can read EVERY document it was built from
            ok = bool(doc_ids) and all(self.can_read_doc(user, d).allow for d in doc_ids)
            decisions.append(Decision(ok, f"cache:{rid}", "cache_sources" if ok else "not_found_or_denied"))
            if ok:
                allowed.add((scope, rid))
        for doc_id in docs:
            d = self.can_read_doc(user, doc_id)
            decisions.append(d)
            if d.allow:
                scope = f"doc:{self.docs[doc_id]['classification']}"
                allowed |= {(scope, f"{doc_id}#title"), (scope, f"{doc_id}#body")}
        for subject_id, group in records:
            d = self.can_read_record(user, subject_id, group)
            decisions.append(d)
            if d.allow:
                allowed.add((FIELD_GROUP_SCOPE(group), f"{subject_id}#{group}"))
        grant = issue_grant(self.signing_key, user.user_id, request_id, allowed, ttl_seconds)
        self._audit(user, request_id, decisions)
        return GrantBundle(grant, decisions)

    def _audit(self, user: User, request_id: str, decisions: list[Decision]) -> None:
        if not self.audit_path:
            return
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8") as f:
            for d in decisions:
                f.write(json.dumps({"request": request_id, "user": user.user_id, "target": d.target,
                                    "allow": d.allow, "reason": d.reason, "rule": d.rule}) + "\n")
