"""The ``deployone`` command: every service and admin task in one entry point.

deployone serve          the dashboard API
deployone gateway        the agent gateway (the only surface server agents talk to)
deployone worker         the build and release worker (deployone/worker.py)
deployone migrate        apply database migrations
deployone revision -m    autogenerate a migration from the models
deployone create-admin   create or reset an instance administrator
deployone seed           the demo organization, with real servers, builds and releases
deployone openapi        print the OpenAPI document as YAML
deployone mockgithub     the local GitHub stand-in (API and git over HTTP) for demo and tests
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from deployone.core.config import Settings


def _settings() -> Settings:
    from deployone.core.config import get_settings

    return get_settings()


def _uvicorn(target: str, args: argparse.Namespace, *, factory: bool) -> None:
    import uvicorn

    uvicorn.run(
        target,
        factory=factory,
        host=args.host,
        port=args.port,
        workers=1,  # one process per container: metrics and in-process state stay exact
        proxy_headers=True,
        forwarded_allow_ips=_settings().forwarded_allow_ips,
        access_log=False,
        log_config=None,
        timeout_graceful_shutdown=30,
        ws_max_size=1_000_000,
    )


def _serve(args: argparse.Namespace) -> None:
    _uvicorn("deployone.main:create_app", args, factory=True)


def _gateway(args: argparse.Namespace) -> None:
    _uvicorn("deployone.gateway.app:create_gateway_app", args, factory=True)


def _mockgithub(args: argparse.Namespace) -> None:
    _uvicorn("deployone.mockgithub.app:create_app", args, factory=True)


def _worker(_: argparse.Namespace) -> None:
    from deployone.worker import main

    asyncio.run(main())


def _migrate(_: argparse.Namespace) -> None:
    from deployone.migrations.runner import upgrade

    upgrade(_settings().database_url)
    print("migrations applied")


def _revision(args: argparse.Namespace) -> None:
    from deployone.migrations.runner import revision

    revision(_settings().database_url, args.message)


async def _create_admin(email: str, name: str, password: str) -> None:
    from deployone.audit.service import Actor
    from deployone.core.db import Database, import_all_models
    from deployone.core.security import hash_password, password_problems
    from deployone.orgs import service as orgs
    from deployone.orgs.models import User

    if problems := password_problems(password):
        sys.exit("password needs " + ", ".join(problems))
    import_all_models()
    db = Database(_settings().database_url, pool_size=1, max_overflow=0)
    try:
        async with db.sessionmaker() as session:
            existing = await orgs.user_by_email(session, email)
            if existing:
                existing.role = "admin"
                existing.password_hash = hash_password(password)
                existing.disabled = False
                existing.session_version += 1
                print(f"updated {email} (admin)")
            else:
                user = User(
                    email=email.lower(),
                    name=name,
                    role="admin",
                    password_hash=hash_password(password),
                )
                session.add(user)
                await session.flush()
                await orgs.create_for(
                    session, user, f"{name}'s organization", Actor(user.id, user.email, "admin")
                )
                print(f"created {email} (admin)")
            await session.commit()
    finally:
        await db.dispose()


def _admin(args: argparse.Namespace) -> None:
    password = _settings().admin_password or getpass.getpass("Password: ")
    asyncio.run(_create_admin(args.email, args.name, password))


def _seed(_: argparse.Namespace) -> None:
    from deployone.demo.seed import run

    asyncio.run(run())


def _openapi(_: argparse.Namespace) -> None:
    from deployone.openapi import spec, to_yaml

    sys.stdout.write(to_yaml(spec()))


def _server(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    fn: object,
    help_: str,
    default_port: int,
) -> None:
    p = sub.add_parser(name, help=help_)
    p.add_argument("--host", default="0.0.0.0")  # noqa: S104 containers listen on all interfaces
    p.add_argument(
        "--port", type=int, default=None, help=f"default: PORT for serve, else {default_port}"
    )
    p.set_defaults(fn=fn, default_port=default_port)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="deployone", description="Euron Open DeployOne")
    sub = parser.add_subparsers(dest="command", required=True)
    _server(sub, "serve", _serve, "the dashboard API", 8080)
    _server(sub, "gateway", _gateway, "the agent gateway", 8081)
    _server(sub, "mockgithub", _mockgithub, "the local GitHub stand-in", 6251)
    sub.add_parser("worker", help="the build and release worker").set_defaults(fn=_worker)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(fn=_migrate)
    p = sub.add_parser("revision", help="autogenerate a migration from the models")
    p.add_argument("-m", "--message", required=True)
    p.set_defaults(fn=_revision)
    p = sub.add_parser("create-admin", help="create or reset an instance administrator")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Admin")
    p.set_defaults(fn=_admin)
    sub.add_parser(
        "seed", help="the demo organization with real builds and releases (idempotent)"
    ).set_defaults(fn=_seed)
    sub.add_parser("openapi", help="print the OpenAPI document as YAML").set_defaults(fn=_openapi)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    if getattr(args, "port", "absent") is None:
        args.port = _settings().port if args.command == "serve" else args.default_port
    args.fn(args)


if __name__ == "__main__":
    main()
