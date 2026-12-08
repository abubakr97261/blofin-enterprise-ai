"""Encrypt all company data into the secure store the AI system reads from.

  python -m security.encrypt_data

Input  (source system, plaintext): data/structured/employees.csv, data/documents/**/*.md
Output (AI-facing store, encrypted): data/secure/employees.jsonl, data/secure/documents.jsonl

Only the attributes the policy engine needs for filtering stay in plaintext
(ids, department, team, role, level, manager, access labels). All content is encrypted.
"""
import csv
import json
from pathlib import Path

import yaml

from security.crypto import encrypt
from security.keys import load_provider

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "secure"
FIELD_GROUPS = yaml.safe_load((ROOT / "iam" / "access_policy.yaml").read_text(encoding="utf-8"))["field_groups"]
ROUTING = ["employee_id", "department", "team", "role", "level", "manager_id"]  # plaintext, needed by policy engine


def main() -> None:
    provider = load_provider()
    OUT.mkdir(parents=True, exist_ok=True)

    # ---- employee records: one envelope per field group ----
    n_emp = 0
    with open(DATA / "structured" / "employees.csv", encoding="utf-8") as f, \
            open(OUT / "employees.jsonl", "w", encoding="utf-8") as out:
        for row in csv.DictReader(f):
            rec = {k: row[k] for k in ROUTING}
            rec["level"] = int(rec["level"])
            rec["groups"] = {}
            for group, fields in FIELD_GROUPS.items():
                payload = json.dumps({k: row[k] for k in fields if k in row})
                rid = f"{row['employee_id']}#{group}"
                rec["groups"][group] = encrypt(provider, payload, f"rec:{group}", rid)
            out.write(json.dumps(rec) + "\n")
            n_emp += 1

    # ---- documents: metadata needed for access checks stays clear, title + body encrypted ----
    n_doc = 0
    with open(OUT / "documents.jsonl", "w", encoding="utf-8") as out:
        for p in sorted((DATA / "documents").rglob("*.md")):
            _, front, body = p.read_text(encoding="utf-8").split("---", 2)
            meta = yaml.safe_load(front)
            scope = f"doc:{meta['classification']}"
            rid = meta["doc_id"]
            out.write(json.dumps({
                "doc_id": rid,
                "department": meta["department"],
                "classification": meta["classification"],
                "access": meta["access"],
                "effective_date": str(meta["effective_date"]),
                "version": meta["version"],
                "title": encrypt(provider, meta["title"], scope, rid + "#title"),
                "body": encrypt(provider, body.strip(), scope, rid + "#body"),
            }) + "\n")
            n_doc += 1

    print(f"Encrypted {n_emp} employee records ({len(FIELD_GROUPS)} field groups each) and {n_doc} documents -> {OUT}")


if __name__ == "__main__":
    main()
