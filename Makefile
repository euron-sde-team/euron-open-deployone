# Euron Open DeployOne: developer entry points. `make` lists every target.
SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

COMPOSE_DIR := deploy/compose
FLOCI       := docker compose --env-file $(COMPOSE_DIR)/.env -f $(COMPOSE_DIR)/compose.yaml -f $(COMPOSE_DIR)/compose.floci.yaml
AWS_LOCAL   := docker compose --env-file $(COMPOSE_DIR)/.env -f $(COMPOSE_DIR)/compose.yaml -f $(COMPOSE_DIR)/compose.aws.yaml
API         := cd apps/api &&
WEB         := cd apps/web &&
GO_IMAGE    := golang:1.26.11-alpine
GOLINT      := golangci/golangci-lint:v2.15.0-alpine
TF_IMAGE    := hashicorp/terraform:1.16.6
TF_ENVS     := local-floci aws-dev aws-prod
# Use local go and terraform when installed, otherwise pinned containers (caches in named
# volumes, so repeated runs do not download modules or providers again).
GO          := $(shell command -v go >/dev/null 2>&1 && echo "cd apps/agent && go" || echo "docker run --rm -v $(CURDIR)/apps/agent:/src -w /src -v deployone-go-cache:/root/.cache -v deployone-go-mod:/go/pkg $(GO_IMAGE) go")
TF          := $(shell command -v terraform >/dev/null 2>&1 && echo terraform || echo docker run --rm -v $(CURDIR)/infra:/infra -v deployone-tf-plugins:/plugins -e TF_PLUGIN_CACHE_DIR=/plugins -w /infra/terraform $(TF_IMAGE))
TF_ROOT     := $(shell command -v terraform >/dev/null 2>&1 && echo infra/terraform || echo /infra/terraform)
ENV         ?= aws-dev
# Host ports, overridable in deploy/compose/.env (the same variables compose reads;
# defaults match docs/PLAN.md "Ports (project #22, base 6200)").
envport      = $(or $(shell grep -s '^$(1)=' $(COMPOSE_DIR)/.env | cut -d= -f2),$(2))
WEB_PORT     = $(call envport,DEPLOYONE_WEB_PORT,6210)
API_PORT     = $(call envport,DEPLOYONE_API_PORT,6230)
GATEWAY_PORT = $(call envport,DEPLOYONE_GATEWAY_PORT,6235)
PG_PORT      = $(call envport,DEPLOYONE_PG_PORT,6242)
REDIS_PORT   = $(call envport,DEPLOYONE_REDIS_PORT,6279)
FLOCI_PORT   = $(call envport,DEPLOYONE_FLOCI_PORT,6266)
MOCK_GH_PORT = $(call envport,DEPLOYONE_MOCK_GITHUB_PORT,6252)
HTTPS_PORT   = $(call envport,DEPLOYONE_VPS1_HTTPS_PORT,6243)
# The seeded demo login's password (published, not a secret): the seed, e2e and qa use it.
DEMO_PW      = $(shell grep -s '^DEPLOYONE_DEMO_PASSWORD=' $(COMPOSE_DIR)/.env | cut -d= -f2)
# The integration suite's own database and Redis index (never the app's own).
TEST_ENV     = TEST_DATABASE_URL=postgresql+asyncpg://deployone:deployone@localhost:$(PG_PORT)/deployone_test \
               TEST_REDIS_URL=redis://localhost:$(REDIS_PORT)/15 \
               TEST_AWS_ENDPOINT=http://localhost:$(FLOCI_PORT) TEST_KMS_KEY_ID=alias/deployone-local

.PHONY: help env up up-aws down logs ps demo test test-integration test-matrix e2e qa screenshots \
        lint typecheck agent-lint agent-test agent-build build openapi sanitize \
        tf-fmt tf-validate tf-lint tf-security tf-aws-on-floci clean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage: make \033[36m<target>\033[0m\n\n"} /^[a-zA-Z0-9_-]+:.*##/ { printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# --- Local ---------------------------------------------------------------------

env: ## Generate deploy/compose/.env with random local-only secrets and the demo SSH key
	@scripts/gen-local-env.sh

up: env ## Start everything on emulated AWS (Floci), provisioned by the same Terraform as production
	$(FLOCI) up -d --build --wait
	@echo ""
	@echo "  dashboard     http://localhost:$(WEB_PORT)"
	@echo "  api docs      http://localhost:$(API_PORT)/docs"
	@echo "  agent gateway http://localhost:$(GATEWAY_PORT)"
	@echo "  mock GitHub   http://localhost:$(MOCK_GH_PORT)"
	@echo ""
	@echo "  Next: make demo   (registers the demo server over SSH and ships real releases to it)"

up-aws: env ## Start the stack against real AWS resources (needs deploy/compose/.env.aws)
	@test -f $(COMPOSE_DIR)/.env.aws || { echo "copy $(COMPOSE_DIR)/.env.aws.example to .env.aws first"; exit 1; }
	$(AWS_LOCAL) up -d --build --wait

demo: ## Seed Northwind Labs: real SSH setup, builds and releases (a few minutes), and print the logins
	$(FLOCI) exec -T api deployone seed
	@$(FLOCI) exec -T -e DEPLOYONE_ADMIN_PASSWORD='$(DEMO_PW)' api deployone create-admin --email qa-instance-admin@northwind.example --name "Instance Admin" >/dev/null
	@echo ""
	@echo "  Sign in at http://localhost:$(WEB_PORT) with a login above"
	@echo "  The demo apps answer over HTTPS on port $(HTTPS_PORT): see docs/guides/quickstart-local.md"

down: ## Stop the stack and delete its data (the Terraform provider cache survives)
	-$(FLOCI) --profile test down --remove-orphans
	-docker volume rm deployone_pgdata deployone_objects deployone_work deployone_registrydata deployone_buildercerts deployone_builderdata deployone_mockgithub deployone_vps1docker deployone_vpstestdocker deployone_flocidata deployone_tfdata 2>/dev/null
	-$(AWS_LOCAL) down --remove-orphans 2>/dev/null

logs: ## Tail logs (SERVICE=api|gateway|worker|web|builder|vps-1|...)
	$(FLOCI) logs -f --tail 100 $(SERVICE)

ps: ## Show stack status
	$(FLOCI) ps

# --- Quality ---------------------------------------------------------------------

lint: agent-lint ## Lint the API (ruff), the web app (eslint) and the agent (golangci-lint)
	$(API) uv run ruff check src tests && uv run ruff format --check src tests
	$(WEB) pnpm lint

typecheck: ## Typecheck the API (mypy --strict) and the web app (tsc)
	$(API) uv run mypy --strict src
	$(WEB) pnpm typecheck

agent-lint: ## gofmt, go vet and golangci-lint on the server agent
	docker run --rm -v $(CURDIR)/apps/agent:/src -w /src -v deployone-golint-cache:/root/.cache $(GOLINT) golangci-lint run ./...

agent-test: ## The server agent's Go tests
	$(GO) test -race=false -count=1 ./...

agent-build: ## Static agent binaries for linux/amd64 and linux/arm64 into apps/agent/bin
	docker run --rm -v $(CURDIR)/apps/agent:/src -w /src -v deployone-go-cache:/root/.cache $(GO_IMAGE) sh -c \
	  'for a in amd64 arm64; do CGO_ENABLED=0 GOOS=linux GOARCH=$$a go build -trimpath -ldflags "-s -w" -o bin/deployone-agent-linux-$$a ./cmd/deployone-agent || exit 1; done'

test: agent-test ## Unit tests: API (pytest), web (vitest), agent (go test). No database, no network
	$(API) uv run pytest tests/unit -q
	$(WEB) pnpm test

test-integration: ## Integration tests: real Postgres, Redis, build daemon, registry, ACME CA and test server (started if needed)
	@scripts/test-db.sh
	$(API) $(TEST_ENV) uv run pytest tests -q --cov --cov-report=term-missing:skip-covered

test-matrix: ## Integration tests under every backend DeployOne branches on: storage local|S3, keys local|KMS (via Floci)
	@scripts/test-matrix.sh

e2e: ## Browser end-to-end tests (Playwright) against the running stack (make up && make demo)
	$(FLOCI) --profile test up -d --wait vps-test pebble-short
	cd e2e && pnpm install --frozen-lockfile && pnpm exec playwright install chromium && \
	  WEB_URL=http://localhost:$(WEB_PORT) API_URL=http://localhost:$(API_PORT) MOCK_GITHUB_URL=http://localhost:$(MOCK_GH_PORT) \
	  HTTPS_PORT=$(HTTPS_PORT) E2E_PASSWORD='$(DEMO_PW)' pnpm test

qa: ## Browser QA sweep (Puppeteer): every page, light and dark, desktop and phone
	cd scripts/qa && pnpm install --frozen-lockfile && QA_BASE=http://localhost:$(WEB_PORT) QA_PASSWORD='$(DEMO_PW)' node qa.mjs

screenshots: ## Curated screenshots (docs/assets/screenshots) and the tour GIF, from the seeded stack
	cd scripts/qa && pnpm install --frozen-lockfile && QA_BASE=http://localhost:$(WEB_PORT) QA_PASSWORD='$(DEMO_PW)' node screenshots.mjs && ./make-tour.sh

build: ## Build the container images (control plane with the agent inside, web, stand-in server)
	$(FLOCI) build

openapi: ## Regenerate docs/api/openapi.yaml from the FastAPI app
	@mkdir -p docs/api
	$(API) uv run deployone openapi > ../../docs/api/openapi.yaml

sanitize: ## Scan committable files for credentials, cloud identifiers and em/en dashes
	@scripts/check-sanitization.sh

# --- Terraform ---------------------------------------------------------------------

tf-fmt: ## Format all Terraform
	$(TF) fmt -recursive $(TF_ROOT)

tf-validate: ## terraform validate every environment (no backend, no credentials)
	@for env in $(TF_ENVS); do \
	  echo "== $$env"; \
	  $(TF) -chdir=$(TF_ROOT)/envs/$$env init -backend=false -input=false -no-color >/dev/null && \
	  $(TF) -chdir=$(TF_ROOT)/envs/$$env validate -no-color || exit 1; \
	done

tf-lint: ## tflint every module and environment (plugins cached in a docker volume)
	docker run --rm -v $(CURDIR)/infra:/infra -v deployone-tflint:/plugins -e TFLINT_PLUGIN_DIR=/plugins -w /infra/terraform ghcr.io/terraform-linters/tflint:v0.64.0 --init
	docker run --rm -v $(CURDIR)/infra:/infra -v deployone-tflint:/plugins -e TFLINT_PLUGIN_DIR=/plugins -w /infra/terraform ghcr.io/terraform-linters/tflint:v0.64.0 --recursive --format compact

tf-security: ## checkov policy scan of the Terraform (any unskipped finding fails; every skip carries its reason inline)
	docker run --rm -v $(CURDIR)/infra:/infra -w /infra/terraform bridgecrew/checkov:3.3.30 -d . --config-file .checkov.yaml

tf-aws-on-floci: ## Plan, apply, re-plan and destroy the full aws-dev environment against a throwaway Floci (port 6296)
	@scripts/tf-aws-on-floci.sh

clean: ## Remove build output and caches
	rm -rf apps/web/.next apps/api/.pytest_cache apps/api/.mypy_cache apps/api/.ruff_cache apps/api/.coverage \
	  apps/agent/bin e2e/test-results e2e/playwright-report scripts/qa/output
