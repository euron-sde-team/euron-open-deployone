output "security_group_id" {
  description = "The build host's security group (the service module adds the worker's ingress)."
  value       = aws_security_group.this.id
}

output "docker_host" {
  description = "BUILDER_DOCKER_HOST for the worker."
  value       = "tcp://${local.builder_name}:${var.port}"
}

output "port" {
  description = "The Docker Engine port."
  value       = var.port
}

output "client_secret_arn" {
  description = "Secrets Manager secret holding the worker's client TLS (BUILDER_CA_PEM, BUILDER_CERT_PEM, BUILDER_KEY_PEM)."
  value       = aws_secretsmanager_secret.client.arn
}

output "ecs_secrets" {
  description = "ECS secret references injecting the client TLS into the worker."
  value       = [for k in ["BUILDER_CA_PEM", "BUILDER_CERT_PEM", "BUILDER_KEY_PEM"] : { name = k, valueFrom = "${aws_secretsmanager_secret.client.arn}:${k}::" }]
}

output "instance_id" {
  description = "The build host instance (reach it with SSM Session Manager)."
  value       = aws_instance.this.id
}
