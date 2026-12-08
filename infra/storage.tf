# ------------------------------------------------------------------ S3
#   source : plaintext documents + HR export. Read only by the ingestion task.
#   index  : encrypted store + vectors produced by ingestion. Read by the app.
#   trail  : CloudTrail audit logs.
locals {
  buckets = {
    source = "${local.name}-source-${data.aws_caller_identity.me.account_id}"
    index  = "${local.name}-index-${data.aws_caller_identity.me.account_id}"
    trail  = "${local.name}-trail-${data.aws_caller_identity.me.account_id}"
  }
}

resource "aws_s3_bucket" "b" {
  #checkov:skip=CKV2_AWS_6:Public access block applied to every bucket via aws_s3_bucket_public_access_block.b (for_each)
  #checkov:skip=CKV2_AWS_61:Lifecycle applied to every bucket via aws_s3_bucket_lifecycle_configuration.b (for_each)
  #checkov:skip=CKV_AWS_21:Versioning enabled on every bucket via aws_s3_bucket_versioning.b (for_each)
  #checkov:skip=CKV_AWS_145:SSE-KMS on every bucket via aws_s3_bucket_server_side_encryption_configuration.b (for_each)
  #checkov:skip=CKV_AWS_18:Object access is recorded by CloudTrail S3 data events (monitoring.tf)
  #checkov:skip=CKV_AWS_144:Data residency: data stays in ap-southeast-2; versioning + KMS protect against loss
  #checkov:skip=CKV2_AWS_62:Ingestion is scheduled/on demand; no event-driven consumers
  for_each      = local.buckets
  bucket        = each.value
  force_destroy = local.lean # lean: terraform destroy also empties the buckets
}

resource "aws_s3_bucket_public_access_block" "b" {
  for_each                = aws_s3_bucket.b
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "b" {
  for_each = aws_s3_bucket.b
  bucket   = each.value.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_versioning" "b" {
  for_each = aws_s3_bucket.b
  bucket   = each.value.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "b" {
  for_each = aws_s3_bucket.b
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.platform.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "b" {
  for_each = aws_s3_bucket.b
  bucket   = each.value.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration { noncurrent_days = 90 }
    abort_incomplete_multipart_upload { days_after_initiation = 7 }
  }
}

# TLS only, and on the source bucket: nobody but the ingestion role may read objects
resource "aws_s3_bucket_policy" "source" {
  bucket = aws_s3_bucket.b["source"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.deny_insecure["source"],
      {
        Sid       = "OnlyIngestionReads"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.b["source"].arn}/*"
        Condition = { StringNotLike = { "aws:PrincipalArn" = [aws_iam_role.ingest_task.arn, "${local.account_root}"] } }
      }
    ]
  })
}

resource "aws_s3_bucket_policy" "index" {
  bucket = aws_s3_bucket.b["index"].id
  policy = jsonencode({ Version = "2012-10-17", Statement = [local.deny_insecure["index"]] })
}

resource "aws_s3_bucket_policy" "trail" {
  bucket = aws_s3_bucket.b["trail"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.deny_insecure["trail"],
      {
        Sid       = "CloudTrailAclCheck"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:GetBucketAcl"
        Resource  = aws_s3_bucket.b["trail"].arn
      },
      {
        Sid       = "CloudTrailWrite"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.b["trail"].arn}/AWSLogs/${data.aws_caller_identity.me.account_id}/*"
        Condition = { StringEquals = { "s3:x-amz-acl" = "bucket-owner-full-control" } }
      }
    ]
  })
}

locals {
  deny_insecure = { for k, b in aws_s3_bucket.b : k => {
    Sid       = "DenyInsecureTransport"
    Effect    = "Deny"
    Principal = "*"
    Action    = "s3:*"
    Resource  = [b.arn, "${b.arn}/*"]
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  } }
}

# ------------------------------------------------------------------ Secrets Manager
resource "random_bytes" "grant_signing_key" {
  length = 32
}

resource "aws_secretsmanager_secret" "grant_key" {
  #checkov:skip=CKV2_AWS_57:Rotation also changes the blind-index key; rotate together with a re-ingest (runbook)
  name       = "${local.name}/grant-signing-key"
  kms_key_id = aws_kms_key.platform.arn
}

resource "aws_secretsmanager_secret_version" "grant_key" {
  secret_id     = aws_secretsmanager_secret.grant_key.id
  secret_string = random_bytes.grant_signing_key.base64
}

resource "aws_secretsmanager_secret" "llm_api_key" {
  #checkov:skip=CKV2_AWS_57:Third-party API key; rotated in the provider console, then updated here
  name        = "${local.name}/llm-api-key"
  description = "API key for ${var.llm_provider}. Set the value after apply (see infra/README.md)."
  kms_key_id  = aws_kms_key.platform.arn
}

resource "aws_secretsmanager_secret_version" "llm_api_key" {
  secret_id     = aws_secretsmanager_secret.llm_api_key.id
  secret_string = "SET_ME"
  lifecycle { ignore_changes = [secret_string] } # real value set out-of-band, never in Terraform state
}

# ------------------------------------------------------------------ ElastiCache Redis (shared FAQ cache)
resource "random_password" "redis_auth" {
  length  = 48
  special = false
}

resource "aws_elasticache_subnet_group" "redis" {
  name       = "${local.name}-redis"
  subnet_ids = aws_subnet.isolated[*].id
}

resource "aws_elasticache_replication_group" "redis" {
  #checkov:skip=CKV2_AWS_50:Multi-AZ failover on in production; single node in cost_profile=lean (cache only, rebuildable)
  replication_group_id       = "${local.name}-faq"
  description                = "Permission-scoped FAQ cache (entries are already encrypted by the app)"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.redis_node_type
  num_cache_clusters         = local.lean ? 1 : 2
  automatic_failover_enabled = !local.lean
  multi_az_enabled           = !local.lean
  subnet_group_name          = aws_elasticache_subnet_group.redis.name
  security_group_ids         = [aws_security_group.redis.id]
  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.platform.arn
  transit_encryption_enabled = true
  auth_token                 = random_password.redis_auth.result
  snapshot_retention_limit   = 1
  apply_immediately          = true
}

resource "aws_secretsmanager_secret" "redis_url" {
  #checkov:skip=CKV2_AWS_57:Contains the Redis AUTH token; rotate via ElastiCache auth-token rotation + terraform apply
  name       = "${local.name}/redis-url"
  kms_key_id = aws_kms_key.platform.arn
}

resource "aws_secretsmanager_secret_version" "redis_url" {
  secret_id     = aws_secretsmanager_secret.redis_url.id
  secret_string = "rediss://:${random_password.redis_auth.result}@${aws_elasticache_replication_group.redis.primary_endpoint_address}:6379/0"
}

# ------------------------------------------------------------------ ECR
resource "aws_ecr_repository" "app" {
  name                 = var.project
  image_tag_mutability = "IMMUTABLE"
  force_delete         = local.lean
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.platform.arn
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({ rules = [{
    rulePriority = 1, description = "keep last 15 images"
    selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 15 }
    action       = { type = "expire" }
  }] })
}
