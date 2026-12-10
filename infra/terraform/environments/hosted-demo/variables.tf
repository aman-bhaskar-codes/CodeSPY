variable "region" {
  type    = string
  default = "ap-south-1"
}
variable "aws_profile" {
  type        = string
  default     = null
  description = "Leave null: credentials come from AWS_* environment variables (see step1-plan.sh)."
}
variable "name" {
  type    = string
  default = "codespy-demo"
}
variable "alert_email" {
  type        = string
  description = "Receives budget and CloudWatch alarm mail. Confirm both subscription mails."
}
variable "budget_usd" {
  type    = number
  default = 25
}
variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}
variable "cpu_architecture" {
  type        = string
  default     = "ARM64"
  description = "Must match the image: build with --platform linux/arm64 (default) or X86_64."
}
variable "image_tag" {
  type        = string
  default     = "unset"
  description = "Git commit tag of the pushed image (tags are immutable)."
}
variable "api_desired_count" {
  type        = number
  default     = 0
  description = "0 until the image is pushed and the database is migrated; then 1."
}
