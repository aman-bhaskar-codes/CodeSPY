# Generated values live in Terraform state (local, ignored by git) and in Secrets Manager.
# Nothing here is printed; outputs are not marked with secrets.
resource "random_password" "db" {
  for_each = toset(["migration", "api", "broker"])
  length   = 32
  special  = false
}

resource "random_id" "grant_key" {
  byte_length = 32
}

resource "random_password" "origin_verify" {
  length  = 40
  special = false
}

locals {
  db_host = aws_db_instance.main.address
  api_url = "postgresql+asyncpg://p2_api:${random_password.db["api"].result}@${local.db_host}:5432/codespy"
  mig_url = "postgresql+psycopg://p2_migration:${random_password.db["migration"].result}@${local.db_host}:5432/codespy"
}

resource "aws_secretsmanager_secret" "database_url" {
  name                    = "codespy/demo/database-url"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "database_url" {
  secret_id     = aws_secretsmanager_secret.database_url.id
  secret_string = local.api_url
}

resource "aws_secretsmanager_secret" "migration_url" {
  name                    = "codespy/demo/migration-url"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "migration_url" {
  secret_id     = aws_secretsmanager_secret.migration_url.id
  secret_string = local.mig_url
}

resource "aws_secretsmanager_secret" "db_passwords" {
  name                    = "codespy/demo/db-passwords"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "db_passwords" {
  secret_id = aws_secretsmanager_secret.db_passwords.id
  secret_string = jsonencode({
    migration = random_password.db["migration"].result
    api       = random_password.db["api"].result
    broker    = random_password.db["broker"].result
  })
}

resource "aws_secretsmanager_secret" "grant_key" {
  name                    = "codespy/demo/grant-key"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "grant_key" {
  secret_id     = aws_secretsmanager_secret.grant_key.id
  secret_string = random_id.grant_key.b64_std
}

# The owner replaces these two values in the console after creating the GitHub App.
resource "aws_secretsmanager_secret" "github_client_id" {
  name                    = "codespy/demo/github-client-id"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "github_client_id" {
  secret_id     = aws_secretsmanager_secret.github_client_id.id
  secret_string = "REPLACE_ME"
  lifecycle { ignore_changes = [secret_string] }
}

resource "aws_secretsmanager_secret" "github_client_secret" {
  name                    = "codespy/demo/github-client-secret"
  recovery_window_in_days = 0
}
resource "aws_secretsmanager_secret_version" "github_client_secret" {
  secret_id     = aws_secretsmanager_secret.github_client_secret.id
  secret_string = "REPLACE_ME"
  lifecycle { ignore_changes = [secret_string] }
}
