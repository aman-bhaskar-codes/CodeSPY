# hosted-demo (one-week demo, USD credits)

## Local configuration review

From this directory, check the example formatting and validate the module using already-installed providers:

```sh
terraform fmt - < terraform.tfvars.example | diff -u terraform.tfvars.example -
terraform validate -no-color
```

The example stages the API at zero tasks and leaves the image tag unset. Keep owner values in the ignored `terraform.tfvars`. Validation does not evaluate AWS account resources or provision infrastructure. The stack also defines a NAT gateway, load balancer, and database, which can incur charges even with zero API tasks. The budget configures alerts. Hosted agent execution still requires separate worker and sandbox configuration.

## Deployment sequence

Local state, region ap-south-1, profile `codespy`. Order, each step after reading `terraform plan`:

1. `terraform apply` (api_desired_count = 0): network, RDS, S3, ECR, secrets, IAM, ALB, CloudFront, alarms, budget.
2. Build and push the image (`--platform linux/arm64`), tag = git commit; set `image_tag`.
3. `terraform apply` again so the task definitions carry the tag.
4. One-off tasks, in order: `hosted_db_setup.py prepare`, `alembic upgrade head`, `hosted_db_setup.py grant`.
5. Set `api_desired_count = 1`, apply.
6. Upload the front end build to the web bucket and invalidate CloudFront.
7. Put the GitHub App id and secret into the two Secrets Manager entries, restart the service.

Tear down after the week: `terraform destroy`, then delete this directory's state files.
