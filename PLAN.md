# Blofin Enterprise AI Assistant: Project Plan

> **Fictional data notice:** "Blofin" is used here as a fictional company for a portfolio project.
> All people, salaries, clients, documents and figures are synthetic and do not describe any real
> organisation or person.

An internal AI assistant for a 111-person Australian trading company. It answers questions from
company documents (RAG), but only within each person's clearance (IAM), never invents facts,
answers repeated questions from a permission-scoped cache, and runs on AWS with production
networking and IAM.

## Organisation (as modelled)

| Group | People | Notes |
|---|---|---|
| Owner | 1 | Sole shareholder |
| CEO, Managing Director | 2 | Executive |
| Board of directors | 10 | Non-executive, incl. Chair |
| HR | 10 | 1 Head, 1 Manager, 8 officers |
| Technical | 45 | 1 Head, 4 team managers, 4 teams × 10 engineers |
| Sales | 43 | 1 Head, 2 team managers, 2 teams × 20 sales staff |
| **Total** | **111** | 98 staff + 13 executives/board |

Assumption: managers and heads are counted in addition to the 10/40/40 team members for the
Technical and Sales departments, and within the 10 for HR.

Australian standards throughout: AUD, financial year 1 July – 30 June, Superannuation Guarantee
12%, National Employment Standards (Fair Work Act 2009), Privacy Act 1988, WHS Act 2011,
AML/CTF Act 2006 (AUSTRAC), ASIC obligations, NSW/VIC long service leave, fortnightly pay.

## Phases

| # | Phase | Delivers | Status |
|---|---|---|---|
| 0 | Architecture | Request-flow and access-ladder diagrams, this plan | ✅ Done |
| 1 | Company data | Employee records (AUD), org chart, HR/Sales/Technical/Executive documents with access labels, access matrix, IAM test cases | ✅ Done |
| 1.5 | Data encryption | Envelope encryption (AES-256-GCM, one data key per value, KEK per sensitivity scope), encrypted store for employee field groups and documents, grant-gated decryption with audit log, 13 security tests | ✅ Done |
| 2 | Policy engine | RBAC + ABAC rules as code (document-, team- and field-level), deny-by-default; issues signed decryption grants; 86 IAM scenarios + 7 end-to-end grant→decrypt tests, mutation-checked | ✅ Done |
| 3 | Secure RAG core | Ingestion that encrypts every chunk (ACL labels kept in clear for filtering), permission pre-filtered hybrid search, structured HR-records tool with field-level redaction, multi-LLM gateway (OpenAI / DeepSeek / Anthropic / Ollama) | ✅ Done |
| 4 | Guardrails + FAQ cache | Prompt-injection screen, grounding/citation verification, "I don't know" fallback, PII redaction; semantic FAQ cache keyed by access scope with invalidation on document change | ✅ Done |
| 5 | Application | FastAPI service, JWT auth (local) → Cognito (AWS), chat UI with login-as-persona demo, audit log | ✅ Done |
| 6 | Evaluation & red-teaming | Access-leak tests, jailbreak attempts, groundedness/faithfulness scores, cache hit-rate | ✅ Done (offline) |
| 7 | AWS deployment | Terraform: VPC (public/private/isolated subnets, NAT, VPC endpoints), ALB + WAF + CloudFront, ECS Fargate, Cognito, ElastiCache Redis, S3 (encrypted index, searched in memory) + KMS, Secrets Manager, least-privilege IAM roles, CloudWatch, CloudTrail | ✅ Written and validated (`terraform validate`), not yet deployed |
| 8 | CI/CD & docs | GitHub Actions (tests, security scan, deploy), architecture docs, demo video script, LinkedIn post | ✅ Done |

## Layers (request path)

1. **Edge:** CloudFront + WAF (rate limiting, OWASP rules)
2. **Identity:** Cognito JWT carrying `role`, `department`, `team`, `level`
3. **Policy engine:** decides allowed documents, teams and fields; deny by default
4. **Input guardrails + FAQ cache:** injection/jailbreak screen; cache hit needs same permissions, similarity ≥ 0.85 and the same key terms
5. **Retrieval:** hybrid (dense + BM25) search, ACL filter applied *before* search; results are still ciphertext
6. **Decryption gate:** decrypts only the chunks/fields named in the policy engine's signed grant (KMS in AWS)
7. **LLM gateway:** provider-agnostic, timeouts, retries, fallbacks
8. **Output guardrails:** answer buffered and verified before display: valid citations required, every number must appear in a cited source, secrets/TFNs redacted; failures fall back to the verified passages
9. **Audit:** every question, decision (allow/deny/partial) and source logged

## Data protection model

| Data | At rest in the AI store | Who can turn it back into text |
|---|---|---|
| Document titles and bodies, chunks | AES-256-GCM, KEK per classification (`doc:internal/confidential/restricted`) | Decryption gate, with a grant listing that exact document |
| Employee records | Encrypted per field group (`rec:directory`, `employment`, `leave`, `performance`, `compensation`, `personal`) | Decryption gate, with a grant listing that employee + field group |
| Access labels, ids, department, team, role, level | Plaintext (needed to filter before search) | n/a |
| FAQ cache entries | Encrypted with the scope of the most sensitive source used | Decryption gate |

Keys: local keyring (`.keys/`, git-ignored) for development; AWS KMS customer-managed keys per scope in
production, with key policies that allow `kms:Decrypt` only to the decryption service's IAM role.

**Known limits, handled by other layers:** embeddings are computed from plaintext before encryption, and vectors can
reveal topic similarity, so the vector index itself sits in a private subnet with encryption at rest and is never
exposed. The ACL pre-filter ensures restricted vectors are never even searched for unauthorised users. The LLM must
see plaintext to answer, so it only ever receives the decrypted items in the grant.
