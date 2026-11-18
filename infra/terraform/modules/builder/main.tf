# The isolated build host: one EC2 instance in a private subnet running a Docker Engine
# that only the worker can reach, on 2376 with mutual TLS. Builds never run on the
# control plane's own tasks (Fargate has no Docker daemon, and a build must not share a
# kernel or a network with the control plane).
#
#   - TLS: a private CA, a server certificate for the engine and a client certificate for
#     the worker, generated here (keys live in the Terraform state: keep the state in an
#     encrypted, access-controlled backend, as the env backend examples do). The engine's
#     half is read by the instance at boot from Secrets Manager; the client half is
#     injected into the worker task as BUILDER_CA_PEM, BUILDER_CERT_PEM, BUILDER_KEY_PEM.
#   - Network: no public IP; ingress only from the worker's security group (rule created
#     by the service module); egress HTTPS only (base images from public registries, pushes
#     to ECR).
#   - Instance: IMDSv2 only, encrypted root volume, detailed monitoring, SSM for operators
#     (no SSH key, no inbound SSH).
data "aws_partition" "current" {}

data "aws_ssm_parameter" "ami" {
  count = var.ami_id == null ? 1 : 0
  name  = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-${var.architecture}"
}

locals {
  ami_id = var.ami_id != null ? var.ami_id : data.aws_ssm_parameter.ami[0].value
}

# ─── TLS ─────────────────────────────────────────────────────────────────────

resource "tls_private_key" "ca" {
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "tls_self_signed_cert" "ca" {
  private_key_pem       = tls_private_key.ca.private_key_pem
  is_ca_certificate     = true
  validity_period_hours = var.certificate_validity_hours
  allowed_uses          = ["cert_signing", "crl_signing"]
  subject {
    common_name  = "${var.name_prefix} build CA"
    organization = "Euron Open DeployOne"
  }
}

resource "tls_private_key" "server" {
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "tls_cert_request" "server" {
  private_key_pem = tls_private_key.server.private_key_pem
  dns_names       = [local.builder_name]
  subject {
    common_name = local.builder_name
  }
}

resource "tls_locally_signed_cert" "server" {
  cert_request_pem      = tls_cert_request.server.cert_request_pem
  ca_private_key_pem    = tls_private_key.ca.private_key_pem
  ca_cert_pem           = tls_self_signed_cert.ca.cert_pem
  validity_period_hours = var.certificate_validity_hours
  allowed_uses          = ["digital_signature", "key_encipherment", "server_auth"]
}

resource "tls_private_key" "client" {
  algorithm   = "ECDSA"
  ecdsa_curve = "P256"
}

resource "tls_cert_request" "client" {
  private_key_pem = tls_private_key.client.private_key_pem
  subject {
    common_name = "${var.name_prefix}-worker"
  }
}

resource "tls_locally_signed_cert" "client" {
  cert_request_pem      = tls_cert_request.client.cert_request_pem
  ca_private_key_pem    = tls_private_key.ca.private_key_pem
  ca_cert_pem           = tls_self_signed_cert.ca.cert_pem
  validity_period_hours = var.certificate_validity_hours
  allowed_uses          = ["digital_signature", "client_auth"]
}

resource "aws_secretsmanager_secret" "server" {
  #checkov:skip=CKV2_AWS_57:A TLS key pair, rotated by re-applying the module (new certificates) and replacing the instance, not by a Lambda.
  name                    = "${var.name_prefix}/builder-server-tls"
  description             = "Build host Docker Engine TLS (CA, server certificate and key)"
  kms_key_id              = var.kms_key_arn
  recovery_window_in_days = var.recovery_window_in_days
}

resource "aws_secretsmanager_secret_version" "server" {
  secret_id = aws_secretsmanager_secret.server.id
  secret_string = jsonencode({
    ca   = tls_self_signed_cert.ca.cert_pem
    cert = tls_locally_signed_cert.server.cert_pem
    key  = tls_private_key.server.private_key_pem
  })
}

resource "aws_secretsmanager_secret" "client" {
  #checkov:skip=CKV2_AWS_57:A TLS key pair, rotated by re-applying the module, not by a Lambda.
  name                    = "${var.name_prefix}/builder-client-tls"
  description             = "The worker's client certificate for the build host"
  kms_key_id              = var.kms_key_arn
  recovery_window_in_days = var.recovery_window_in_days
}

resource "aws_secretsmanager_secret_version" "client" {
  secret_id = aws_secretsmanager_secret.client.id
  secret_string = jsonencode({
    BUILDER_CA_PEM   = tls_self_signed_cert.ca.cert_pem
    BUILDER_CERT_PEM = tls_locally_signed_cert.client.cert_pem
    BUILDER_KEY_PEM  = tls_private_key.client.private_key_pem
  })
}

# ─── Network ─────────────────────────────────────────────────────────────────

locals {
  builder_name = "builder.${var.name_prefix}.internal"
}

resource "aws_security_group" "this" {
  name        = "${var.name_prefix}-builder"
  description = "Build host: Docker Engine (mutual TLS) from the worker only"
  vpc_id      = var.vpc_id
  tags        = { Name = "${var.name_prefix}-builder" }
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.this.id
  description       = "HTTPS: base images, ECR pushes, packages"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_route53_zone" "internal" {
  #checkov:skip=CKV2_AWS_38:Private zone (VPC-only name for the build host); DNSSEC signing applies to public zones.
  #checkov:skip=CKV2_AWS_39:Query logging for a one-record private zone adds cost without a reader.
  name = "${var.name_prefix}.internal"
  vpc {
    vpc_id = var.vpc_id
  }
}

resource "aws_route53_record" "builder" {
  zone_id = aws_route53_zone.internal.zone_id
  name    = local.builder_name
  type    = "A"
  ttl     = 60
  records = [aws_instance.this.private_ip]
}

# ─── Instance ────────────────────────────────────────────────────────────────

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "this" {
  name               = "${var.name_prefix}-builder"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.this.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "tls" {
  statement {
    sid       = "ServerTls"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.server.arn]
  }
  statement {
    sid       = "DecryptServerTls"
    actions   = ["kms:Decrypt"]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_role_policy" "tls" {
  name   = "server-tls"
  role   = aws_iam_role.this.id
  policy = data.aws_iam_policy_document.tls.json
}

resource "aws_iam_instance_profile" "this" {
  name = "${var.name_prefix}-builder"
  role = aws_iam_role.this.name
}

resource "aws_instance" "this" {
  ami                         = local.ami_id
  instance_type               = var.instance_type
  subnet_id                   = var.subnet_id
  vpc_security_group_ids      = [aws_security_group.this.id]
  iam_instance_profile        = aws_iam_instance_profile.this.name
  associate_public_ip_address = false
  monitoring                  = true
  ebs_optimized               = true

  metadata_options {
    http_tokens                 = "required"
    http_endpoint               = "enabled"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_size           = var.volume_size_gib
    volume_type           = "gp3"
    encrypted             = true
    kms_key_id            = var.kms_key_arn
    delete_on_termination = true
  }

  user_data = templatefile("${path.module}/user-data.sh", {
    region      = var.region
    secret_id   = aws_secretsmanager_secret.server.arn
    port        = var.port
    prune_hours = var.prune_hours
  })
  user_data_replace_on_change = true

  tags = { Name = "${var.name_prefix}-builder" }

  depends_on = [aws_secretsmanager_secret_version.server]
}
