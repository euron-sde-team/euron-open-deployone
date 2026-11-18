"""Runtime configuration, validated once at boot.

Every setting comes from the environment and is read here only. The API, the agent
gateway, the build and release worker and the CLI share one ``Settings``. Security
relevant settings are checked by ``guard()``, so a misconfigured production deployment
refuses to start instead of running with demo secrets, a plaintext build daemon, an
insecure registry or the ACME test CA.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

INSECURE_SECRETS = {"", "change-me", "replace-with-output-of-make-env", "dev", "secret"}
LETS_ENCRYPT_DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"

Environment = Literal["development", "test", "production"]


def _split(v: object) -> object:
    """Comma separated env strings become lists. pydantic-settings would try to JSON-decode
    a ``list[str]`` field first, so these fields are also annotated ``NoDecode``."""
    if isinstance(v, str):
        return [item.strip() for item in v.split(",") if item.strip()]
    return v


def _insecure(value: str) -> bool:
    return value in INSECURE_SECRETS or "not-for-production" in value or len(value) < 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    environment: Environment = "development"
    log_level: str = "INFO"
    cloud: Literal["local", "floci", "aws"] = Field("local", alias="DEPLOYONE_CLOUD")

    # DeployOne's own database: organizations, servers, projects, builds, deployments,
    # confirmations, the audit log.
    database_url: str = "postgresql+asyncpg://deployone:deployone@localhost:6242/deployone"
    db_pool_size: int = Field(10, ge=1, le=200)
    db_max_overflow: int = Field(20, ge=0, le=400)
    db_pool_timeout_s: float = Field(10.0, gt=0, le=120)
    # Required: job wake-ups, the agents' long-poll, live log streams and rate limits.
    # Durable state is always in Postgres; Redis only carries signals and recent lines.
    redis_url: str = "redis://localhost:6279/0"
    memory_cache_max_bytes: int = Field(32_000_000, ge=1_000_000)

    session_secret: str = "dev-session-secret-not-for-production"  # noqa: S105 refused in production by guard()
    session_ttl_hours: int = Field(12, ge=1, le=24 * 30)
    cookie_secure: bool = False
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:6210", "http://127.0.0.1:6210"]
    )
    # Where people open the dashboard, and where GitHub delivers webhooks (the API is
    # reachable under the same origin through the dashboard's proxy or the load balancer).
    public_url: str = "http://localhost:6210"
    webhook_base_url: str = ""

    # Secrets (environment secrets, SSH keys, GitHub tokens, agent signing key) are sealed
    # before storage: AES-256-GCM with a local key, or AWS KMS (Floci locally) with the
    # record bound into the encryption context.
    key_mode: Literal["local", "kms"] = "local"
    local_master_key: str = "dev-local-master-key-not-for-production"
    kms_key_id: str = "alias/deployone-local"

    aws_region: str = "us-east-1"
    aws_endpoint_url: str | None = None
    s3_force_path_style: bool = False
    # Archived build and server setup logs. Rows keep only the object key.
    storage: Literal["local", "s3"] = "local"
    objects_bucket: str = "deployone-local-objects"
    local_storage_dir: str = "./.data/objects"
    # Throwaway clone workspaces for builds (one directory per build, removed after).
    work_dir: str = "./.data/work"
    max_body_bytes: int = Field(1_000_000, ge=10_000)

    # GitHub. GITHUB_API_URL is https://api.github.com, or https://<host>/api/v3 for
    # GitHub Enterprise Server.
    github_api_url: str = "https://api.github.com"
    github_timeout_s: float = Field(15.0, gt=0, le=120)

    # The build daemon: an isolated Docker Engine (never the control plane's own), reached
    # over TCP with mutual TLS. BUILDER_CERT_DIR holds ca.pem, cert.pem and key.pem; on
    # ECS the three PEMs arrive as secrets instead (BUILDER_*_PEM) and are written there.
    builder_docker_host: str = "tcp://localhost:6237"
    builder_tls: bool = True
    builder_cert_dir: str = "./.data/builder-certs"
    builder_ca_pem: str = ""
    builder_cert_pem: str = ""
    builder_key_pem: str = ""
    build_timeout_s: int = Field(900, ge=30, le=7200)
    clone_timeout_s: int = Field(180, ge=10, le=3600)
    build_concurrency: int = Field(2, ge=1, le=32)

    # Where built images are pushed and where servers pull them from. With ECR this is
    # "<account>.dkr.ecr.<region>.amazonaws.com/<prefix>", and each project's repository
    # "<prefix>/<org>/<project>" is created on its first build.
    registry_host: str = "localhost:6250"
    registry_auth: Literal["none", "basic", "ecr"] = "none"
    registry_username: str = ""
    registry_password: str = ""
    # Plain-HTTP registry (local only): servers get it in their Docker daemon's
    # insecure-registries list at setup. Refused in production.
    registry_insecure: bool = False

    # The agent gateway, as agents on servers reach it.
    agent_gateway_url: str = "http://localhost:6235"
    agent_poll_wait_s: int = Field(25, ge=1, le=60)
    agent_heartbeat_s: int = Field(15, ge=2, le=300)
    agent_offline_after_s: int = Field(60, ge=5, le=3600)
    agent_job_ttl_s: int = Field(300, ge=10, le=3600)
    agent_enrollment_ttl_s: int = Field(1800, ge=60, le=86_400)
    # Prebuilt agent binaries (deployone-agent-linux-amd64, -arm64) shipped in the image.
    agent_binaries_dir: str = "./.data/agent-bin"

    # Server registration over SSH.
    ssh_connect_timeout_s: float = Field(15.0, gt=0, le=120)
    ssh_command_timeout_s: float = Field(600.0, gt=0, le=3600)
    server_allow_private: bool = True
    server_ready_timeout_s: int = Field(120, ge=10, le=1800)

    # The reverse proxy every server runs (Traefik), and where it gets certificates.
    proxy_image: str = "traefik:v3.3.6"
    acme_directory_url: str = LETS_ENCRYPT_DIRECTORY
    acme_email: str = "ops@example.com"
    # Extra CA (PEM file) the proxy trusts when talking to the ACME directory: a private
    # ACME CA, or locally the ACME test CA's own HTTPS certificate.
    acme_ca_bundle_file: str = ""
    # Lifetime of the certificates the CA issues, in hours: the proxy derives its renewal
    # schedule from it (Let's Encrypt: 2160).
    acme_cert_duration_hours: int = Field(2160, ge=1, le=24 * 400)

    # Releases.
    release_health_timeout_s: int = Field(90, ge=5, le=1800)
    release_keep_previous: int = Field(2, ge=1, le=20)
    domain_check_interval_s: int = Field(600, ge=10, le=86_400)
    certificate_wait_s: int = Field(90, ge=5, le=1800)

    # A prepared production release must be confirmed within this window.
    confirmation_ttl_s: int = Field(900, ge=30, le=86_400)

    # Live logs: recent lines kept per stream in Redis (build logs are also archived).
    log_stream_max_lines: int = Field(20_000, ge=100, le=1_000_000)
    runtime_log_max_lines: int = Field(5_000, ge=100, le=1_000_000)
    log_stream_ttl_s: int = Field(7 * 86_400, ge=60)

    # Short response caches (docs/architecture/HLD.md, caching layers).
    dashboard_cache_ttl_s: int = Field(15, ge=0, le=3_600)
    github_cache_ttl_s: int = Field(60, ge=0, le=3_600)

    # The build and release worker (``deployone worker``).
    worker_poll_interval_s: float = Field(2.0, gt=0, le=300)
    worker_metrics_port: int = Field(9464, ge=0, le=65535)

    # Abuse limits on credential routes.
    login_rpm_per_ip: int = Field(20, ge=1)
    webhook_rpm: int = Field(600, ge=1)
    enroll_rpm_per_ip: int = Field(30, ge=1)

    otel_enabled: bool = False

    # The CLI. ``deployone serve`` trusts X-Forwarded-For only from these addresses (the
    # load balancer's network); ``create-admin`` reads the password from
    # DEPLOYONE_ADMIN_PASSWORD.
    port: int = Field(8080, ge=1, le=65535)
    forwarded_allow_ips: str = "127.0.0.1"
    admin_password: str = Field("", alias="DEPLOYONE_ADMIN_PASSWORD")

    # ``deployone seed``: the demo people's password, the demo servers' SSH key, the mock
    # GitHub token, and the local DNS the demo uses to point demo domains at demo servers.
    demo_password: str = Field("Demo-Owner-Pass-1", alias="DEPLOYONE_DEMO_PASSWORD")
    demo_ssh_private_key: str = Field("", alias="DEPLOYONE_DEMO_SSH_PRIVATE_KEY")
    demo_github_token: str = Field("", alias="DEPLOYONE_DEMO_GITHUB_TOKEN")
    demo_servers: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["edge-1=vps-1:22"], alias="DEPLOYONE_DEMO_SERVERS"
    )
    demo_dns_api: str = Field("", alias="DEPLOYONE_DEMO_DNS_API")
    demo_mock_github_url: str = Field("", alias="DEPLOYONE_DEMO_MOCK_GITHUB_URL")

    @field_validator("cors_origins", "demo_servers", mode="before")
    @classmethod
    def _split_lists(cls, v: object) -> object:
        return _split(v)

    @property
    def demo_private_key(self) -> str:
        """The demo SSH key, which .env stores base64-encoded (one line per value)."""
        key = self.demo_ssh_private_key.strip()
        if key and not key.startswith("-----"):
            import base64

            key = base64.b64decode(key).decode()
        return key

    @property
    def webhook_url(self) -> str:
        base = (self.webhook_base_url or self.public_url).rstrip("/")
        return f"{base}/api/v1/webhooks/github"

    def problems(self) -> list[str]:
        """Every unsafe production option, so an operator fixes them all in one restart."""
        problems: list[str] = []
        if _insecure(self.session_secret):
            problems.append("SESSION_SECRET must be a random value of at least 32 characters")
        if self.key_mode == "local" and _insecure(self.local_master_key):
            problems.append(
                "LOCAL_MASTER_KEY must be a random value of 32+ characters (or KEY_MODE=kms)"
            )
        if self.key_mode == "local" and self.local_master_key == self.session_secret:
            problems.append("LOCAL_MASTER_KEY and SESSION_SECRET must differ")
        if self.cloud == "aws" and self.aws_endpoint_url:
            problems.append("AWS_ENDPOINT_URL must be unset when DEPLOYONE_CLOUD=aws")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true in production")
        if self.storage == "local":
            problems.append("STORAGE must be s3 in production (the API and the worker share logs)")
        if any(origin.strip() == "*" for origin in self.cors_origins):
            problems.append("CORS_ORIGINS must list origins, never *")
        if not self.public_url.startswith("https://"):
            problems.append("PUBLIC_URL must be https in production")
        if not self.agent_gateway_url.startswith("https://"):
            problems.append("AGENT_GATEWAY_URL must be https in production (agents send secrets)")
        if not self.builder_tls:
            problems.append("BUILDER_TLS must be true in production (the build daemon is root)")
        if self.registry_insecure:
            problems.append("REGISTRY_INSECURE must be false in production")
        if not self.acme_directory_url.startswith("https://"):
            problems.append("ACME_DIRECTORY_URL must be an https ACME directory")
        if not self.redis_url:
            problems.append("REDIS_URL is required")
        return problems

    def guard(self) -> None:
        """Refuse to boot in production with demo secrets or unsafe options."""
        if self.environment != "production":
            return
        if problems := self.problems():
            raise RuntimeError("unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.guard()
    return settings
