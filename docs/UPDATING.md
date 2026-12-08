# Updating the deployed system

How to roll out a change to the running AWS deployment. All commands are PowerShell, run from
`D:\RAG_Project\enterprise-ai-assistant\infra` unless stated. First-time deployment is covered in
[DEPLOY_AWS_STEP_BY_STEP.md](DEPLOY_AWS_STEP_BY_STEP.md).

> Pushing code to GitHub only runs CI (tests and checks). It does **not** update the live app. Use the steps below,
> or set up the [automatic deploy workflow](#optional-deploy-from-github) once.

## Which update do I need?

| You changed… | Do this | New image? | Typical time |
|---|---|---|---|
| App code or UI (`app/`, `rag/`, `iam/`, `security/`, HTML/CSS/JS) | [A. New app version](#a-new-app-version-code-or-ui) | Yes | 3–10 min |
| Company documents or employee data (`data/documents/`, `data/structured/employees.csv`) | [B. New company data](#b-new-company-data-documents-or-employees) | No | 5–10 min |
| Infrastructure (`infra/*.tf`) | [C. Infrastructure change](#c-infrastructure-change) | No | 1–20 min |
| LLM API key (new key, or switched provider) | [D. New or rotated API key](#d-new-or-rotated-llm-api-key) | No | 2–3 min |

## Before any update (every new PowerShell window)

```powershell
cd D:\RAG_Project\enterprise-ai-assistant\infra
$env:AWS_PROFILE = "blofin-tf"
aws sts get-caller-identity
```

If that reports expired credentials, sign in again with `aws login --profile blofin`, then repeat the last line.

---

## A. New app version (code or UI)

1. **Test locally first:**

   ```powershell
   cd ..
   python -m pytest
   uvicorn app.api:app --port 8000      # check the change at http://localhost:8000, then Ctrl+C
   cd infra
   ```

2. **Start Docker Desktop** and wait for "Engine running".

3. **Sign Docker in to your AWS registry** (valid for 12 hours):

   ```powershell
   $REPO = terraform output -raw ecr_repository_url
   cmd /c "aws ecr get-login-password --region ap-southeast-2 | docker login --username AWS --password-stdin $($REPO.Split('/')[0])"
   ```

   Expect `Login Succeeded`. (`cmd /c` avoids a Windows PowerShell 5.1 bug that corrupts piped passwords.)

4. **Build and push the new version.** Use the next unused tag (v2, v3, …); tags can't be overwritten.

   ```powershell
   $TAG = "v2"
   docker build --platform linux/amd64 -t "${REPO}:$TAG" ..
   docker push "${REPO}:$TAG"
   ```

   Only the changed layers are rebuilt and uploaded, so this is much faster than the first time.

5. **Record the tag** in `terraform.tfvars` (`image_tag = "v2"`), so a later `terraform apply` keeps this version:

   ```powershell
   notepad terraform.tfvars
   ```

6. **Roll it out:**

   ```powershell
   terraform apply
   aws ecs wait services-stable --cluster blofin-ai-prod --services blofin-ai-prod-app
   ```

   The apply should show 1 resource added and 1 changed (a new task definition, and the service pointed at it). ECS
   starts the new container, waits for it to pass health checks, then stops the old one: no downtime. If the new
   version fails health checks, ECS rolls back automatically.

7. **Clear CloudFront's cache of the UI files.** CloudFront keeps `/static/*` (JavaScript, CSS) for up to a day, so
   without this, browsers keep getting the old UI:

   ```powershell
   $DIST = aws cloudfront list-distributions --query "DistributionList.Items[?Comment=='Blofin AI Assistant'].Id" --output text
   aws cloudfront create-invalidation --distribution-id $DIST --paths "/static/*"
   ```

   It completes in a minute or two. The first 1,000 invalidation paths each month are free.

8. **Check it:** open `terraform output -raw app_url` and hard-refresh the browser (Ctrl+F5).

**Roll back** to the previous version: set `image_tag = "v1"` in `terraform.tfvars` and run `terraform apply`.

---

## B. New company data (documents or employees)

No new image: the data is encrypted and re-indexed inside AWS by the ingestion task.

1. **Edit or regenerate the data locally** (`data\documents\...` or `data\structured\employees.csv`). Every document
   needs the YAML front matter with its `access` rules; see existing files for the format.

2. **Upload to the source bucket:**

   ```powershell
   $SRC = terraform output -raw source_bucket
   aws s3 sync ..\data\documents "s3://$SRC/documents/" --delete
   aws s3 cp ..\data\structured\employees.csv "s3://$SRC/structured/employees.csv"
   ```

   `--delete` also removes documents you deleted locally.

3. **Run the ingestion task** (encrypts with KMS, rebuilds the search index, clears stale cached answers):

   ```powershell
   Invoke-Expression (terraform output -raw run_ingestion_command)
   aws logs tail /ecs/blofin-ai-prod/ingest --follow
   ```

   Wait for `uploaded ... files to s3://...index...`, then press Ctrl+C.

4. **Restart the app on the new index:**

   ```powershell
   aws ecs update-service --cluster blofin-ai-prod --service blofin-ai-prod-app --force-new-deployment
   aws ecs wait services-stable --cluster blofin-ai-prod --services blofin-ai-prod-app
   ```

The nightly schedule (01:00 AEST) also re-runs ingestion automatically, but step 4 is still needed for the app to load it.

**New employee who needs a login:** add them to `employees.csv` (steps 1–4), then create their Cognito user with the
same `employee_id` (see step 9 of the deployment guide).

---

## C. Infrastructure change

```powershell
terraform fmt
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

**Read the plan before applying.** Pay attention to anything marked `must be replaced` or `destroy`: replacing the
VPC, load balancer, Redis or KMS keys can cause downtime or data loss. Changes to CloudFront take 5–15 minutes.

---

## D. New or rotated LLM API key

```powershell
aws secretsmanager put-secret-value --secret-id (terraform output -raw llm_api_key_secret) --secret-string "PASTE_NEW_KEY"
aws ecs update-service --cluster blofin-ai-prod --service blofin-ai-prod-app --force-new-deployment
aws ecs wait services-stable --cluster blofin-ai-prod --services blofin-ai-prod-app
```

The key is injected when a container starts, so the restart is what makes it take effect. Revoke the old key in the
provider's dashboard afterwards.

**Switching provider** (for example OpenAI to Anthropic): set `llm_provider` and `llm_model` in `terraform.tfvars`,
run `terraform apply` (this changes which environment variable the key is delivered in), then run the commands above
with the new provider's key.

---

## If something goes wrong

| Symptom | Check |
|---|---|
| `services-stable` never finishes | `aws logs tail /ecs/blofin-ai-prod/app --since 15m`; ECS rolls back failed versions on its own |
| `tag invalid` / `already exists` on push | That tag is used; pick the next one (tags are immutable) |
| Docker `failed to connect to the docker API` | Docker Desktop isn't running |
| Push denied / `no basic auth credentials` | Repeat step A3 (the registry login lasts 12 hours) |
| App works but shows old answers | Cached answers clear on ingestion; for code changes, hard-refresh the browser (Ctrl+F5) |
| Any `ExpiredToken` | `aws login --profile blofin`, then retry |

---

## Optional: deploy from GitHub

`.github/workflows/deploy.yml` runs update A on GitHub's servers when you click **Run workflow** and approve it, with
no Docker Desktop or local credentials needed. One-time setup:

1. Move Terraform state to an S3 bucket (see the `backend "s3"` block in `infra/versions.tf`).
2. Add `github_repo = "abubakr97261/blofin-enterprise-ai"` to `terraform.tfvars` and run `terraform apply`; note the
   `github_deploy_role_arn` output.
3. In GitHub, under **Settings > Environments**, create `production` with yourself as a required reviewer; under
   **Settings > Variables**, add `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET`, `COGNITO_DOMAIN_PREFIX` and `ALARM_EMAIL`.

Each image is then tagged with its commit ID, so every deployment traces back to exact code.
