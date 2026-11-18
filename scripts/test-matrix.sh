#!/usr/bin/env bash
# Run the API integration suite under every backend combination DeployOne's own code
# branches on in 0.1.0 (core/storage.py's ObjectStorage protocol and core/sealing.py's
# sealer):
#
#   storage: local disk | S3 (on Floci)
#   key_mode: local (AES-256-GCM, LOCAL_MASTER_KEY) | kms (AWS KMS Encrypt/Decrypt, on Floci)
#
# Every combination runs the full suite, including the real build and release flow on
# the test server, against its own test database, so no run can see another's state.
# s3 and kms need Floci with the local-floci Terraform applied (the objects bucket and
# the KMS key), which `make up` already does; this script starts them when Floci is not up.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/deploy/compose/.env"
port() { local v; v="$(grep -s "^$1=" "$ENV_FILE" | cut -d= -f2 || true)"; echo "${v:-$2}"; }
PG="postgresql+asyncpg://deployone:deployone@localhost:$(port DEPLOYONE_PG_PORT 6242)"
REDIS_PORT="$(port DEPLOYONE_REDIS_PORT 6279)"
FLOCI_PORT="$(port DEPLOYONE_FLOCI_PORT 6266)"

"$ROOT/scripts/test-db.sh"

export TEST_REDIS_URL="redis://localhost:${REDIS_PORT}/14"
# boto3 (core/aws.py) reads credentials from the standard chain; Floci accepts any values,
# but something must be present or every KMS and S3 call fails before reaching it.
export AWS_ACCESS_KEY_ID="test"
export AWS_SECRET_ACCESS_KEY="test"
export AWS_REGION="us-east-1"

PG_CONTAINER="$(cd "$ROOT" && docker compose --env-file "$ENV_FILE" -f deploy/compose/compose.yaml ps -q postgres)"

ready() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
if ! ready "$FLOCI_PORT"; then
  echo "starting floci (for storage=s3, key_mode=kms)"
  docker compose --env-file "$ENV_FILE" -f "$ROOT/deploy/compose/compose.yaml" \
    -f "$ROOT/deploy/compose/compose.floci.yaml" up -d floci terraform
  docker compose --env-file "$ENV_FILE" -f "$ROOT/deploy/compose/compose.yaml" \
    -f "$ROOT/deploy/compose/compose.floci.yaml" wait terraform >/dev/null
fi

failed=()
runs=0
for storage in local s3; do
  for key_mode in local kms; do
    runs=$((runs + 1))
    echo
    echo "== storage=$storage key_mode=$key_mode"
    db="deployone_test_matrix_${storage}_${key_mode}"
    docker exec -e PGPASSWORD=deployone "$PG_CONTAINER" \
      psql -U deployone -d deployone -v ON_ERROR_STOP=1 \
      -c "DROP DATABASE IF EXISTS ${db};" >/dev/null
    aws_endpoint=""; [[ "$storage" == s3 || "$key_mode" == kms ]] && aws_endpoint="http://localhost:${FLOCI_PORT}"
    if ! (cd "$ROOT/apps/api" && \
          TEST_DATABASE_URL="$PG/${db}" \
          TEST_STORAGE="$storage" TEST_KEY_MODE="$key_mode" TEST_AWS_ENDPOINT="$aws_endpoint" \
          uv run pytest tests/integration -m integration -q -p no:warnings -rf); then
      failed+=("storage=$storage key_mode=$key_mode")
    fi
  done
done
echo
if ((${#failed[@]})); then
  printf 'matrix: FAILED for %s\n' "${failed[@]}"
  exit 1
fi
echo "matrix: all $runs combinations passed"
