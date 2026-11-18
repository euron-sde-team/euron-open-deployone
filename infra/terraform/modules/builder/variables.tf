variable "name_prefix" {
  description = "Prefix for every resource name."
  type        = string
}

variable "region" {
  description = "AWS region (the instance reads its TLS secret from it at boot)."
  type        = string
}

variable "vpc_id" {
  description = "VPC of the build host."
  type        = string
}

variable "subnet_id" {
  description = "Private subnet of the build host (no public IP; egress through NAT)."
  type        = string
}

variable "kms_key_arn" {
  description = "CMK that encrypts the root volume and the TLS secrets."
  type        = string
}

variable "instance_type" {
  description = "Instance type. Builds are CPU and disk bound; a burstable type suits a small team."
  type        = string
  default     = "t4g.large"
}

variable "architecture" {
  description = "AMI architecture: arm64 (Graviton, matching t4g/c7g) or x86_64."
  type        = string
  default     = "arm64"
  validation {
    condition     = contains(["arm64", "x86_64"], var.architecture)
    error_message = "architecture must be arm64 or x86_64."
  }
}

variable "ami_id" {
  description = "AMI to boot. Null: the latest Amazon Linux 2023 for the architecture (from SSM)."
  type        = string
  default     = null
}

variable "volume_size_gib" {
  description = "Root volume size: build cache and base images live here."
  type        = number
  default     = 100
}

variable "port" {
  description = "Docker Engine port (mutual TLS)."
  type        = number
  default     = 2376
}

variable "prune_hours" {
  description = "Build cache and images older than this are pruned hourly."
  type        = number
  default     = 168
}

variable "certificate_validity_hours" {
  description = "Validity of the generated CA, server and client certificates."
  type        = number
  default     = 17520
}

variable "recovery_window_in_days" {
  description = "Secrets Manager recovery window for the TLS secrets (0 deletes at once)."
  type        = number
  default     = 7
}
