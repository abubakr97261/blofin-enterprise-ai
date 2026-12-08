# ------------------------------------------------------------------ IAM roles (least privilege)
locals {
  llm_env = { openai = "OPENAI_API_KEY", deepseek = "DEEPSEEK_API_KEY", anthropic = "ANTHROPIC_API_KEY", ollama = "OLLAMA_API_KEY" }
  image   = "${aws_ecr_repository.app.repository_url}:${var.image_tag}"
  ecs_assume = jsonencode({
    Version = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ecs-tasks.amazonaws.com" }, Action = "sts:AssumeRole",
    Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.me.account_id } } }]
  })
  platform_via = { StringEquals = { "kms:ViaService" = ["s3.${var.region}.amazonaws.com", "secretsmanager.${var.region}.amazonaws.com"] } }
}

# Execution role: used by ECS itself to pull the image, write logs and inject secrets
resource "aws_iam_role" "execution" {
  name               = "${local.name}-ecs-execution"
  assume_role_policy = local.ecs_assume
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:${data.aws_partition.p.partition}:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "execution_secrets" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue",
      Resource = [aws_secretsmanager_secret.llm_api_key.arn, aws_secretsmanager_secret.redis_url.arn] },
      { Effect = "Allow", Action = "kms:Decrypt", Resource = aws_kms_key.platform.arn, Condition = local.platform_via }
    ]
  })
}

# App task role: read ciphertext index, decrypt (scope keys grant this in their key policies), read grant key
resource "aws_iam_role" "app_task" {
  name               = "${local.name}-app-task"
  assume_role_policy = local.ecs_assume
}

resource "aws_iam_role_policy" "app_task" {
  role = aws_iam_role.app_task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.b["index"].arn },
      { Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.b["index"].arn}/*" },
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = aws_secretsmanager_secret.grant_key.arn },
      { Effect = "Allow", Action = "kms:Decrypt", Resource = aws_kms_key.platform.arn, Condition = local.platform_via }
    ]
  })
}

# Ingestion task role: read plaintext source, write ciphertext index. Scope keys allow it GenerateDataKey only.
resource "aws_iam_role" "ingest_task" {
  name               = "${local.name}-ingest-task"
  assume_role_policy = local.ecs_assume
}

resource "aws_iam_role_policy" "ingest_task" {
  role = aws_iam_role.ingest_task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = [aws_s3_bucket.b["source"].arn, aws_s3_bucket.b["index"].arn] },
      { Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.b["source"].arn}/*" },
      { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.b["index"].arn}/*" },
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue",
      Resource = [aws_secretsmanager_secret.grant_key.arn, aws_secretsmanager_secret.redis_url.arn] },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = aws_kms_key.platform.arn,
      Condition = local.platform_via }
    ]
  })
}

# ------------------------------------------------------------------ logs
resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${local.name}/app"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.platform.arn
}

resource "aws_cloudwatch_log_group" "ingest" {
  name              = "/ecs/${local.name}/ingest"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.platform.arn
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/vpc/${local.name}/flow"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.platform.arn
}

# ------------------------------------------------------------------ ECS
resource "aws_ecs_cluster" "main" {
  #checkov:skip=CKV_AWS_65:Enabled in the production profile; off only in cost_profile=lean (demo)
  name = local.name
  setting {
    name  = "containerInsights"
    value = local.lean ? "disabled" : "enhanced"
  }
}

locals {
  common_env = [
    { name = "AWS_REGION", value = var.region },
    { name = "BLOFIN_KEY_PROVIDER", value = "kms" },
    { name = "BLOFIN_GRANT_KEY_SECRET", value = aws_secretsmanager_secret.grant_key.name },
    { name = "BLOFIN_INDEX_BUCKET", value = aws_s3_bucket.b["index"].bucket },
  ]
  container_security = {
    user                   = "10001"
    readonlyRootFilesystem = false # app writes the pulled index to /app/data at start-up
    linuxParameters        = { initProcessEnabled = true, capabilities = { add = [], drop = ["ALL"] } }
    # AWS returns these as empty lists; stating them avoids a perpetual "forces replacement" diff
    mountPoints    = []
    volumesFrom    = []
    systemControls = []
  }
}

resource "aws_ecs_task_definition" "app" {
  family                   = "${local.name}-app"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.lean ? 1024 : var.app_cpu
  memory                   = local.lean ? 3072 : var.app_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.app_task.arn
  runtime_platform {
    cpu_architecture        = "X86_64"
    operating_system_family = "LINUX"
  }
  container_definitions = jsonencode([merge(local.container_security, {
    name         = "app"
    image        = local.image
    essential    = true
    portMappings = [{ containerPort = 8000, hostPort = 8000, protocol = "tcp" }]
    environment = concat(local.common_env, [
      { name = "BLOFIN_AUTH_MODE", value = "cognito" },
      { name = "BLOFIN_DEMO_LOGIN", value = "0" },
      { name = "BLOFIN_COGNITO_ISSUER", value = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.staff.id}" },
      { name = "BLOFIN_COGNITO_CLIENT_ID", value = aws_cognito_user_pool_client.web.id },
      { name = "BLOFIN_COGNITO_DOMAIN", value = "${aws_cognito_user_pool_domain.staff.domain}.auth.${var.region}.amazoncognito.com" },
      { name = "BLOFIN_PUBLIC_URL", value = "https://${aws_cloudfront_distribution.app.domain_name}" },
      { name = "BLOFIN_LLM_PROVIDER", value = var.llm_provider },
      { name = "BLOFIN_LLM_MODEL", value = var.llm_model },
      { name = "BLOFIN_LOG_STDOUT", value = "1" },
    ])
    secrets = [
      { name = local.llm_env[var.llm_provider], valueFrom = aws_secretsmanager_secret.llm_api_key.arn },
      { name = "BLOFIN_REDIS_URL", valueFrom = aws_secretsmanager_secret.redis_url.arn },
    ]
    logConfiguration = { logDriver = "awslogs", options = {
    awslogs-group = aws_cloudwatch_log_group.app.name, awslogs-region = var.region, awslogs-stream-prefix = "app" } }
  })])
}

resource "aws_ecs_task_definition" "ingest" {
  family                   = "${local.name}-ingest"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.lean ? 1024 : 2048
  memory                   = local.lean ? 3072 : 4096
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.ingest_task.arn
  container_definitions = jsonencode([merge(local.container_security, {
    name         = "ingest"
    image        = local.image
    essential    = true
    command      = ["python", "-m", "deploy.ingest_job"]
    portMappings = []
    environment  = concat(local.common_env, [{ name = "BLOFIN_SOURCE_BUCKET", value = aws_s3_bucket.b["source"].bucket }])
    secrets      = [{ name = "BLOFIN_REDIS_URL", valueFrom = aws_secretsmanager_secret.redis_url.arn }]
    logConfiguration = { logDriver = "awslogs", options = {
    awslogs-group = aws_cloudwatch_log_group.ingest.name, awslogs-region = var.region, awslogs-stream-prefix = "ingest" } }
  })])
}

# ------------------------------------------------------------------ internal ALB
resource "aws_lb" "app" {
  #checkov:skip=CKV_AWS_150:Deletion protection on in production; off in cost_profile=lean so demos can be torn down
  #checkov:skip=CKV2_AWS_20:Internal ALB reached only via CloudFront VPC origin; viewer HTTPS terminates at CloudFront
  #checkov:skip=CKV_AWS_91:Requests are logged by WAF logs and the app audit log; ALB logs need an SSE-S3 bucket
  name                       = "${local.name}-alb"
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = aws_subnet.private[*].id
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  desync_mitigation_mode     = "strictest"
  enable_deletion_protection = !local.lean
}

resource "aws_lb_target_group" "app" {
  #checkov:skip=CKV_AWS_378:ALB to task hop is inside private subnets, restricted by security groups
  name                 = "${local.name}-app"
  port                 = 8000
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.main.id
  deregistration_delay = 30
  health_check {
    path                = "/health"
    matcher             = "200"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 15
  }
}

resource "aws_lb_listener" "http" {
  #checkov:skip=CKV_AWS_2:Private hop CloudFront VPC origin -> internal ALB; add an ACM cert + HTTPS listener with a custom domain
  #checkov:skip=CKV_AWS_103:No TLS on this private listener (see CKV_AWS_2)
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP" # private hop inside AWS: CloudFront VPC origin -> internal ALB
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_ecs_service" "app" {
  name                               = "${local.name}-app"
  cluster                            = aws_ecs_cluster.main.id
  task_definition                    = aws_ecs_task_definition.app.arn
  desired_count                      = local.lean ? 1 : var.app_min_tasks
  launch_type                        = "FARGATE"
  enable_execute_command             = false # no shell access into production containers
  health_check_grace_period_seconds  = 120
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "app"
    container_port   = 8000
  }
  lifecycle { ignore_changes = [desired_count] } # managed by auto scaling
  depends_on = [aws_lb_listener.http]
}

resource "aws_appautoscaling_target" "app" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.app.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = local.lean ? 1 : var.app_min_tasks
  max_capacity       = local.lean ? 1 : var.app_max_tasks
}

resource "aws_appautoscaling_policy" "cpu" {
  name               = "${local.name}-cpu"
  service_namespace  = aws_appautoscaling_target.app.service_namespace
  resource_id        = aws_appautoscaling_target.app.resource_id
  scalable_dimension = aws_appautoscaling_target.app.scalable_dimension
  policy_type        = "TargetTrackingScaling"
  target_tracking_scaling_policy_configuration {
    target_value = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}

# ------------------------------------------------------------------ scheduled re-ingestion
resource "aws_iam_role" "scheduler" {
  count = var.ingest_schedule == "" ? 0 : 1
  name  = "${local.name}-ingest-scheduler"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  count = var.ingest_schedule == "" ? 0 : 1
  role  = aws_iam_role.scheduler[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecs:RunTask", Resource = aws_ecs_task_definition.ingest.arn_without_revision },
      { Effect = "Allow", Action = "iam:PassRole", Resource = [aws_iam_role.execution.arn, aws_iam_role.ingest_task.arn] }
    ]
  })
}

resource "aws_scheduler_schedule" "ingest" {
  #checkov:skip=CKV_AWS_297:Schedule holds no sensitive input (task definition ARN and subnet ids only)
  count                        = var.ingest_schedule == "" ? 0 : 1
  name                         = "${local.name}-ingest"
  schedule_expression          = var.ingest_schedule
  schedule_expression_timezone = "UTC"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_ecs_cluster.main.arn
    role_arn = aws_iam_role.scheduler[0].arn
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.ingest.arn_without_revision
      launch_type         = "FARGATE"
      network_configuration {
        subnets          = aws_subnet.private[*].id
        security_groups  = [aws_security_group.app.id]
        assign_public_ip = false
      }
    }
  }
}
