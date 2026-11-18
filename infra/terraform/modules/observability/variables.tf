variable "name_prefix" {
  description = "Prefix for every resource name."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the app log groups."
  type        = number
  default     = 30
}

variable "logs_kms_key_arn" {
  description = "CMK for the log groups (its key policy must allow CloudWatch Logs, as the kms module's does). Null uses CloudWatch's default encryption."
  type        = string
  default     = null
}

variable "alarm_email" {
  description = "Address subscribed to alarm notifications (confirm the e-mail AWS sends). Null: subscribe something else to the topic."
  type        = string
  default     = null
}

variable "alb_arn_suffix" {
  description = "Load balancer ARN suffix."
  type        = string
}

variable "ecs_cluster_name" {
  description = "ECS cluster name."
  type        = string
}

variable "lb_services" {
  description = "Load-balanced services (service module `services`): { api = { service_name, target_group_arn_suffix }, web = { ... } }. Must contain api."
  type = map(object({
    service_name            = string
    target_group_arn_suffix = string
  }))
  validation {
    condition     = contains(keys(var.lb_services), "api")
    error_message = "lb_services must contain api."
  }
}

variable "ecs_services" {
  description = "Every ECS service to watch for CPU and memory (service module `service_names`): { api = \"api\", worker = \"worker\", web = \"web\" }."
  type        = map(string)
}

variable "db_instance_identifier" {
  description = "RDS instance identifier."
  type        = string
}

variable "db_max_connections" {
  description = "Connection ceiling the alarm measures against."
  type        = number
  default     = 200
}

variable "cache_replication_group_id" {
  description = "ElastiCache replication group id; nodes are <id>-001, <id>-002, ..."
  type        = string
}

variable "cache_node_count" {
  description = "Nodes in the replication group (cache module num_cache_clusters)."
  type        = number
  default     = 1
}

variable "target_5xx_threshold" {
  description = "5xx responses per 5 minutes (per app, and at the load balancer) that raise an alarm."
  type        = number
  default     = 25
}

variable "api_p95_latency_seconds" {
  description = "api p95 time to first byte that raises an alarm. Listing GitHub repositories and a live server health check can take a few seconds, so keep it generous."
  type        = number
  default     = 30
}

variable "error_log_pattern" {
  description = "CloudWatch Logs JSON filter matching an error line, applied to the worker log group."
  type        = string
  default     = "{ $.level = \"error\" }"
}

variable "error_threshold" {
  description = "Worker error lines per 5 minutes that raise an alarm."
  type        = number
  default     = 5
}

variable "release_log_pattern" {
  description = "CloudWatch Logs JSON filter matching every finished release (deployone/worker.py)."
  type        = string
  default     = "{ $.msg = \"release finished\" }"
}

variable "release_failed_log_pattern" {
  description = "CloudWatch Logs JSON filter matching a failed release."
  type        = string
  default     = "{ ($.msg = \"release finished\") && ($.outcome = \"failed\") }"
}

variable "release_refused_log_pattern" {
  description = "CloudWatch Logs JSON filter matching a production release refused for lack of an executing confirmation."
  type        = string
  default     = "{ ($.msg = \"release finished\") && ($.outcome = \"refused\") }"
}

variable "build_failed_log_pattern" {
  description = "CloudWatch Logs JSON filter matching a failed build."
  type        = string
  default     = "{ ($.msg = \"build finished\") && ($.status = \"failed\") }"
}

variable "release_failure_threshold" {
  description = "Failed releases per 15 minutes that raise an alarm. Apps failing their own health checks are normal now and then, so this is a rate, not zero."
  type        = number
  default     = 5
}

variable "build_failure_threshold" {
  description = "Failed builds per 15 minutes that raise an alarm (broken commits fail builds; a burst means GitHub or the build host is down)."
  type        = number
  default     = 10
}
