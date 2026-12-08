terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.82" } # 5.82+ for CloudFront VPC origins
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # Recommended: remote state with locking. Create the bucket first, then uncomment.
  # backend "s3" {
  #   bucket       = "blofin-ai-tfstate-<account-id>"
  #   key          = "prod/terraform.tfstate"
  #   region       = "ap-southeast-2"
  #   encrypt      = true
  #   use_lockfile = true
  # }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = var.project, Environment = var.environment, ManagedBy = "terraform", DataClass = "fictional-demo" }
  }
}

# WAF for CloudFront must live in us-east-1
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"
  default_tags {
    tags = { Project = var.project, Environment = var.environment, ManagedBy = "terraform" }
  }
}

data "aws_caller_identity" "me" {}
data "aws_partition" "p" {}
data "aws_availability_zones" "azs" {
  #checkov:skip=CKV_AWS_394:First two available AZs in the region are used; subnets pin them at creation
  state = "available"
}
