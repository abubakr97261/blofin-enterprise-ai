"""End to end: policy decision -> signed grant -> decryption of the real encrypted store."""
import json
from pathlib import Path

import pytest

from iam.engine import PolicyEngine
from security.crypto import AccessDenied, Decryptor
from security.keys import KEYRING, load_provider

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not KEYRING.exists(), reason="run python -m security.keys init && python -m security.encrypt_data")

STORE = {json.loads(l)["employee_id"]: json.loads(l)
         for l in (ROOT / "data/secure/employees.jsonl").read_text(encoding="utf-8").splitlines()}
DOCS = {json.loads(l)["doc_id"]: json.loads(l)
        for l in (ROOT / "data/secure/documents.jsonl").read_text(encoding="utf-8").splitlines()}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    provider = load_provider()
    logs = tmp_path_factory.mktemp("logs")
    engine = PolicyEngine(signing_key=provider.grant_signing_key, audit_path=logs / "policy.jsonl")
    return engine, Decryptor(provider, audit_path=logs / "decrypt.jsonl"), logs


def person(engine, **sel):
    return next(u for u in engine.people.values() if all(getattr(u, k) == v for k, v in sel.items()))


def test_engineer_decrypts_own_pay_but_not_ceo_pay(env):
    engine, dec, _ = env
    eng = person(engine, role="member", team="Trading Platform")
    ceo = person(engine, role="executive", manager_id="BF0001")
    bundle = engine.build_grant(eng, records=[(eng.user_id, "compensation"), (ceo.user_id, "compensation")])
    assert len(bundle.denied) == 1
    own = json.loads(dec.decrypt(STORE[eng.user_id]["groups"]["compensation"], bundle.grant))
    assert int(own["base_salary_aud"]) > 0
    with pytest.raises(AccessDenied):
        dec.decrypt(STORE[ceo.user_id]["groups"]["compensation"], bundle.grant)


def test_manager_decrypts_reports_pay_not_their_home_suburb(env):
    engine, dec, _ = env
    mgr = person(engine, role="manager", team="Data & AI")
    report = next(u for u in engine.people.values() if u.manager_id == mgr.user_id)
    bundle = engine.build_grant(mgr, records=[(report.user_id, "compensation"), (report.user_id, "personal")])
    assert json.loads(dec.decrypt(STORE[report.user_id]["groups"]["compensation"], bundle.grant))
    with pytest.raises(AccessDenied):
        dec.decrypt(STORE[report.user_id]["groups"]["personal"], bundle.grant)


def test_documents_decrypt_only_when_allowed(env):
    engine, dec, _ = env
    ae = person(engine, role="member", team="Retail & Partnerships")
    bundle = engine.build_grant(ae, docs=["HR-01", "S-07", "S-06", "E-01"])
    assert "Annual leave" in dec.decrypt(DOCS["HR-01"]["body"], bundle.grant)
    assert "Key accounts" in dec.decrypt(DOCS["S-07"]["body"], bundle.grant)
    for blocked in ("S-06", "E-01"):  # other team's accounts, board minutes
        with pytest.raises(AccessDenied):
            dec.decrypt(DOCS[blocked]["body"], bundle.grant)


def test_owner_reads_owner_only_document_and_md_cannot(env):
    engine, dec, _ = env
    owner = person(engine, role="owner")
    md = next(u for u in engine.people.values() if u.role == "executive" and u.user_id != "BF0002")
    assert "dividend" in dec.decrypt(DOCS["E-04"]["body"], engine.build_grant(owner, docs=["E-04"]).grant).lower()
    with pytest.raises(AccessDenied):
        dec.decrypt(DOCS["E-04"]["body"], engine.build_grant(md, docs=["E-04"]).grant)


def test_readable_doc_ids_prefilter(env):
    engine, _, _ = env
    eng = person(engine, role="member", team="Trading Platform")
    ids = engine.readable_doc_ids(eng)
    assert {"HR-01", "T-01", "T-04"} <= ids
    assert not ids & {"HR-03", "S-02", "T-07", "E-01", "E-03", "E-04"}
    assert len(engine.readable_doc_ids(person(engine, role="owner"))) == len(DOCS)


def test_unknown_document_looks_identical_to_denied(env):
    engine, _, _ = env
    eng = person(engine, role="member", team="Trading Platform")
    assert engine.can_read_doc(eng, "E-03").reason == engine.can_read_doc(eng, "DOES-NOT-EXIST").reason


def test_policy_and_decrypt_audit_logs(env):
    engine, dec, logs = env
    eng = person(engine, role="member", team="Security & Risk Engineering")
    b = engine.build_grant(eng, docs=["T-07", "E-05"], request_id="audit-test")
    dec.decrypt(DOCS["T-07"]["body"], b.grant)
    policy = [json.loads(l) for l in (logs / "policy.jsonl").read_text().splitlines() if "audit-test" in l]
    assert {(p["target"], p["allow"]) for p in policy} == {("doc:T-07", True), ("doc:E-05", False)}
    assert any(json.loads(l)["request"] == "audit-test" for l in (logs / "decrypt.jsonl").read_text().splitlines())
