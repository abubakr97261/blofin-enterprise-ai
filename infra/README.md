# Deploying the Blofin AI Assistant to AWS

Region: **ap-southeast-2 (Sydney)**, so company data stays in Australia. Everything is Terraform.

## Architecture

```
Staff browser ──HTTPS──► CloudFront + AWS WAF (AU only, rate limits, AWS managed rules)
                              │  VPC origin (private, no public ALB)
                              ▼
   ┌──────────────────────── VPC 10.40.0.0/16, 2 AZs ────────────────────────────┐
   │ public subnets    NAT gateway (outbound only: LLM provider API)              │
   │ private subnets   internal ALB ──► ECS Fargate app tasks (2–6, auto scaling) │
   │                   ECS Fargate ingestion task (nightly / on demand)           │
   │                   VPC endpoints: S3, KMS, Secrets Manager, ECR, Logs, STS    │
   │ isolated subnets  ElastiCache Redis (FAQ cache, TLS + AUTH, multi-AZ)        │
   └──────────────────────────────────────────────────────────────────────────────┘
   Cognito (staff SSO, MFA required) · KMS (9 data keys + 1 platform key) · S3 (source / index / trail)
   Secrets Manager · CloudWatch Logs + alarms → SNS email · CloudTrail (log file validation) · VPC flow logs
```

## Security design

| Control | How |
|---|---|
| No public servers | ALB is internal; CloudFront reaches it through a **VPC origin**. Tasks have no public IPs. |
| Edge filtering | WAF: Australia-only, 300 req / 5 min per IP, IP reputation, OWASP common rules, known bad inputs |
| Identity | Cognito, admin-created users only, **MFA required**, 14-char passwords. `employee_id` is immutable and set by HR |
| Separation of duties | **App role** can decrypt but cannot read plaintext sources. **Ingestion role** reads sources and can encrypt (`GenerateDataKey`) but has **no `kms:Decrypt`** |
| Key scoping | One KMS key per data scope; key policies require `kms:EncryptionContext:scope` to match, so the salary key cannot open documents. Account admins can manage keys but not use them |
| Encryption | Everything at rest uses KMS (S3, Redis, logs, secrets, ECR, SNS); TLS everywhere; S3 denies non-TLS requests |
| Network | Three subnet tiers; security groups chain CloudFront → ALB → app → Redis; AWS APIs go through VPC endpoints |
| Containers | Non-root user, all Linux capabilities dropped, no ECS Exec, immutable image tags, scan on push |
| Audit | App audit log (question hashes only) → CloudWatch; CloudTrail with S3 data events and tamper-evident digests; VPC flow logs |
| Alerting | Alarms for prompt-injection spikes, denied-access spikes, 5xx errors, unhealthy tasks → email |

## Validation

`terraform fmt` clean and `terraform validate` passes (Terraform 1.17.3, AWS provider 5.100.0, pinned in
`.terraform.lock.hcl`). `terraform plan` needs AWS credentials and has not been run.

## Deploy

> **New to AWS or using free credits?** Follow [docs/DEPLOY_AWS_STEP_BY_STEP.md](../docs/DEPLOY_AWS_STEP_BY_STEP.md)
> (Windows, `cost_profile = "lean"`, about USD 5/day, with teardown).

Prerequisites: AWS account, AWS CLI v2 logged in with an admin role, Terraform ≥ 1.6, Docker.

```bash
cd enterprise-ai-assistant/infra
cp terraform.tfvars.example terraform.tfvars      # edit: image_tag, cognito_domain_prefix, alarm_email

# 1. Create the registry first, then build and push the image
terraform init
terraform apply -target=aws_ecr_repository.app
REPO=$(terraform output -raw ecr_repository_url)
aws ecr get-login-password --region ap-southeast-2 | docker login --username AWS --password-stdin ${REPO%/*}
docker build --platform linux/amd64 -t $REPO:v1.0.0 ..
docker push $REPO:v1.0.0

# 2. Everything else (~15 min; CloudFront is the slow part)
terraform apply

# 3. Put the LLM key in Secrets Manager (never in Terraform or git)
aws secretsmanager put-secret-value --secret-id $(terraform output -raw llm_api_key_secret) --secret-string "sk-..."

# 4. Upload the source data and run ingestion (encrypts with KMS, writes the index bucket)
SRC=$(terraform output -raw source_bucket)
aws s3 sync ../data/documents  s3://$SRC/documents/
aws s3 cp   ../data/structured/employees.csv s3://$SRC/structured/employees.csv
eval "$(terraform output -raw run_ingestion_command)"

# 5. Start the app on the new index
aws ecs update-service --cluster blofin-ai-prod --service blofin-ai-prod-app --force-new-deployment

# 6. Create staff logins (HR provisions; employee_id links the login to the HR record)
aws cognito-idp admin-create-user --user-pool-id $(terraform output -raw cognito_user_pool_id) \
  --username jane@company.example --user-attributes Name=email,Value=jane@company.example \
  Name=email_verified,Value=true Name=custom:employee_id,Value=BF0026
```

Open `terraform output app_url`. Users set a password and an authenticator-app MFA code on first sign-in.

Notes
* Use a remote state backend (S3 with encryption, see `versions.tf`). State contains the generated Redis token
  and grant-signing key.
* The app keys and data are re-created in AWS. The local `.keys/` keyring is never uploaded.
* Updating documents: upload to the source bucket; the nightly ingestion job re-encrypts, re-indexes and clears
  stale cache entries. Then roll the app service (step 5).
* Custom domain: request an ACM certificate in us-east-1 and set it on the CloudFront distribution.

## Cost (rough estimate, verify with the AWS Pricing Calculator)

Order of magnitude for the default sizing in Sydney: about **USD 350–450 per month** before LLM API usage.
The largest items are the 2 Fargate tasks, 6 interface VPC endpoints across 2 AZs, the NAT gateway and the ALB.
For a short demo: set `app_min_tasks = 1`, keep `single_nat_gateway = true`, and run `terraform destroy` afterwards
(deletion protection on the ALB and Cognito pool must be switched off first).

## Tear down

```bash
terraform destroy
```
