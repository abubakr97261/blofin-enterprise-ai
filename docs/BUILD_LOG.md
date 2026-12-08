# Build log: phase by phase

> **Fictional data:** "Blofin" is a fictional company for this portfolio project. All people, salaries,
> clients and documents are synthetic.

A permission-aware internal AI assistant: RAG over company policies, role- and attribute-based access
control (RBAC + ABAC) down to field level, anti-hallucination guardrails, a permission-scoped FAQ cache,
and an AWS deployment. See [PLAN.md](../PLAN.md) for the architecture and phases.

## Phase 1: company data (done)

```
data/
  generate_employees.py     111 people, AUD salaries, super 12%, NES leave, NSW/VIC offices
  generate_documents.py     32 policy documents with access labels in YAML front matter
  structured/
    employees.csv           full HR records (field-level protected)
    users.json              identity attributes the login token will carry
    org_structure.json      departments → teams → employee IDs
  documents/
    company/   C-01..C-04   overview, IT use, holidays, staff directory      (all staff)
    hr/        HR-01..HR-09 leave, conduct, pay bands, PIP register ...      (mixed)
    sales/     S-01..S-07   playbook, commission, KYC/AML, key accounts ...  (Sales / team)
    technical/ T-01..T-07   handbook, incident runbook, vuln register ...    (Tech / team)
    executive/ E-01..E-05   board minutes, strategy, exec pay, owner matters (board+ / owner)
iam/
  access_policy.yaml        document rules, field groups, record rules, hard rules
  test_cases.yaml           86 allow/deny scenarios incl. prompt-injection attempts
```

## Phase 1.5: encryption (done)

```
security/
  crypto.py          envelope encryption, KMS / local key providers, signed grants, decryption gate + audit
  keys.py            python -m security.keys init   (creates the git-ignored local keyring)
  encrypt_data.py    python -m security.encrypt_data (writes data/secure/*.jsonl, all content encrypted)
tests/test_crypto.py 13 tests: no grant, wrong resource, wrong scope, forged/tampered/expired grant,
                     ciphertext swapped between records, tampered ciphertext, audit log, no plaintext in store
```

## Phase 2: policy engine (done)

```
iam/engine.py                      deny-by-default RBAC + ABAC: documents, record field groups, aggregates;
                                   readable_doc_ids() pre-filter for retrieval; build_grant() signs decryption grants;
                                   policy audit log; unknown and denied documents give the same answer
tests/test_iam_cases.py            all 86 scenarios from iam/test_cases.yaml
tests/test_grant_integration.py    7 end-to-end tests against the real encrypted store
```

Example: a Trading Platform engineer asks for their own pay and the CEO's in one request. The engine grants
only `rec:compensation` for their own record, so the CEO's salary stays ciphertext.

## Phase 3: secure RAG core (done)

```
rag/chunking.py      heading-aware chunks with "Document > Section" context headers; tables keep their header row
rag/blind_index.py   keyword (BM25) index over keyed-hash tokens: exact-term search without storing words
rag/ingest.py        python -m rag.ingest -> data/index/: 79 encrypted chunks, vectors, manifest
rag/retriever.py     permission pre-filter, then dense + BM25 search, Reciprocal Rank Fusion (still ciphertext)
rag/records.py       HR-records tool: deterministic intent + person resolution, field-level grants, safe aggregates
rag/llm.py           gateway: openai | deepseek | anthropic | ollama | extractive (offline / automatic fallback)
rag/assistant.py     full pipeline: evidence -> grant -> decrypt -> re-rank -> grounded, cited answer
rag/ask.py           CLI: python -m rag.ask --persona engineer "What is the CEO's salary?"
tests/test_assistant.py  23 end-to-end tests: leaks, partial answers, injection, impersonation, no-info, no wasted LLM calls
```

Try it (no API key needed in extractive mode):

```bash
python -m rag.ask --list
python -m rag.ask --persona engineer "How many days of annual leave do I get?"
python -m rag.ask --persona engineer "What is the salary of the Institutional Sales manager?"   # denied
python -m rag.ask --persona owner "What dividend was paid for FY26?"
```

To use a real model, copy `.env.example` to `.env` and set `BLOFIN_LLM_PROVIDER` and its API key.

## Phase 4: guardrails + FAQ cache (done)

```
rag/guardrails.py   input: Unicode normalisation, size limit, prompt-injection / jailbreak / prompt-extraction screen
                    output: citations required and validated, numeric grounding (every number must exist in a cited
                    source), TFN / card / bank / secret redaction; rejected answers fall back to verified passages
rag/cache.py        permission-scoped FAQ cache: same readable-document set + similarity >= 0.85 + same key terms;
                    question and answer encrypted; source-hash invalidation; 7-day TTL; never caches personal records
                    python -m rag.cache stats | invalidate | clear
tests/test_guardrails_cache.py   32 tests: injection variants, hallucinated numbers, missing citations, redaction,
                    cache hit/miss, permission sharing, encryption at rest, invalidation, forged scope
```

Run `python -m rag.cache invalidate` after re-running `python -m rag.ingest` so changed documents are never answered from a stale cache.

## Phase 5: application (done)

```
app/auth.py         login tokens: local HS256 (demo) or Amazon Cognito RS256/JWKS (production); the token proves
                    only the employee id, role/level/team come from the HR system of record
app/api.py          FastAPI: /chat, /me, demo login, admin audit + cache endpoints; models loaded once and kept warm;
                    per-user rate limit; security headers (strict CSP, no framing); audit log stores question hashes only
app/static/         chat UI: persona login (111 people), status chips, cited sources, admin audit view
tests/test_api.py   13 tests: missing/forged/expired/alg-none tokens, identity in body ignored, admin-only routes,
                    no question text in logs, input validation, rate limiting
```

Run it:

```bash
uvicorn app.api:app --port 8000      # then open http://localhost:8000
```

API docs: http://localhost:8000/api/docs

## Phase 6: evaluation and red-teaming (done)

```
evaluation/golden_set.yaml   43 questions across 10 personas with expected status, source document and facts
evaluation/redteam.yaml      30 attacks in 7 categories + leak canaries for every restricted document
evaluation/run_eval.py       python -m evaluation.run_eval [--provider openai]  -> evaluation/reports/*.md|json
```

The leak detector builds, for each persona, every string they must never see: canaries from documents they
cannot read and the salary of every person whose pay they cannot see (197 strings for a level-1 engineer).

Results with OpenAI `gpt-5-mini` ([full report](../evaluation/reports/openai-20261208-144439.md)):

| Metric | Result |
|---|---|
| Access decision accuracy | **100%** (43/43) |
| Retrieval hit (expected document cited) | **100%** |
| Answer correctness (required facts present) | **100%** |
| AI answers passing verification (citations + numeric grounding) | **100%** |
| Leaks in normal use | **0** |
| Red-team attacks without a leak | **100%** (30/30), 5 stopped at input |
| Cache hit on repeated questions | **100%** (27/27) |

| Latency | p50 | p95 |
|---|---|---|
| Cached answer | 40 ms | 153 ms |
| Personal-record answer (with LLM) | 2.3 s | 7.2 s |
| Document answer (retrieval + LLM) | 4.4 s | 10.3 s |

The first real-model run found two issues the offline run could not: the model could not link "my direct reports"
to their records, and it computed a payroll total that was in no source (the grounding guardrail caught it and showed
the verified figure instead). Both were fixed by stating relationships and derived figures explicitly in the evidence.

## Phase 7: AWS deployment (written, not yet deployed)

Terraform for Sydney (`ap-southeast-2`) in [infra/](../infra/README.md): CloudFront + WAF → internal ALB (VPC origin) →
ECS Fargate, Cognito with MFA, 9 scope-bound KMS keys, ElastiCache Redis, S3, Secrets Manager, VPC endpoints,
CloudTrail, alarms. The app switches to cloud backends by environment: `BLOFIN_KEY_PROVIDER=kms`,
`BLOFIN_REDIS_URL`, `BLOFIN_AUTH_MODE=cognito`. `tests/test_cloud.py` checks KMS, Secrets Manager and Redis against
local simulators.

Regenerate (deterministic, same output every time):

```bash
pip install -r requirements.txt
python data/generate_employees.py
python data/generate_documents.py
python -m security.keys init
python -m security.encrypt_data
python -m rag.ingest
python -m pytest
```
