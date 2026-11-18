"""The sample applications the demo and the tests deploy: real repositories with real
Dockerfiles, built by the real build daemon. Each commit is the full set of files the
repository holds after it.

``northwind/storefront`` (busybox httpd, about 4 MB):
  1. a working shop page with a /healthz file
  2. a seasonal banner (works)
  3. "read the catalog from CONFIG_URL": exits when CONFIG_URL is unset, so its health
     check fails and the release before it keeps serving (A6)
  4. falls back to the bundled catalog (works again)

``northwind/status-page``:
  1. works
  2. the Dockerfile requires a generated file that is not committed: the build fails
  3. the file is committed (works)

Both print the PAYMENT_API_KEY / STATUS_TOKEN secret on boot, on purpose: the runtime log
DeployOne shows has it redacted (A8).
"""

from __future__ import annotations

STOREFRONT_DOCKERFILE = """FROM busybox:1.36.1
ARG APP_VERSION=1.0.0
ENV APP_VERSION=${APP_VERSION}
COPY site /www
COPY start.sh /start.sh
EXPOSE 8080
CMD ["sh", "/start.sh"]
"""

STOREFRONT_START = """#!/bin/sh
set -e
echo "storefront ${APP_VERSION} starting in ${DEPLOYONE_ENVIRONMENT:-local} (build ${DEPLOYONE_BUILD:-dev})"
echo "payment provider key loaded: ${PAYMENT_API_KEY:-none}"
__CHECK__
sed -e "s|__GREETING__|${APP_GREETING:-Welcome to Northwind}|" \\
    -e "s|__ENVIRONMENT__|${DEPLOYONE_ENVIRONMENT:-local}|" \\
    -e "s|__VERSION__|${APP_VERSION}|" \\
    -e "s|__COMMIT__|$(echo ${DEPLOYONE_COMMIT:-dev} | cut -c1-7)|" /www/index.tpl > /www/index.html
echo "listening on :8080"
exec httpd -f -v -p 8080 -h /www
"""

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Northwind Storefront</title>
<style>body{font-family:system-ui,sans-serif;margin:0;background:#f6f7fb;color:#1c2433}
main{max-width:640px;margin:10vh auto;padding:2rem;background:#fff;border-radius:16px;box-shadow:0 8px 30px rgba(0,0,0,.06)}
small{color:#68708a}.banner{background:#ffe8cc;padding:.6rem 1rem;border-radius:10px}</style></head>
<body><main>__BANNER__<h1>__GREETING__</h1>
<p>Northwind Storefront <b data-version>v__VERSION__</b> on <b>__ENVIRONMENT__</b></p>
<small>commit __COMMIT__, deployed by Euron Open DeployOne</small></main></body></html>
"""


def _storefront(version: str, banner: str = "", check: str = "") -> dict[str, str]:
    page = PAGE.replace("__BANNER__", f'<p class="banner">{banner}</p>' if banner else "")
    return {
        "Dockerfile": STOREFRONT_DOCKERFILE.replace("APP_VERSION=1.0.0", f"APP_VERSION={version}"),
        "start.sh": STOREFRONT_START.replace("__CHECK__", check),
        "site/index.tpl": page,
        "site/healthz": "ok\n",
        "README.md": f"# Northwind Storefront\n\nThe shop front end, version {version}.\n",
    }


STRICT_CONFIG = """if [ -z "${CONFIG_URL}" ]; then
  echo "fatal: CONFIG_URL is not set; cannot load the catalog" >&2
  exit 1
fi"""

LENIENT_CONFIG = """if [ -z "${CONFIG_URL}" ]; then
  echo "CONFIG_URL is not set; using the bundled catalog"
fi"""

STATUS_DOCKERFILE = """FROM busybox:1.36.1
COPY site /www
__STEP__
COPY start.sh /start.sh
EXPOSE 8080
CMD ["sh", "/start.sh"]
"""

STATUS_START = """#!/bin/sh
echo "status page starting in ${DEPLOYONE_ENVIRONMENT:-local}"
echo "upstream token: ${STATUS_TOKEN:-none}"
exec httpd -f -v -p 8080 -h /www
"""


def _status(version: str, *, require_json: bool, with_json: bool) -> dict[str, str]:
    step = (
        'RUN test -f /www/status.json || (echo "site/status.json is missing: run make assets before committing" >&2; exit 1)'
        if require_json
        else ""
    )
    files = {
        "Dockerfile": STATUS_DOCKERFILE.replace("__STEP__", step),
        "start.sh": STATUS_START,
        "site/index.html": f"<!doctype html><title>Northwind status</title><h1>All systems operational</h1><p>status page v{version}</p>\n",
        "site/healthz": "ok\n",
    }
    if with_json:
        files["site/status.json"] = '{"api": "operational", "checkout": "operational"}\n'
    return files


SAMPLES: dict[str, list[tuple[str, dict[str, str]]]] = {
    "northwind/storefront": [
        ("Initial storefront", _storefront("1.0.0")),
        ("Add the autumn sale banner", _storefront("1.1.0", "Autumn sale: 20% off everything")),
        (
            "Read the catalog from CONFIG_URL",
            _storefront("1.2.0", "Autumn sale: 20% off everything", STRICT_CONFIG),
        ),
        (
            "Fall back to the bundled catalog",
            _storefront("1.2.1", "Autumn sale: 20% off everything", LENIENT_CONFIG),
        ),
    ],
    "northwind/status-page": [
        ("Status page", _status("1.0.0", require_json=False, with_json=False)),
        ("Serve status.json for the API", _status("1.1.0", require_json=True, with_json=False)),
        ("Commit the generated status.json", _status("1.1.1", require_json=True, with_json=True)),
    ],
}
