resource "aws_cloudwatch_log_group" "api" {
  name              = "/ecs/codespy-api"
  retention_in_days = 30
}

resource "aws_ecs_cluster" "main" {
  name = var.name
}

locals {
  image  = "${aws_ecr_repository.api.repository_url}:${var.image_tag}"
  origin = "https://${aws_cloudfront_distribution.main.domain_name}"
  logs = {
    logDriver = "awslogs"
    options = {
      awslogs-group  = aws_cloudwatch_log_group.api.name
      awslogs-region = var.region
    }
  }
  # Same check as the image's HEALTHCHECK: the app accepts only the Host of its own origin.
  health_cmd = "import os,urllib.request as u,urllib.parse as p; r=u.Request('http://127.0.0.1:8000/health/live', headers={'Host': p.urlsplit(os.environ['CODESPY_ORIGIN']).hostname}); u.urlopen(r)"
}

resource "aws_ecs_task_definition" "api" {
  family                   = "codespy-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  container_definitions = jsonencode([{
    name         = "codespy-api"
    image        = local.image
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp" }]
    environment = [
      { name = "CODESPY_ORIGIN", value = local.origin },
      { name = "AWS_REGION", value = var.region },
      { name = "CODESPY_BUCKET", value = aws_s3_bucket.data.bucket },
      { name = "CODESPY_LOG_LEVEL", value = "INFO" },
    ]
    secrets = [
      { name = "CODESPY_DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
      { name = "CODESPY_GITHUB_CLIENT_ID", valueFrom = aws_secretsmanager_secret.github_client_id.arn },
      { name = "CODESPY_GITHUB_CLIENT_SECRET", valueFrom = aws_secretsmanager_secret.github_client_secret.arn },
      { name = "CODESPY_GRANT_KEY", valueFrom = aws_secretsmanager_secret.grant_key.arn },
    ]
    healthCheck      = { command = ["CMD", "python", "-c", local.health_cmd], interval = 30, timeout = 5, retries = 3, startPeriod = 30 }
    logConfiguration = merge(local.logs, { options = merge(local.logs.options, { awslogs-stream-prefix = "api" }) })
  }])
}

# One-off tasks (run-task with a command override): alembic migration (default command),
# `python scripts/hosted_db_setup.py prepare` and `... grant`.
resource "aws_ecs_task_definition" "ops" {
  family                   = "codespy-ops"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  container_definitions = jsonencode([{
    name      = "ops"
    image     = local.image
    essential = true
    command   = ["alembic", "-c", "/srv/alembic.ini", "upgrade", "head"]
    environment = [
      { name = "DB_HOST", value = local.db_host },
      { name = "CODESPY_ALLOW_REMOTE_MIGRATION", value = "hosted-demo-one-off" },
    ]
    secrets = [
      { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.migration_url.arn },
      { name = "DATABASE_MIGRATION_URL", valueFrom = aws_secretsmanager_secret.migration_url.arn },
      { name = "DB_ADMIN_PASSWORD", valueFrom = "${aws_db_instance.main.master_user_secret[0].secret_arn}:password::" },
      { name = "DB_MIGRATION_PASSWORD", valueFrom = "${aws_secretsmanager_secret.db_passwords.arn}:migration::" },
      { name = "DB_API_PASSWORD", valueFrom = "${aws_secretsmanager_secret.db_passwords.arn}:api::" },
      { name = "DB_BROKER_PASSWORD", valueFrom = "${aws_secretsmanager_secret.db_passwords.arn}:broker::" },
    ]
    logConfiguration = merge(local.logs, { options = merge(local.logs.options, { awslogs-stream-prefix = "ops" }) })
  }])
}

resource "aws_lb" "api" {
  name               = var.name
  load_balancer_type = "application"
  subnets            = aws_subnet.public[*].id
  security_groups    = [aws_security_group.alb.id]
  idle_timeout       = 60
}

resource "aws_lb_target_group" "api" {
  name        = "${var.name}-api"
  port        = 8000
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"
  # The ALB cannot send a custom Host header, and the app answers 400 to any Host but its origin.
  # A 4xx therefore proves the process is up; the strict check is the ECS container health check.
  health_check {
    path                = "/health/live"
    matcher             = "200-499"
    interval            = 30
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
  deregistration_delay = 30
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.api.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "text/plain"
      message_body = "forbidden"
      status_code  = "403"
    }
  }
}

# Only requests carrying CloudFront's secret header reach the API.
resource "aws_lb_listener_rule" "from_cloudfront" {
  listener_arn = aws_lb_listener.http.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
  condition {
    http_header {
      http_header_name = "X-Origin-Verify"
      values           = [random_password.origin_verify.result]
    }
  }
}

resource "aws_ecs_service" "api" {
  name                              = "codespy-api"
  cluster                           = aws_ecs_cluster.main.id
  task_definition                   = aws_ecs_task_definition.api.arn
  desired_count                     = var.api_desired_count
  launch_type                       = "FARGATE"
  health_check_grace_period_seconds = 90
  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "codespy-api"
    container_port   = 8000
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  depends_on = [aws_lb_listener_rule.from_cloudfront]
}
