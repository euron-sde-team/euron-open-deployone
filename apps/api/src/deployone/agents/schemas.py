"""The parameters of every agent operation, validated before an operation is queued.

The agent validates the same constraints again before it runs anything (defence in
depth: the agent trusts the signature, not the shape). Names, images and routes follow
narrow patterns: an agent only ever touches containers named ``d1-*`` that carry the
``one.deployone.managed`` label, only pulls from the configured registry, and only writes
route files under its own proxy directory.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CONTAINER_NAME = r"^d1-[a-z0-9][a-z0-9-]{0,62}$"
ROUTE_ID = r"^[a-z0-9][a-z0-9-]{0,62}$"
HOSTNAME = r"^([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
ENV_KEY = r"^[A-Za-z_][A-Za-z0-9_]{0,127}$"
IMAGE = r"^[a-z0-9][a-z0-9._:/-]{0,300}(@sha256:[a-f0-9]{64})?$"


class OpParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DockerInfo(OpParams):
    pass


class RegistryAuth(OpParams):
    server: str = Field(max_length=253)
    username: str = Field(max_length=256)
    password: str = Field(max_length=4096)


class ImagePull(OpParams):
    image: str = Field(pattern=IMAGE)
    # Secret: travels sealed, merged in at delivery.
    auth: RegistryAuth | None = None


class ContainerRun(OpParams):
    name: str = Field(pattern=CONTAINER_NAME)
    image: str = Field(pattern=IMAGE)
    deployment_id: str = Field(max_length=64)
    container_port: int = Field(ge=1, le=65535)
    # Plain variables here; secret ones travel sealed and are merged in at delivery.
    env: dict[str, str] = Field(default_factory=dict, max_length=500)
    labels: dict[str, str] = Field(default_factory=dict, max_length=50)
    memory_mb: int | None = Field(None, ge=16, le=262_144)


class ContainerHealth(OpParams):
    name: str = Field(pattern=CONTAINER_NAME)
    host_port: int = Field(ge=1, le=65535)
    path: str = Field("/", max_length=255, pattern=r"^/[^\s]*$")
    timeout_s: int = Field(60, ge=1, le=1800)


class ContainerName(OpParams):
    name: str = Field(pattern=CONTAINER_NAME)


class ProxySettings(OpParams):
    image: str = Field(max_length=300)
    acme_directory: str = Field(max_length=500, pattern=r"^https://")
    acme_email: str = Field(max_length=320)
    acme_ca_pem: str | None = Field(None, max_length=200_000)
    cert_duration_hours: int = Field(2160, ge=1, le=24 * 400)


class ProxyEnsure(OpParams):
    proxy: ProxySettings


class ProxyRoute(OpParams):
    route_id: str = Field(pattern=ROUTE_ID)
    hosts: list[str] = Field(min_length=1, max_length=50)
    upstream_port: int = Field(ge=1, le=65535)
    tls: bool = True
    proxy: ProxySettings


class ProxyUnroute(OpParams):
    route_id: str = Field(pattern=ROUTE_ID)


class ProxyProbe(OpParams):
    host: str = Field(max_length=253, pattern=HOSTNAME)
    path: str = Field("/", max_length=255, pattern=r"^/[^\s]*$")
    scheme: Literal["http", "https"] = "https"


class TlsProbe(OpParams):
    host: str = Field(max_length=253, pattern=HOSTNAME)


PARAMS: dict[str, type[OpParams]] = {
    "docker.info": DockerInfo,
    "image.pull": ImagePull,
    "container.run": ContainerRun,
    "container.health": ContainerHealth,
    "container.stop": ContainerName,
    "container.remove": ContainerName,
    "proxy.ensure": ProxyEnsure,
    "proxy.route": ProxyRoute,
    "proxy.unroute": ProxyUnroute,
    "proxy.probe": ProxyProbe,
    "tls.probe": TlsProbe,
}
