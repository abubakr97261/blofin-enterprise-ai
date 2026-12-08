# GitHub Actions deploy role via OIDC (no long-lived AWS keys in GitHub).
# Enabled when var.github_repo is set, e.g. "your-user/blofin-enterprise-ai".
# Trust is limited to the protected "production" environment of that one repository.

variable "github_repo" {
  description = "owner/name of the GitHub repository allowed to deploy (empty = no deploy role)"
  type        = string
  default     = ""
}

resource "aws_iam_openid_connect_provider" "github" {
  count           = var.github_repo == "" ? 0 : 1
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"] # AWS validates GitHub's certificate chain itself
}

resource "aws_iam_role" "github_deploy" {
  count = var.github_repo == "" ? 0 : 1
  name  = "${local.name}-github-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.github_repo}:environment:production"
        }
      }
    }]
  })
  max_session_duration = 3600
}

# Terraform manages IAM, KMS and networking, so the deploy role needs broad rights. The risk is controlled by the
# trust policy above (one repo, one protected environment with required reviewers) rather than by narrow permissions.
resource "aws_iam_role_policy_attachment" "github_deploy" {
  #checkov:skip=CKV_AWS_274:Infrastructure-as-code deploy role; constrained by OIDC trust to a reviewed environment
  count      = var.github_repo == "" ? 0 : 1
  role       = aws_iam_role.github_deploy[0].name
  policy_arn = "arn:${data.aws_partition.p.partition}:iam::aws:policy/AdministratorAccess"
}

output "github_deploy_role_arn" {
  value = var.github_repo == "" ? null : aws_iam_role.github_deploy[0].arn
}
