"""Security tests for the encryption layer and decryption gate."""
import copy
import json
import re
import time
from pathlib import Path

import pytest

from security.crypto import AccessDenied, Decryptor, LocalKeyProvider, encrypt, issue_grant

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def provider(tmp_path):
    return LocalKeyProvider.create(tmp_path / "keyring.json")


@pytest.fixture()
def dec(provider):
    return Decryptor(provider)


def grant(provider, *pairs, ttl=60, user="BF0050"):
    return issue_grant(provider.grant_signing_key, user, "req-1", set(pairs), ttl_seconds=ttl)


def test_roundtrip_with_matching_grant(provider, dec):
    env = encrypt(provider, '{"base_salary_aud": "162000"}', "rec:compensation", "BF0099#compensation")
    g = grant(provider, ("rec:compensation", "BF0099#compensation"))
    assert dec.decrypt(env, g) == '{"base_salary_aud": "162000"}'
    assert dec._log[-1]["outcome"] == "allow"


def test_ciphertext_contains_no_plaintext(provider):
    env = encrypt(provider, "Harbourline Capital revenue AUD 3,200,000", "doc:confidential", "S-06#body")
    assert "Harbourline" not in json.dumps(env) and "3,200,000" not in json.dumps(env)


def test_each_encryption_uses_a_fresh_key_and_nonce(provider):
    a = encrypt(provider, "same", "doc:internal", "X#body")
    b = encrypt(provider, "same", "doc:internal", "X#body")
    assert a["ct"] != b["ct"] and a["dek"] != b["dek"]


def test_no_grant_is_denied(provider, dec):
    env = encrypt(provider, "secret", "doc:restricted", "E-04#body")
    with pytest.raises(AccessDenied):
        dec.decrypt(env, None)
    assert dec._log[-1]["outcome"] == "deny"


def test_grant_for_other_resource_is_denied(provider, dec):
    env = encrypt(provider, "CEO pay", "rec:compensation", "BF0002#compensation")
    g = grant(provider, ("rec:compensation", "BF0050#compensation"))  # own pay only
    with pytest.raises(AccessDenied, match="not in grant"):
        dec.decrypt(env, g)


def test_grant_for_other_scope_is_denied(provider, dec):
    env = encrypt(provider, "home suburb", "rec:personal", "BF0099#personal")
    g = grant(provider, ("rec:directory", "BF0099#personal"))
    with pytest.raises(AccessDenied):
        dec.decrypt(env, g)


def test_forged_grant_is_denied(provider, dec):
    env = encrypt(provider, "board minutes", "doc:confidential", "E-01#body")
    g = issue_grant(b"attacker-key-000000000000000000", "BF0050", "req-1", {("doc:confidential", "E-01#body")})
    with pytest.raises(AccessDenied, match="signature"):
        dec.decrypt(env, g)


def test_tampered_grant_is_denied(provider, dec):
    env = encrypt(provider, "x", "doc:restricted", "E-04#body")
    g = grant(provider, ("doc:internal", "C-01#body"))
    forged = type(g)(g.user_id, g.request_id, frozenset({("doc:restricted", "E-04#body")}), g.expires_at, g.signature)
    with pytest.raises(AccessDenied, match="signature"):
        dec.decrypt(env, forged)


def test_expired_grant_is_denied(provider, dec):
    env = encrypt(provider, "x", "doc:internal", "C-01#body")
    g = grant(provider, ("doc:internal", "C-01#body"), ttl=-1)
    with pytest.raises(AccessDenied, match="expired"):
        dec.decrypt(env, g)


def test_ciphertext_swapped_onto_other_record_fails(provider, dec):
    ceo = encrypt(provider, "522000", "rec:compensation", "BF0002#compensation")
    swapped = copy.deepcopy(ceo)
    swapped["rid"] = "BF0050#compensation"  # attacker relabels CEO pay as their own
    g = grant(provider, ("rec:compensation", "BF0050#compensation"))
    with pytest.raises(AccessDenied, match="integrity"):
        dec.decrypt(swapped, g)


def test_tampered_ciphertext_fails(provider, dec):
    env = encrypt(provider, "data", "doc:internal", "C-01#body")
    env["ct"] = env["ct"][:-4] + ("AAAA" if not env["ct"].endswith("AAAA") else "BBBB")
    with pytest.raises(AccessDenied, match="integrity"):
        dec.decrypt(env, grant(provider, ("doc:internal", "C-01#body")))


def test_audit_log_written(provider, tmp_path):
    d = Decryptor(provider, audit_path=tmp_path / "audit.jsonl")
    env = encrypt(provider, "x", "doc:internal", "C-01#body")
    d.decrypt(env, grant(provider, ("doc:internal", "C-01#body")))
    with pytest.raises(AccessDenied):
        d.decrypt(env, None)
    lines = [json.loads(l) for l in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [l["outcome"] for l in lines] == ["allow", "deny"]


@pytest.mark.skipif(not (ROOT / "data" / "secure" / "employees.jsonl").exists(), reason="secure store not built")
def test_secure_store_has_no_sensitive_plaintext():
    import csv
    def readable(obj):  # everything except the random ciphertext fields, which match short strings by chance
        if isinstance(obj, dict):
            return " ".join(f"{k} {readable(v)}" for k, v in obj.items() if k not in ("dek", "nonce", "ct"))
        if isinstance(obj, list):
            return " ".join(readable(v) for v in obj)
        return str(obj)

    store = " ".join(readable(json.loads(line)) for f in ("employees.jsonl", "documents.jsonl")
                     for line in (ROOT / "data" / "secure" / f).read_text(encoding="utf-8").splitlines())
    rows = list(csv.DictReader(open(ROOT / "data" / "structured" / "employees.csv", encoding="utf-8")))
    leaks = [r["employee_id"] for r in rows
             if r["base_salary_aud"] not in ("0",) and re.search(rf'\b{r["base_salary_aud"]}\b', store)
             or re.search(rf"\b{r['last_name']}\b", store) or r["date_of_birth"] in store]
    assert not leaks, f"plaintext leaked for {leaks[:5]}"
    for phrase in ("Harbourline", "VULN-118", "dividend", "Performance Improvement Plan"):
        assert phrase not in store
