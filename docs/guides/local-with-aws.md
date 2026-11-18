# Local with AWS (Floci, or your own account)

The local stack never runs on its own: `deploy/compose/compose.yaml` is cloud-agnostic and is
always paired with an overlay.

| Command | Files | AWS APIs go to |
| --- | --- | --- |
| `make up` | `compose.yaml` + `compose.floci.yaml` | **Floci**, a local AWS emulator, provisioned by the same Terraform modules as production |
| `make up-aws` | `compose.yaml` + `compose.aws.yaml` | Real AWS resources you created (for example with `envs/aws-dev`) |

Postgres, Redis, the registry, the build daemon, the mock GitHub, Pebble, the stand-in
servers and the web app are local containers in both modes. Only the `api`, `gateway`,
`worker` and `migrate` containers call AWS (KMS and S3).

## `make up`: Floci

`compose.floci.yaml` adds two services:

- `floci` (`floci/floci:2.3.0`, persistent storage in the `flocidata` volume, port 6266);
- `terraform` (`hashicorp/terraform:1.16.6`), a one-shot that waits for Floci and applies
  `infra/terraform/envs/local-floci` with `-var endpoint=http://floci:4566`, keeping its state
  in the `tfdata` volume so it shares the emulator's lifecycle.

`migrate`, `api`, `gateway` and `worker` start only after that apply succeeds, with:

```
DEPLOYONE_CLOUD=floci  AWS_ENDPOINT_URL=http://floci:4566  S3_FORCE_PATH_STYLE=true
STORAGE=s3  OBJECTS_BUCKET=deployone-local-objects
KEY_MODE=kms  KMS_KEY_ID=alias/deployone-local
```

| Terraform provisions on Floci | The app uses it for |
| --- | --- |
| KMS key and `alias/deployone-local` (`kms` module) | Sealing every environment secret, SSH private key, GitHub token, webhook secret, agent operation secret and the agent signing key, with `kms:Encrypt` and the record in the encryption context |
| S3 bucket `deployone-local-objects` (`storage` module, SSE-KMS) | Archived build and setup logs (`logs/<kind>/<id>.log.gz`) |
| Secrets Manager entries (`secrets` module) | Exercised only: locally the app reads `SESSION_SECRET` and `LOCAL_MASTER_KEY` from `deploy/compose/.env` |

This is why every `make up` session, `make e2e` and `make qa` exercise the KMS and S3 code
paths for real, not just their Terraform. The database, cache, network, builder, ecr,
service and observability modules are not applied locally (Floci does not back RDS or
ElastiCache, and the services run as Compose containers); they are exercised by
`make tf-aws-on-floci`.

Logs of the one-shot apply:

```sh
make logs SERVICE=terraform
```

Floci's edge answers on `http://localhost:6266`, so you can inspect what was created with the
AWS CLI (`--endpoint-url http://localhost:6266 --region us-east-1`, any placeholder
credentials), for example `aws s3 ls s3://deployone-local-objects/logs/build/`.

## `make up-aws`: your own account

```sh
cp deploy/compose/.env.aws.example deploy/compose/.env.aws   # gitignored
# fill in OBJECTS_BUCKET and KMS_KEY_ID from `terraform output` (objects_bucket, kms_key_alias)
make up-aws
```

`compose.aws.yaml` sets `DEPLOYONE_CLOUD=aws`, `STORAGE=s3`, `KEY_MODE=kms`, reads
`.env.aws`, and mounts `~/.aws` read-only into the four control plane containers with
`AWS_PROFILE` (default `default`). No static key is ever written to a file in the repository.
`AWS_ENDPOINT_URL` is not set in this mode; boto3 reaches the real regional endpoints, and in
production the boot guard refuses `DEPLOYONE_CLOUD=aws` with an endpoint override. The stack
still runs with `ENVIRONMENT=development` (the local registry is plain HTTP and the ACME CA is
Pebble), so it is a way to exercise real KMS and S3, not a production deployment.

## Proving the infrastructure end to end

```sh
make tf-aws-on-floci
```

A separate, heavier check than `make up`'s apply: it starts its own throwaway Floci on port
6296 (`TF_FLOCI_PORT`), copies the Terraform tree to a temporary directory, adds a provider
override there, and runs the full `aws-dev` environment through `apply`, a second `plan` that
must contain no additions or replacements, and `destroy`. It never touches the repository's
files or the running stack. `KEEP_FLOCI=1` keeps the emulator and the work directory after a
failure for debugging. See [testing.md](testing.md) and [deploy-aws.md](deploy-aws.md).
