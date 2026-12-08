# ------------------------------------------------------------------ data keys: one KMS key per sensitivity scope
# Matches security/crypto.py ALL_SCOPES. Alias format: alias/blofin-ai/<scope with ':' -> '-'>.
locals {
  scopes = ["doc:internal", "doc:confidential", "doc:restricted",
  "rec:directory", "rec:employment", "rec:leave", "rec:performance", "rec:compensation", "rec:personal"]
  account_root = "arn:${data.aws_partition.p.partition}:iam::${data.aws_caller_identity.me.account_id}:root"
  key_admin_actions = ["kms:Create*", "kms:Describe*", "kms:Enable*", "kms:List*", "kms:Put*", "kms:Update*",
    "kms:Revoke*", "kms:Disable*", "kms:Get*", "kms:Delete*", "kms:TagResource", "kms:UntagResource",
  "kms:ScheduleKeyDeletion", "kms:CancelKeyDeletion", "kms:RotateKeyOnDemand"]
}

resource "aws_kms_key" "scope" {
  for_each                = toset(local.scopes)
  description             = "Blofin AI data key for scope ${each.key}"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AdminsManageButCannotUse"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        Action    = local.key_admin_actions
        Resource  = "*"
      },
      {
        Sid       = "AppDecryptsOnlyThisScope"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_role.app_task.arn }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey"] # GenerateDataKey: FAQ cache writes
        Resource  = "*"
        Condition = { StringEquals = { "kms:EncryptionContext:scope" = each.key } }
      },
      {
        Sid       = "IngestionEncryptsOnly"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_role.ingest_task.arn }
        Action    = ["kms:GenerateDataKey"] # no kms:Decrypt: ingestion can lock data, never unlock it
        Resource  = "*"
        Condition = { StringEquals = { "kms:EncryptionContext:scope" = each.key } }
      }
    ]
  })
}

resource "aws_kms_alias" "scope" {
  for_each      = aws_kms_key.scope
  name          = "alias/blofin-ai/${replace(each.key, ":", "-")}"
  target_key_id = each.value.key_id
}

# ------------------------------------------------------------------ platform key: logs, buckets, secrets, Redis, ECR
resource "aws_kms_key" "platform" {
  description             = "Blofin AI platform encryption (S3, logs, secrets, cache, images)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAdmin"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "CloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
        Condition = { ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:${data.aws_partition.p.partition}:logs:${var.region}:${data.aws_caller_identity.me.account_id}:*" } }
      },
      {
        Sid       = "CloudTrail"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = ["kms:GenerateDataKey*", "kms:DescribeKey"]
        Resource  = "*"
      },
      {
        Sid       = "AlarmPublishersToEncryptedTopic"
        Effect    = "Allow"
        Principal = { Service = ["cloudwatch.amazonaws.com", "cloudtrail.amazonaws.com"] }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
      }
    ]
  })
}

resource "aws_kms_alias" "platform" {
  name          = "alias/blofin-ai/platform"
  target_key_id = aws_kms_key.platform.key_id
}
