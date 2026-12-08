# Deploy to AWS step by step (Windows, free-credit account)

This guide deploys the full system with `cost_profile = "lean"`: the same architecture and security as production,
sized to roughly **USD 5 per day** (estimate; NAT gateway, load balancer, one Fargate task and Redis are most of it).

**Budget plan for USD 200 of credit:** deploy, test, record your demo and screenshots, then **destroy the same day or
the next**. A day or two costs about USD 5–10. Leaving it running for a month would cost about USD 150.

> If an AWS service is not available on the Free plan, the error message will say so. Upgrading the account to the
> Paid plan is done in the Billing console; check the current terms there before upgrading.

All commands are PowerShell, run from `D:\RAG_Project\enterprise-ai-assistant` unless stated.

---

## 0. Secure the account first (5 minutes, once)

1. Sign in to the AWS console as the root user and enable **MFA on the root user** (Security credentials page).
2. Do day-to-day work with the CLI profile from step 2, not with root access keys. Never create root access keys.

## 1. Install the tools

```powershell
winget install --id Hashicorp.Terraform -e
winget install --id Docker.DockerDesktop -e
```

* Restart PowerShell afterwards. Start **Docker Desktop** once and let it finish setting up (it may ask to enable WSL 2).
* The AWS CLI is installed by the Agent Toolkit setup. Otherwise: `msiexec.exe /i https://awscli.amazonaws.com/AWSCLIV2.msi`

Check:

```powershell
terraform -version
docker version
aws --version
```

## 2. Sign in to AWS from the command line

```powershell
aws configure set region ap-southeast-2 --profile blofin
aws login --region ap-southeast-2 --profile blofin
$env:AWS_PROFILE = "blofin"
aws sts get-caller-identity
```

A browser window opens for sign-in; no access keys are typed. `$env:AWS_PROFILE` lasts for this PowerShell window
only: set it again in every new window.

**Hand the credentials to Terraform.** `aws login` stores a login session that the AWS CLI understands but the
Terraform AWS provider may not, and exported credentials expire after about an hour, which is shorter than a full
`terraform apply`. Add a profile that asks the CLI for fresh credentials whenever they expire (once):

```powershell
Add-Content $HOME\.aws\config "`n[profile blofin-tf]`nregion = ap-southeast-2`ncredential_process = aws configure export-credentials --profile blofin --format process"
```

Then in every PowerShell window used for Terraform:

```powershell
$env:AWS_PROFILE = "blofin-tf"
aws sts get-caller-identity
```

If the CLI itself reports expired credentials (after about 12 hours), run `aws login --profile blofin` again.

## 3. Configure the deployment

```powershell
cd infra
Copy-Item terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Set `cognito_domain_prefix` (something unique like `blofin-ai-yourname`) and `alarm_email` (your real email).
Keep `cost_profile = "lean"`.

## 4. Create the container registry and push the app image

```powershell
terraform init
terraform apply -target="aws_ecr_repository.app"
```

Type `yes` when asked. Then build and push the image (5–15 minutes the first time):

```powershell
$REPO = terraform output -raw ecr_repository_url
$REGISTRY = $REPO.Split("/")[0]
aws ecr get-login-password --region ap-southeast-2 | docker login --username AWS --password-stdin $REGISTRY
cd ..
docker build --platform linux/amd64 -t "${REPO}:v1" .
docker push "${REPO}:v1"
cd infra
```

## 5. Create everything else

```powershell
terraform plan -out=tfplan
terraform apply tfplan
```

Read the plan summary before applying (about 120 resources). The apply takes **15–25 minutes**; CloudFront is the slowest part.

Then check your email and click **Confirm subscription** on the AWS Notification message, so alarms and
budget alerts reach you.

## 6. Add your LLM API key

```powershell
aws secretsmanager put-secret-value --secret-id (terraform output -raw llm_api_key_secret) --secret-string "PASTE_YOUR_OPENAI_KEY"
```

The key lives only in Secrets Manager, never in Terraform files or git.

## 7. Upload the company data and run ingestion

```powershell
$SRC = terraform output -raw source_bucket
aws s3 sync ..\data\documents "s3://$SRC/documents/"
aws s3 cp ..\data\structured\employees.csv "s3://$SRC/structured/employees.csv"
Invoke-Expression (terraform output -raw run_ingestion_command)
```

Watch it run (2–5 minutes). Press Ctrl+C to stop watching once you see `uploaded ... files`:

```powershell
aws logs tail /ecs/blofin-ai-prod/ingest --follow
```

## 8. Start the app on the new index

```powershell
aws ecs update-service --cluster blofin-ai-prod --service blofin-ai-prod-app --force-new-deployment
aws ecs wait services-stable --cluster blofin-ai-prod --services blofin-ai-prod-app
```

## 9. Create your login

Use an email you can open. `custom:employee_id` decides who you are inside the app: `BF0001` is the owner,
`BF0002` the CEO, `BF0026` a graduate engineer.

```powershell
aws cognito-idp admin-create-user --user-pool-id (terraform output -raw cognito_user_pool_id) `
  --username you@example.com `
  --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true Name=custom:employee_id,Value=BF0026
```

You receive a temporary password by email. Create one user per persona you want to demo (each needs its own email
address; Gmail-style `you+ceo@gmail.com` aliases work).

## 10. Use it

```powershell
terraform output app_url
```

Open the URL, sign in, set a new password, and scan the MFA QR code with an authenticator app. Try the same
question as different people. Logs: `aws logs tail /ecs/blofin-ai-prod/app --follow`

## 11. Tear it down (do not skip)

```powershell
terraform destroy
```

Type `yes`. This removes everything, including the data buckets (lean profile only). Afterwards:

* KMS keys and secrets enter a deletion waiting period, which is normal.
* Next day, open **Billing and Cost Management** and confirm the daily cost has dropped to about zero.

To deploy again later, repeat steps 4–10 (the image push is quicker the second time).

To change a running deployment (new code, documents, settings or API key), see [UPDATING.md](UPDATING.md).

---

## If something goes wrong

| Symptom | Fix |
|---|---|
| `ExpiredToken` / `Unable to locate credentials` | Run step 2 again |
| Terraform: `No valid credential sources found` | `$env:AWS_PROFILE = "blofin-tf"` in this window (step 2) |
| Apply stopped with `ExpiredToken` and a resource shown as `(tainted)` | Check the resource finished in the console, then `terraform untaint <resource>` and run `terraform apply` again |
| `cognito domain already exists` | Choose a different `cognito_domain_prefix` |
| Docker `cannot connect to the Docker daemon` | Start Docker Desktop and wait until it says it is running |
| App shows errors after start | `aws logs tail /ecs/blofin-ai-prod/app --follow`; usually the LLM key (step 6) or ingestion not run (step 7) |
| Site blocked | WAF allows Australia only (`allowed_countries`); add your country code if you are travelling |
| `terraform destroy` stuck on a bucket | Only the `production` profile keeps buckets; empty them in the S3 console, then destroy again |
