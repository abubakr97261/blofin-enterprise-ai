output "app_url" {
  value = "https://${aws_cloudfront_distribution.app.domain_name}"
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "source_bucket" {
  description = "Upload documents/ and structured/ here, then run the ingestion task"
  value       = aws_s3_bucket.b["source"].bucket
}

output "index_bucket" {
  value = aws_s3_bucket.b["index"].bucket
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.staff.id
}

output "cognito_login_domain" {
  value = "https://${aws_cognito_user_pool_domain.staff.domain}.auth.${var.region}.amazoncognito.com"
}

output "llm_api_key_secret" {
  description = "Put your LLM provider key here (never in Terraform)"
  value       = aws_secretsmanager_secret.llm_api_key.name
}

output "run_ingestion_command" {
  description = "One line, so it works in PowerShell and in bash"
  value       = "aws ecs run-task --cluster ${aws_ecs_cluster.main.name} --launch-type FARGATE --task-definition ${aws_ecs_task_definition.ingest.family} --network-configuration \"awsvpcConfiguration={subnets=[${join(",", aws_subnet.private[*].id)}],securityGroups=[${aws_security_group.app.id}],assignPublicIp=DISABLED}\""
}
