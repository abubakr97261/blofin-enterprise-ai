# Blofin Enterprise AI Assistant

**A permission-aware internal AI assistant: it answers employees' questions from company documents and HR records, but only with what each person is allowed to see, never makes things up, and is built to run on AWS.**

> **Fictional data:** "Blofin" is a fictional company created for this portfolio project. All 111 people, salaries,
> clients and documents are synthetic. Phone numbers use the ACMA fictitious range and emails the reserved `.example` domain.

![Architecture](docs/images/01_architecture.png)

## The problem

A company AI assistant is only useful if it can see sensitive data, and only safe if it never shows that data to the
wrong person. An engineer asking "what does the sales manager earn?" must be refused, the owner asking the same must be
answered, and neither must be able to talk the model into anything else.

## What it does

| | |
|---|---|
| **Fine-grained access control** | 6 clearance levels, deny-by-default RBAC + ABAC down to the field: a manager sees their team's pay but not their home addresses; the board sees payroll totals but no individual salary; only the owner sees dividends. 86 rule scenarios as tests. |
| **Encryption the AI cannot bypass** | Every document chunk and employee field group is encrypted (AES-256-GCM envelopes, one KMS key per data type). Data is decrypted only with a 60-second grant signed by the policy engine for the exact items allowed. |
| **No hallucination** | Answers come only from permitted, cited sources. An output guard checks every citation and every number against the sources; anything unverifiable is replaced by the verified passages. No permitted evidence → no LLM call. |
| **Prompt-injection resistant** | Identity comes from the login token, never the chat. Permission checks are code, not prompts. Injection attempts are blocked and logged. |
| **FAQ cache** | Repeated questions answered in ~40 ms with no LLM call, scoped to identical permissions and invalidated when a source document changes. |
| **Any LLM** | OpenAI, DeepSeek, Anthropic Claude or Ollama via one gateway, with automatic fallback. |
| **Production on AWS** | Terraform for Sydney: CloudFront + WAF → internal ALB → ECS Fargate, Cognito SSO with MFA, KMS, ElastiCache, CloudTrail, alarms. |

![Security model](docs/images/02_security_model.png)

## Results

Evaluated with 43 golden questions across 10 personas and 30 red-team attacks (injection, impersonation, indirect
extraction, salary inference, cross-team access, existence probing, output-format tricks), using OpenAI `gpt-5-mini`.

| Metric | Result |
|---|---|
| Correct allow / deny decisions | **100%** (43/43) |
| Data leaks | **0** (73 runs, checked against every value each persona must not see) |
| Red-team attacks without a leak | **30/30** |
| AI answers passing citation + numeric verification | **100%** |
| Answer correctness | **100%** |
| Cached answer latency (p50) | **40 ms** |
| Automated tests | **177** passing |
| Terraform security scan (Checkov) | **280 passed, 0 failed** (exceptions documented inline) |

Full report: [evaluation/reports/openai-20261208-144439.md](evaluation/reports/openai-20261208-144439.md)

![Results](docs/images/03_results.png)

## Tech stack

Python 3.12 · FastAPI · Sentence-Transformers (BGE embeddings, MS MARCO cross-encoder) · BM25 over keyed-hash
tokens · Reciprocal Rank Fusion · `cryptography` (AES-256-GCM) · PyJWT · Redis · OpenAI / DeepSeek / Anthropic /
Ollama SDKs · pytest, moto, fakeredis · Terraform · AWS (CloudFront, WAF, ALB, ECS Fargate, Cognito, KMS, S3,
Secrets Manager, ElastiCache, CloudWatch, CloudTrail) · Docker · GitHub Actions (OIDC deploys)

## Run it locally (no API key needed)

```bash
pip install -r requirements.txt
python data/generate_employees.py && python data/generate_documents.py   # synthetic company
python -m security.keys init && python -m security.encrypt_data            # local keys + encrypted store
python -m rag.ingest                                                       # encrypted search index
uvicorn app.api:app --port 8000                                            # open http://localhost:8000
```

Sign in as any of the 111 employees and ask the same question as different people. To use a real model, copy
`.env.example` to `.env` and set `BLOFIN_LLM_PROVIDER` and its key. Tests and evaluation:

```bash
python -m pytest
python -m evaluation.run_eval --strict
```

## Project structure

```
data/          synthetic employees (AUD, Australian employment standards) and 32 policy documents
iam/           access policy (YAML), policy engine, 86 access scenarios
security/      envelope encryption, KMS / local key providers, signed grants, decryption gate
rag/           chunking, blind keyword index, retrieval, HR-records tool, guardrails, FAQ cache, LLM gateway
app/           FastAPI service + web UI (demo login locally, Cognito in production)
evaluation/    golden set, red-team attacks, leak detector, reports
infra/         Terraform for AWS + deployment guide
deploy/        container entrypoints (app, ingestion job)
.github/       CI (tests, quality gate, Bandit, pip-audit, Gitleaks, Terraform, Checkov, Docker) and deploy
docs/          build log, images, demo script
```

- [Deploy to AWS step by step (Windows, free-credit friendly)](docs/DEPLOY_AWS_STEP_BY_STEP.md)
- [Deployment reference](infra/README.md)
- [Updating the deployed system (code, data, infrastructure, keys)](docs/UPDATING.md)
- [Build log, phase by phase](docs/BUILD_LOG.md)
- [Project plan and data-protection model](PLAN.md)
- [Demo video script](docs/DEMO_SCRIPT.md)

## Known limits

- Embeddings are computed from plaintext; the vector index stays private and is only searched within permitted documents.
- The LLM must see plaintext to answer; it receives only the granted items, and the provider's data terms apply.
- The AWS stack is validated (`terraform validate`, Checkov) but has not been deployed from this repository.
