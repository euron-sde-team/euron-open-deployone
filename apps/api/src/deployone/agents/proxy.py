"""The reverse proxy settings every server's agent receives with ``proxy.ensure`` and
``proxy.route``: which proxy image to run and where it gets its certificates."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from deployone.core.config import Settings


@lru_cache(maxsize=4)
def _ca_pem(path: str) -> str | None:
    if not path:
        return None
    return Path(path).read_text()


def proxy_settings(settings: Settings) -> dict[str, Any]:
    return {
        "image": settings.proxy_image,
        "acme_directory": settings.acme_directory_url,
        "acme_email": settings.acme_email,
        "acme_ca_pem": _ca_pem(settings.acme_ca_bundle_file),
        "cert_duration_hours": settings.acme_cert_duration_hours,
    }
