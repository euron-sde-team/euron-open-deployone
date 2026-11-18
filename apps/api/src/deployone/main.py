"""API application factory (the dashboard's API). The agent gateway is a separate app:
deployone/gateway/app.py."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from deployone import __version__
from deployone.audit.router import router as audit_router
from deployone.auth.router import router as auth_router
from deployone.confirmations.router import router as confirmations_router
from deployone.core.config import Settings, get_settings
from deployone.core.container import Container
from deployone.core.db import import_all_models
from deployone.core.errors import install_error_handlers
from deployone.core.logs import configure_logging
from deployone.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from deployone.core.tracing import configure_tracing
from deployone.dashboard.router import router as dashboard_router
from deployone.deployments.router import router as deployments_router
from deployone.domains.router import router as domains_router
from deployone.github.router import router as github_router
from deployone.logs.router import router as logs_router
from deployone.orgs.router import router as orgs_router
from deployone.projects.router import router as projects_router
from deployone.servers.router import router as servers_router
from deployone.system.router import health_router
from deployone.system.router import router as system_router

DESCRIPTION = """
API of Euron Open DeployOne, a self-hosted git-push-to-deploy control plane.

* Sign in with `POST /api/v1/auth/login` and send the session token as
  `Authorization: Bearer <token>` (the dashboard uses an HttpOnly cookie plus the
  `X-D1-CSRF: 1` header on changes instead).
* Servers are registered over SSH (`POST /api/v1/servers`, then `/setup`); after that the
  control plane only talks to a server through its agent, which connects out to the
  separate agent gateway and runs a fixed list of signed operations.
* Development and staging deploy with `POST /api/v1/deployments`. **Production never
  does**: it answers 409 `confirmation_required`. A production release is prepared with
  `POST /api/v1/confirmations` (it returns exactly what will run, a one-time token and a
  digest) and released only by the same person calling
  `POST /api/v1/confirmations/{id}/begin` with that token and digest.
* Secret values are sealed at rest, never returned, and redacted from every log.
"""


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()
    import_all_models()
    configure_logging(settings.log_level)
    configure_tracing(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.container = container or Container.build(settings)
        try:
            yield
        finally:
            if container is None:
                await app.state.container.close()

    app = FastAPI(
        title="Euron Open DeployOne",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
        separate_input_output_schemas=False,
    )
    install_error_handlers(app)
    for router in (
        auth_router,
        orgs_router,
        servers_router,
        projects_router,
        github_router,
        deployments_router,
        confirmations_router,
        domains_router,
        logs_router,
        dashboard_router,
        audit_router,
        system_router,
        health_router,
    ):
        app.include_router(router)

    app.add_middleware(GZipMiddleware, minimum_size=2048)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["authorization", "content-type", "x-d1-csrf", "x-request-id"],
        expose_headers=["x-request-id", "retry-after"],
        max_age=600,
    )
    app.add_middleware(BodySizeLimitMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    return app
