# hosted-demo (one-week demo, USD credits)

Local state, region ap-south-1, profile `codespy`. Order, each step after reading `terraform plan`:

1. `terraform apply` (api_desired_count = 0): network, RDS, S3, ECR, secrets, IAM, ALB, CloudFront, alarms, budget.
2. Build and push the image (`--platform linux/arm64`), tag = git commit; set `image_tag`.
3. `terraform apply` again so the task definitions carry the tag.
4. One-off tasks, in order: `hosted_db_setup.py prepare`, `alembic upgrade head`, `hosted_db_setup.py grant`.
5. Set `api_desired_count = 1`, apply.
6. Upload the front end build to the web bucket and invalidate CloudFront.
7. Put the GitHub App id and secret into the two Secrets Manager entries, restart the service.

Tear down after the week: `terraform destroy`, then delete this directory's state files.
