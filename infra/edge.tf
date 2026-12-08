# ------------------------------------------------------------------ WAF (CloudFront scope -> us-east-1)
resource "aws_wafv2_web_acl" "app" {
  provider = aws.us_east_1
  name     = "${local.name}-waf"
  scope    = "CLOUDFRONT"
  default_action {
    allow {}
  }

  rule {
    name     = "allow-only-staff-countries"
    priority = 0
    action {
      block {}
    }
    statement {
      not_statement {
        statement {
          geo_match_statement { country_codes = var.allowed_countries }
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "geo-block"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "rate-limit-per-ip"
    priority = 1
    action {
      block {}
    }
    statement {
      rate_based_statement {
        limit              = 300 # requests per 5 minutes per IP (the app also limits 20 questions/min per user)
        aggregate_key_type = "IP"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "rate-limit"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesAmazonIpReputationList"
    priority = 2
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesAmazonIpReputationList"
        vendor_name = "AWS"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesAmazonIpReputationList"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 3
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesCommonRuleSet"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesKnownBadInputsRuleSet"
    priority = 4
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
        vendor_name = "AWS"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesKnownBadInputsRuleSet"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${local.name}-waf"
    sampled_requests_enabled   = true
  }
}

# WAF request logs (log group name must start with aws-waf-logs-; same region as the web ACL)
resource "aws_kms_key" "waf_logs" {
  provider                = aws.us_east_1
  description             = "Blofin AI WAF log encryption (us-east-1)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "AccountAdmin", Effect = "Allow", Principal = { AWS = local.account_root }, Action = "kms:*", Resource = "*" },
      {
        Sid       = "CloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.us-east-1.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
        Condition = { ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:${data.aws_partition.p.partition}:logs:us-east-1:${data.aws_caller_identity.me.account_id}:*" } }
      }
    ]
  })
}

resource "aws_cloudwatch_log_group" "waf" {
  provider          = aws.us_east_1
  name              = "aws-waf-logs-${local.name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.waf_logs.arn
}

resource "aws_wafv2_web_acl_logging_configuration" "app" {
  provider                = aws.us_east_1
  resource_arn            = aws_wafv2_web_acl.app.arn
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]
  redacted_fields {
    single_header { name = "authorization" } # never log login tokens
  }
}

# ------------------------------------------------------------------ CloudFront -> internal ALB (VPC origin)
resource "aws_cloudfront_vpc_origin" "alb" {
  vpc_origin_endpoint_config {
    name                   = "${local.name}-alb"
    arn                    = aws_lb.app.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "http-only"
    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
}

data "aws_cloudfront_cache_policy" "disabled" { name = "Managed-CachingDisabled" }
data "aws_cloudfront_cache_policy" "optimized" { name = "Managed-CachingOptimized" }
data "aws_cloudfront_origin_request_policy" "all_viewer" { name = "Managed-AllViewerExceptHostHeader" }
data "aws_cloudfront_response_headers_policy" "security" { name = "Managed-SecurityHeadersPolicy" }

resource "aws_cloudfront_distribution" "app" {
  #checkov:skip=CKV2_AWS_42:Default *.cloudfront.net certificate until a company domain + ACM certificate is added
  #checkov:skip=CKV_AWS_174:Minimum TLS version is only configurable with a custom certificate (see CKV2_AWS_42)
  #checkov:skip=CKV_AWS_305:The app serves / itself (no S3 index object)
  #checkov:skip=CKV_AWS_310:Single-region origin by design (data residency); ECS spans two AZs for availability
  #checkov:skip=CKV_AWS_86:Requests are recorded in WAF logs and the app audit log
  #checkov:skip=CKV2_AWS_47:Log4j protection provided by AWSManagedRulesKnownBadInputsRuleSet in the attached web ACL
  enabled         = true
  comment         = "Blofin AI Assistant"
  price_class     = "PriceClass_All" # includes Australian edge locations
  http_version    = "http2and3"
  is_ipv6_enabled = true
  web_acl_id      = aws_wafv2_web_acl.app.arn

  origin {
    origin_id   = "alb"
    domain_name = aws_lb.app.dns_name
    vpc_origin_config {
      vpc_origin_id = aws_cloudfront_vpc_origin.alb.id
    }
  }

  # API + HTML: never cached (answers are per-user)
  default_cache_behavior {
    target_origin_id           = "alb"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    compress                   = true
  }

  # Static UI assets: safe to cache at the edge
  ordered_cache_behavior {
    path_pattern               = "/static/*"
    target_origin_id           = "alb"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    compress                   = true
  }

  restrictions {
    geo_restriction {
      restriction_type = "whitelist"
      locations        = var.allowed_countries
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true    # use acm_certificate_arn (us-east-1) for a custom domain
    minimum_protocol_version       = "TLSv1" # AWS fixes this to TLSv1 for the default certificate; set TLSv1.2_2021 with a custom-domain certificate
  }
}

# ------------------------------------------------------------------ Cognito (staff sign-in)
resource "aws_cognito_user_pool" "staff" {
  name                     = "${local.name}-staff"
  deletion_protection      = local.lean ? "INACTIVE" : "ACTIVE"
  mfa_configuration        = "ON"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  admin_create_user_config { allow_admin_create_user_only = true } # no self sign-up: HR provisions staff

  software_token_mfa_configuration { enabled = true }

  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 3
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # Links the login to the HR record. Set by HR at user creation; users cannot change it.
  schema {
    name                = "employee_id"
    attribute_data_type = "String"
    mutable             = false
    string_attribute_constraints {
      min_length = 6
      max_length = 6
    }
  }
}

resource "aws_cognito_user_pool_domain" "staff" {
  domain       = var.cognito_domain_prefix
  user_pool_id = aws_cognito_user_pool.staff.id
}

resource "aws_cognito_user_pool_client" "web" {
  name                                 = "web"
  user_pool_id                         = aws_cognito_user_pool.staff.id
  generate_secret                      = false # browser app: authorization code + PKCE
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  # Only "openid": adding "email" narrows the ID token to email claims and drops custom:employee_id
  allowed_oauth_scopes         = ["openid"]
  supported_identity_providers = ["COGNITO"]
  callback_urls                = ["https://${aws_cloudfront_distribution.app.domain_name}/"]
  logout_urls                  = ["https://${aws_cloudfront_distribution.app.domain_name}/"]
  # Must cover every attribute in the requested scopes: the "email" scope needs email AND email_verified,
  # otherwise the token endpoint returns invalid_grant.
  read_attributes               = ["email", "email_verified", "custom:employee_id"]
  write_attributes              = ["email"] # employee_id is not writable by users
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  id_token_validity             = 60
  access_token_validity         = 60
  refresh_token_validity        = 8
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "hours"
  }
}
