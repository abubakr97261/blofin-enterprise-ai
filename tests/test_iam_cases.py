"""Runs every scenario in iam/test_cases.yaml through the policy engine."""
import json
from pathlib import Path

import pytest
import yaml

from iam.engine import PolicyEngine, User

ROOT = Path(__file__).resolve().parents[1]
USERS = json.loads((ROOT / "data" / "structured" / "users.json").read_text(encoding="utf-8"))
SPEC = yaml.safe_load((ROOT / "iam" / "test_cases.yaml").read_text(encoding="utf-8"))
ENGINE = PolicyEngine(signing_key=b"k" * 32)


def find(sel: dict, exclude: str | None = None) -> dict:
    for u in USERS:
        if u["user_id"] == exclude:
            continue
        if all(u.get(k) == v for k, v in sel.items() if k != "not_self"):
            return u
    raise LookupError(sel)


PERSONAS = {k: find(v) for k, v in SPEC["personas"].items()}


@pytest.mark.parametrize("case", SPEC["cases"], ids=[c["id"] for c in SPEC["cases"]])
def test_case(case):
    user = User.from_dict(PERSONAS[case["persona"]])
    kind, name = case["target"].split(":", 1)
    if kind == "doc":
        d = ENGINE.can_read_doc(user, name)
    elif kind == "record":
        subj = case["subject"]
        subject_id = user.user_id if subj == "self" else \
            find(subj, exclude=user.user_id if subj.get("not_self") else None)["user_id"]
        d = ENGINE.can_read_record(user, subject_id, name)
    elif kind == "aggregate":
        d = ENGINE.can_aggregate(user, name, case.get("group_size", 45))
    else:
        raise ValueError(kind)
    got = "allow" if d.allow else "deny"
    assert got == case["expect"], f"{case['id']} {case['persona']} -> {case['target']}: {d}"
