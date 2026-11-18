"""The agent gateway application: its own app factory and port, so the surface agents can
reach carries none of the dashboard API's routes (and the dashboard API none of these)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from deployone import __version__
from deployone.core.config import Settings, get_settings
from deployone.core.container import Container
from deployone.core.db import import_all_models
from deployone.core.errors import install_error_handlers
from deployone.core.logs import configure_logging
from deployone.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from deployone.gateway.router import router
from deployone.system.router import health_router


def create_gateway_app(
    settings: Settings | None = None, container: Container | None = None
) -> FastAPI:
    settings = settings or get_settings()
    import_all_models()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.container = container or Container.build(settings)
        try:
            yield
        finally:
            if container is None:
                await app.state.container.close()

    app = FastAPI(
        title="Euron Open DeployOne agent gateway",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    install_error_handlers(app)
    app.include_router(router)
    app.include_router(health_router)
    app.add_middleware(BodySizeLimitMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    return app
