# ─────────────────────────────────────────────────────────────────────────────
# aws-dev: a full, cheaper copy of production. Two AZs, single NAT, single-AZ
# database, one cache node, one worker, one build host, no deletion protection, small
# autoscaling ceilings.
#
# Sealing uses this environment's KMS key (KEY_MODE=kms, KMS_KEY_ID=module.kms.alias_name):
# every environment secret, SSH key, GitHub token and the agent signing key is sealed with
# it, bound to an encryption context, exactly as the local Floci overlay does. Built images
# go to ECR under apps_repository_prefix; servers pull them with a short-lived token.
#
# Validate-only in this repository (nothing is ever applied to a real account by
# the project itself); everything needed to deploy is here:
#   cp terraform.tfvars.example terraform.tfvars   # then edit
#   terraform init && terraform apply -target=module.ecr   # push images, then:
#   terraform apply
# ─────────────────────────────────────────────────────────────────────────────

module "kms" {
  source                  = "../../modules/kms"
  name_prefix             = var.name_prefix
  deletion_window_in_days = 7
}

module "network" {
  source                     = "../../modules/network"
  name_prefix                = var.name_prefix
  az_count                   = 2
  single_nat_gateway         = true
  enable_interface_endpoints = false
  logs_kms_key_arn           = module.kms.key_arn
  flow_log_retention_days    = 14
}

module "database" {
  source                = "../../modules/database"
  name_prefix           = var.name_prefix
  vpc_id                = module.network.vpc_id
  subnet_ids            = module.network.private_subnet_ids
  kms_key_arn           = module.kms.key_arn
  instance_class        = var.db_instance_class
  allocated_storage     = 20
  max_allocated_storage = 100
  multi_az              = false
  backup_retention_days = 3
  deletion_protection   = false
  skip_final_snapshot   = true
}

module "cache" {
  source                  = "../../modules/cache"
  name_prefix             = var.name_prefix
  vpc_id                  = module.network.vpc_id
  subnet_ids              = module.network.private_subnet_ids
  kms_key_arn             = module.kms.key_arn
  logs_kms_key_arn        = module.kms.key_arn
  node_type               = var.cache_node_type
  num_cache_clusters      = 1
  recovery_window_in_days = 0
  log_retention_days      = 14
  apply_immediately       = true
}

module "storage" {
  source        = "../../modules/storage"
  name_prefix   = var.name_prefix
  kms_key_arn   = module.kms.key_arn
  force_destroy = true
  cors_origins  = [local.url]
}

module "secrets" {
  source                  = "../../modules/secrets"
  name_prefix             = var.name_prefix
  kms_key_arn             = module.kms.key_arn
  recovery_window_in_days = 0
  include_connection_urls = true
  database_url            = module.database.connection_url
  redis_url               = module.cache.connection_url
}

module "builder" {
  source                  = "../../modules/builder"
  name_prefix             = var.name_prefix
  region                  = var.region
  vpc_id                  = module.network.vpc_id
  subnet_id               = module.network.private_subnet_ids[0]
  kms_key_arn             = module.kms.key_arn
  instance_type           = var.builder_instance_type
  ami_id                  = var.builder_ami_id
  volume_size_gib         = 60
  recovery_window_in_days = 0
}

module "ecr" {
  source       = "../../modules/ecr"
  name_prefix  = var.name_prefix
  kms_key_arn  = module.kms.key_arn
  force_delete = true
}

data "aws_caller_identity" "current" {}

locals {
  url      = "https://${var.hostname}"
  registry = "${data.aws_caller_identity.current.account_id}.dkr.ecr.${var.region}.amazonaws.com"

  # Everything the api, worker and migrate read that is not a secret (core/config.py
  # Settings field names, uppercased: pydantic-settings is case-insensitive). Secrets
  # (SESSION_SECRET, DATABASE_URL, REDIS_URL) come from module.secrets; PUBLIC_URL and
  # OBJECTS_BUCKET from module.service.
  api_environment = merge({
    ENVIRONMENT     = "production"
    DEPLOYONE_CLOUD = "aws"
    LOG_LEVEL       = "INFO"
    AWS_REGION      = var.region
    KEY_MODE        = "kms"
    KMS_KEY_ID      = module.kms.alias_name
    STORAGE         = "s3"
    CORS_ORIGINS    = local.url
    COOKIE_SECURE   = "true"
    # The isolated build host (mutual TLS; the client PEMs arrive as secrets).
    BUILDER_DOCKER_HOST = module.builder.docker_host
    BUILDER_TLS         = "true"
    BUILDER_CERT_DIR    = "/tmp/work/builder-certs"
    REGISTRY_HOST       = "${local.registry}/${var.apps_repository_prefix}"
    REGISTRY_AUTH       = "ecr"
    ACME_DIRECTORY_URL  = var.acme_directory_url
    ACME_EMAIL          = var.acme_email
    # Trust X-Forwarded-For only from inside the VPC (the load balancer).
    FORWARDED_ALLOW_IPS = module.network.vpc_cidr_block
    # Build workspaces (git clones) live here: the writable /tmp volume, backed by the
    # worker's ephemeral storage.
    WORK_DIR = "/tmp/work"
    # One uvicorn process per task (exact /metrics); scale with tasks. Pool sized so
    # (api_max_count + gateway_max_count + worker_count + migrate) x (pool + overflow)
    # stays under db_max_connections.
    DB_POOL_SIZE    = "5"
    DB_MAX_OVERFLOW = "5"
  }, var.api_extra_environment)
}

module "service" {
  source             = "../../modules/service"
  name_prefix        = var.name_prefix
  vpc_id             = module.network.vpc_id
  public_subnet_ids  = module.network.public_subnet_ids
  private_subnet_ids = module.network.private_subnet_ids
  hostname           = var.hostname
  agents_hostname    = var.agents_hostname
  certificate_arn    = var.certificate_arn
  route53_zone_id    = var.route53_zone_id

  api_image = "${module.ecr.repository_urls["api"]}:${var.image_tag}"
  web_image = "${module.ecr.repository_urls["web"]}:${var.image_tag}"

  environment    = local.api_environment
  secrets        = module.secrets.ecs_secrets
  worker_secrets = module.builder.ecs_secrets

  builder_security_group_id = module.builder.security_group_id
  builder_port              = module.builder.port
  apps_repository_prefix    = var.apps_repository_prefix
  server_ssh_cidrs          = var.server_ssh_cidrs

  kms_key_arn             = module.kms.key_arn
  objects_bucket_arn      = module.storage.bucket_arn
  objects_bucket_name     = module.storage.bucket_name
  db_security_group_id    = module.database.security_group_id
  db_port                 = module.database.port
  cache_security_group_id = module.cache.security_group_id
  log_group_names         = module.observability.log_group_names
  logs_kms_key_arn        = module.kms.key_arn

  api_cpu       = 512
  api_memory    = 1024
  api_min_count = 1
  api_max_count = 2
  web_min_count = 1
  web_max_count = 2
  worker_count  = 1

  deletion_protection    = false
  enable_waf             = true
  waf_log_retention_days = 14
  metrics_allowed_cidrs  = var.metrics_allowed_cidrs
}

module "observability" {
  source             = "../../modules/observability"
  name_prefix        = var.name_prefix
  log_retention_days = 14
  logs_kms_key_arn   = module.kms.key_arn
  alarm_email        = var.alarm_email

  alb_arn_suffix   = module.service.alb_arn_suffix
  ecs_cluster_name = module.service.cluster_name
  lb_services      = module.service.services
  ecs_services     = module.service.service_names

  db_instance_identifier     = module.database.instance_identifier
  db_max_connections         = 100
  cache_replication_group_id = module.cache.replication_group_id
  cache_node_count           = 1
  release_failure_threshold  = var.release_failure_threshold
  build_failure_threshold    = var.build_failure_threshold
}
