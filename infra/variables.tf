variable "project" {
  type    = string
  default = "blofin-ai"
}

variable "environment" {
  type    = string
  default = "prod"
}

variable "region" {
  description = "Sydney keeps all company data in Australia"
  type        = string
  default     = "ap-southeast-2"
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "single_nat_gateway" {
  description = "true = one NAT gateway (cheaper); false = one per AZ (survives an AZ outage)"
  type        = bool
  default     = true
}

variable "image_tag" {
  description = "Container image tag pushed to ECR (immutable tags; use the git SHA)"
  type        = string
}

variable "llm_provider" {
  description = "openai | deepseek | anthropic | ollama"
  type        = string
  default     = "openai"
}

variable "llm_model" {
  type    = string
  default = "gpt-5-mini"
}

variable "app_cpu" {
  type    = number
  default = 2048
}

variable "app_memory" {
  type    = number
  default = 4096
}

variable "app_min_tasks" {
  type    = number
  default = 2
}

variable "app_max_tasks" {
  type    = number
  default = 6
}

variable "redis_node_type" {
  type    = string
  default = "cache.t4g.micro"
}

variable "cognito_domain_prefix" {
  description = "Globally unique prefix for the Cognito hosted sign-in page"
  type        = string
}

variable "allowed_countries" {
  description = "ISO country codes allowed through WAF (staff are in Australia)"
  type        = list(string)
  default     = ["AU"]
}

variable "alarm_email" {
  description = "Security / operations alerts go here"
  type        = string
}

variable "ingest_schedule" {
  description = "EventBridge schedule for re-ingesting documents (empty = run manually)"
  type        = string
  default     = "cron(0 15 * * ? *)" # 01:00 AEST
}

variable "log_retention_days" {
  type    = number
  default = 365
}

variable "cost_profile" {
  description = <<-EOT
    lean       = same architecture, smallest footprint (~USD 5/day): 1 small task, single-node Redis, no interface
                 VPC endpoints (AWS API calls go via NAT, still TLS), easy teardown. For demos and free-credit accounts.
    production = 2-6 tasks, multi-AZ Redis, VPC endpoints, deletion protection.
  EOT
  type        = string
  default     = "production"
  validation {
    condition     = contains(["lean", "production"], var.cost_profile)
    error_message = "cost_profile must be lean or production."
  }
}

variable "monthly_budget_usd" {
  description = "AWS Budgets alert threshold (emails alarm_email at 50%, 80% and 100% of this, and at 100% forecast)"
  type        = number
  default     = 100
}
