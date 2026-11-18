# Deploy to AWS

DeployOne's Terraform is complete for three environments, but per this program's standing
rule nothing is ever applied to a real AWS account by the project itself: `aws-dev` and
`aws-prod` are validated, linted and security-scanned, and `aws-dev` is planned, applied,
re-planned and destroyed against a throwaway Floci emulator (`make tf-aws-on-floci`), so the
IaC is proven deployable without touching an account. Deploying for real is something you
choose to do with your own account and credentials.

## Environments

| Env | Purpose |
| --- | --- |
| `local-floci` | Applied automatically by `make up` against the local Floci emulator: the KMS key, the objects bucket and the secrets. Not a deployment target; it is how the local stack proves its own Terraform, with `KEY_MODE=kms` and `STORAGE=s3` used for real by the running app |
| `aws-dev` | A full, cheaper copy of production: two AZs, a single NAT gateway, a single-AZ database, one cache node, one worker, one build host (60 GiB), no deletion protection, small autoscaling ceilings (api and web 1 to 2) |
| `aws-prod` | Three AZs, a NAT gateway per AZ, interface endpoints, Multi-AZ database with deletion protection and 14-day backups, two cache nodes, two workers, a 200 GiB build host, api 2 to 6 and web 2 to 4, 365-day log retention |

## What runs where

Modules in `infra/terraform/modules/`:

| Module | Provisions |
| --- | --- |
| `network` | VPC, public and private subnets, NAT, flow logs (KMS-encrypted), optional interface endpoints |
| `kms` | The customer-managed key and alias every other module encrypts with, and that the app seals secrets with |
| `database` | RDS PostgreSQL 16 in private subnets, encrypted |
| `cache` | ElastiCache Redis, encrypted at rest and in transit (TLS required), its auth token in Secrets Manager |
| `storage` | The objects bucket (SSE-KMS, TLS-only, versioned, public access blocked) for archived logs |
| `secrets` | Generated `SESSION_SECRET` and `LOCAL_MASTER_KEY`, and the database and Redis URLs, in Secrets Manager |
| `ecr` | The `api` and `web` image repositories (built application images go to repositories under `apps_repository_prefix`, created by the worker on first push) |
| `builder` | The isolated build host: one EC2 instance in a private subnet running Docker Engine on 2376 with mutual TLS, ingress only from the worker, HTTPS egress only, IMDSv2, SSM, no SSH; its private CA and certificates |
| `service` | ECS Fargate (ARM64) behind one ALB with a WAF web ACL: `api` (the dashboard host's `/api/*`, docs, probes, webhooks, log WebSockets), `gateway` (its own `agents_hostname`), `web` (every other path), `worker` (no ingress), a one-off `migrate` task definition. Every task has its own security group, roles and a read-only root filesystem |
| `observability` | Log groups, a dashboard, alarms (load balancer 5xx, API p95 latency, ECS CPU and memory per service, database CPU, storage and connections, cache memory and CPU), and log metric filters on the worker's structured lines: releases, failed releases, failed builds, worker errors, and refused production releases (an alarm that should never fire) |

The worker is the only task that connects out beyond HTTPS: SSH (22) to the servers you
register (`server_ssh_cidrs`, default anywhere because DeployOne is pointed at servers it does
not own: restrict it) and the build host on 2376. Agents on your servers reach the gateway
over HTTPS at `agents_hostname`; nothing connects to them.

There is no email module and no queue or event module: DeployOne has no mail code path, and
its background work is claimed from Postgres and woken through Redis
([ADR-0004](../architecture/adr/0004-postgres-claims-redis-wake-lists.md)).

## What AWS mode turns on in the app

| Setting | `aws-dev` / `aws-prod` value |
| --- | --- |
| `ENVIRONMENT=production` | The production boot guard is on |
| `KEY_MODE=kms`, `KMS_KEY_ID=<module.kms alias>` | Every sealed value uses AWS KMS with its record in the encryption context |
| `STORAGE=s3`, `OBJECTS_BUCKET` | Archived build and setup logs in S3 |
| `PUBLIC_URL=https://<hostname>`, `CORS_ORIGINS`, `COOKIE_SECURE=true` | Required by the guard |
| `AGENT_GATEWAY_URL=https://<agents_hostname>` | What installed agents call |
| `BUILDER_DOCKER_HOST`, `BUILDER_TLS=true`, `BUILDER_*_PEM` (secrets, worker only) | The build host over mutual TLS |
| `REGISTRY_HOST=<account>.dkr.ecr.<region>.amazonaws.com/<apps_repository_prefix>`, `REGISTRY_AUTH=ecr` | Built images in ECR; servers pull with a short-lived token sent sealed with each pull |
| `ACME_DIRECTORY_URL`, `ACME_EMAIL` | Let's Encrypt by default (`acme_directory_url` variable; start with staging if unsure) |
| `FORWARDED_ALLOW_IPS=<VPC CIDR>` | `X-Forwarded-For` trusted only from the load balancer |
| `DATABASE_URL`, `REDIS_URL`, `SESSION_SECRET`, `LOCAL_MASTER_KEY` | ECS secrets from `module.secrets` |

Extra non-secret settings go in `api_extra_environment` (for example
`{ RELEASE_HEALTH_TIMEOUT_S = "120", CONFIRMATION_TTL_S = "600" }`).

## Validate without touching AWS

```sh
make tf-validate      # terraform validate, every environment (no backend, no credentials)
make tf-lint          # tflint, every module and environment
make tf-security      # checkov; every skip carries its reason inline
make tf-aws-on-floci  # full aws-dev apply, re-plan, destroy against a throwaway Floci (port 6296)
```

`tf-aws-on-floci` is the one that exercises `terraform apply`, a second `plan` that must show
no additions or replacements, and `terraform destroy`. The few attributes Floci does not
persist are listed in `scripts/tf-aws-on-floci.sh` and ignored only in its temporary copy.

## Prerequisites to deploy for real

- An AWS account and credentials allowed to create the resources above.
- Two hostnames: the dashboard (`hostname`) and the agent gateway (`agents_hostname`), an ACM
  certificate in the same region covering both, and either a Route 53 zone or CNAMEs to the
  `load_balancer_dns_name` output.
- A remote state backend: copy `backend.tf.example`. Keep the state encrypted and
  access-controlled; it contains the build host's TLS private keys.
- `terraform.tfvars`, copied from `terraform.tfvars.example`.

## Deploying (your account, your choice)

```sh
cd infra/terraform/envs/aws-dev
cp terraform.tfvars.example terraform.tfvars    # region, name_prefix, hostnames, certificate, ACME email
cp backend.tf.example backend.tf                # your state bucket
terraform init
terraform apply -target=module.ecr              # create the image repositories first
```

Build and push both images to the `ecr_repositories` output with the tag in `image_tag`:

```sh
docker build -f infra/docker/server.Dockerfile --target api -t <api repository>:0.1.0 .
docker build -f infra/docker/web.Dockerfile -t <web repository>:0.1.0 apps/web
docker push <api repository>:0.1.0 && docker push <web repository>:0.1.0
```

The services run on ARM64, so build `linux/arm64` images (for example with
`docker buildx build --platform linux/arm64`). Then apply the rest and run the one-off tasks
with the `run_task` output's parameters:

```sh
terraform apply
# migrate:      aws ecs run-task ... (the migrate task definition, command ["migrate"])
# first admin:  the same task definition with command ["create-admin", "--email", "you@example.com"]
#               and DEPLOYONE_ADMIN_PASSWORD set in the override environment
```

Sign in at `https://<hostname>`, create an organization, connect GitHub (a token with
repository read and webhook permissions), and register your first server. Repeat with
`aws-prod` and its own `terraform.tfvars` when ready; it has deletion protection on, so review
every variable before applying.

See [local-with-aws.md](local-with-aws.md) for the same picture against the local emulator,
and [security.md](../architecture/security.md) for the boot guard's rules.
