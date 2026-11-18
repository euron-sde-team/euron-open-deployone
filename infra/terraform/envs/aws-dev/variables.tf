variable "region" {
  description = "AWS region."
  type        = string
}

variable "environment" {
  description = "Environment tag."
  type        = string
  default     = "dev"
}

variable "extra_tags" {
  description = "Tags added to every resource."
  type        = map(string)
  default     = {}
}

variable "name_prefix" {
  description = "Prefix for every resource name (at most 24 characters); the objects bucket name derives from it, so make it globally unique (e.g. \"acme-deployone-dev\")."
  type        = string
}

variable "hostname" {
  description = "Public host name of the dashboard and API, e.g. deployone-dev.example.com."
  type        = string
}

variable "certificate_arn" {
  description = "ACM certificate in the same region covering hostname."
  type        = string
}

variable "route53_zone_id" {
  description = "Hosted zone for the alias record. Null: CNAME hostname to load_balancer_dns_name yourself."
  type        = string
  default     = null
}

variable "image_tag" {
  description = "Image tag to deploy (the git commit or a release)."
  type        = string
}

variable "alarm_email" {
  description = "Alarm notification address."
  type        = string
  default     = null
}

variable "api_extra_environment" {
  description = "Extra api, worker and migrate environment (see docs/guides/configuration.md). Never secrets."
  type        = map(string)
  default     = {}
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.small"
}

variable "cache_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.micro"
}

variable "release_failure_threshold" {
  description = "Failed releases per 15 minutes that raise an alarm."
  type        = number
  default     = 3
}

variable "build_failure_threshold" {
  description = "Failed builds per 15 minutes that raise an alarm (a broken main branch shows here first)."
  type        = number
  default     = 5
}

variable "metrics_allowed_cidrs" {
  description = "Source CIDRs allowed to scrape the api's /metrics through the load balancer."
  type        = list(string)
  default     = []
}

variable "agents_hostname" {
  description = "Host name agents on your servers use to reach the agent gateway (same load balancer and certificate as hostname), e.g. agents.deployone-dev.example.com."
  type        = string
}

variable "server_ssh_cidrs" {
  description = "Networks of the servers you register: the worker reaches them over SSH (port 22) for first-time setup. Default: anywhere; restrict it to your servers."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "apps_repository_prefix" {
  description = "ECR prefix for built application images (<prefix>/<org>/<project>)."
  type        = string
  default     = "deployone-apps"
}

variable "builder_instance_type" {
  description = "Build host instance type (Graviton by default)."
  type        = string
  default     = "t4g.large"
}

variable "builder_ami_id" {
  description = "Build host AMI. Null: the latest Amazon Linux 2023 for the instance architecture."
  type        = string
  default     = null
}

variable "acme_directory_url" {
  description = "ACME directory the proxy on each server issues certificates from. Let's Encrypt staging is a safer first run."
  type        = string
  default     = "https://acme-v02.api.letsencrypt.org/directory"
}

variable "acme_email" {
  description = "Contact address registered with the ACME CA (expiry notices)."
  type        = string
}
