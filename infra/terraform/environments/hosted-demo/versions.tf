# One-week demo environment. Local state on purpose: `terraform destroy` removes everything,
# and there is no state bucket to forget. State holds generated passwords: keep it out of git
# (*.tfstate* is ignored) and delete the directory's state after destroy.
terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.80" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile
  default_tags {
    tags = {
      project = "codespy"
      env     = "demo"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" { state = "available" }
