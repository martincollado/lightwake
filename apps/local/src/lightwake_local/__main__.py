# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lightwake runner: DaVinci Resolve and ffmpeg on your Mac. Dry-run by default; `--execute` does real work."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import getpass
import json
import os
from pathlib import Path
import sys
from typing import Any

import httpx

from lightwake_local import config
from lightwake_local import conform as conform_mod
from lightwake_local import rushes as rushes_mod
from lightwake_local.client import RunnerClient
from lightwake_local.package import PackageManifest, build_plan
from lightwake_local.resolve import RealResolve, ResolveUnavailableError
from lightwake_local.runner import Runner, RunnerError


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--execute", action="store_true", help="really run (default is a dry-run)")
    p.add_argument("--api-url", default=os.environ.get("LIGHTWAKE_API_URL"))
    p.add_argument("--ffmpeg", default="ffmpeg")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lightwake-local", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    lg = sub.add_parser(
        "login",
        help="connect this Mac to your Lightwake (saves the address and a token)",
        description=(
            "Saves the instance address and a personal token (Cuenta > Tokens del MCP in the web app) "
            "in your config folder, so the other commands need no flags or variables. The token "
            "is asked for without echo, or read from LIGHTWAKE_TOKEN; it is never a flag."
        ),
    )
    lg.add_argument(
        "--server", help="the address of your instance, e.g. https://lightwake.example.org"
    )
    lg.add_argument("--api-url", help="API base, only if it is not <server>/api")
    lg.add_argument("--no-verify", action="store_true", help="save without calling the server")
    sub.add_parser("logout", help="forget the saved address and token")
    r = sub.add_parser("resolve", help="build the animatic (steps 1-9 of README 9.2)")
    r.add_argument("steps", nargs="*", help="steps to run (e.g. 1 2 2b); default: all")
    r.add_argument("--package", required=True, help="manifest JSON file or package id")
    r.add_argument("--workdir", default="./lightwake-work", help="where intermediates are written")
    _common(r)
    r.add_argument("--template", default=os.environ.get("LIGHTWAKE_RESOLVE_TEMPLATE"))
    r.add_argument(
        "--no-report", action="store_true", help="do not upload the report or the reference mix"
    )

    ru = sub.add_parser("rushes", help="stills of the takes in a folder or in Resolve markers")
    ru.add_argument("--package", help="resolve package id or manifest file (names the project)")
    ru.add_argument("--project", help="project slug (instead of --package)")
    src = ru.add_mutually_exclusive_group(required=True)
    src.add_argument("--folder", help="a folder of video files, one take each")
    src.add_argument("--markers", help="markers exported from Resolve, as JSON")
    src.add_argument("--resolve", action="store_true", help="read the media pool clip markers")
    ru.add_argument("--workdir", default="./lightwake-work")
    ru.add_argument("--ffprobe", default="ffprobe")
    ru.add_argument("--template", default=os.environ.get("LIGHTWAKE_RESOLVE_TEMPLATE"))
    _common(ru)

    co = sub.add_parser("conform", help="a Resolve timeline of the takes in montage order")
    co.add_argument("--package", required=True, help="conform package id or manifest JSON file")
    co.add_argument("--timeline", help="timeline name (default: Montage <package>)")
    co.add_argument("--ffprobe", default="ffprobe")
    co.add_argument("--template", default=os.environ.get("LIGHTWAKE_RESOLVE_TEMPLATE"))
    _common(co)
    return p


def _env_token() -> str:
    return (os.environ.get("LOCAL_RUNNER_TOKEN") or os.environ.get("LIGHTWAKE_TOKEN") or "").strip()


def _client(api_url: str | None) -> RunnerClient:
    """Flag, then environment, then what `login` saved."""
    try:
        saved = config.load()
    except config.ConfigError:
        if not (api_url and _env_token()):
            raise
        saved = None  # the flag and the environment already say everything
    url = api_url or (saved.api_url if saved else None)
    if not url:
        raise RunnerError("not connected: run `lightwake-local login --server https://<your host>`")
    return RunnerClient(url, _env_token() or (saved.token if saved else ""))


def _read_token() -> str:
    token = (os.environ.get("LIGHTWAKE_TOKEN") or "").strip()
    if token:
        return token
    if not sys.stdin.isatty():
        raise RunnerError(
            "no terminal to ask the token on: set LIGHTWAKE_TOKEN for this one command"
        )
    return getpass.getpass("Token (nothing is shown as you paste it): ").strip()


def _cmd_login(args: argparse.Namespace) -> int:
    try:
        saved = config.load()
    except config.ConfigError:
        saved = None  # a damaged file must not block the command that rewrites it
    server_in = args.server or (saved.server if saved else None)
    if not server_in:
        if not sys.stdin.isatty():
            raise RunnerError("--server is required (e.g. --server https://lightwake.example.org)")
        server_in = input("Address of your Lightwake (https://...): ")
    server = config.normalize_server(server_in)
    api_url = args.api_url.rstrip("/") if args.api_url else config.api_url_for(server)
    token = _read_token()
    if not token:
        raise RunnerError("empty token")
    if not args.no_verify:
        try:
            with RunnerClient(api_url, token) as api:
                role = api.whoami().get("role", "?")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise RunnerError(
                    "the server did not accept that token. Create a new one in "
                    "Cuenta > Tokens del MCP and paste it whole (it starts with rdj_)."
                ) from exc
            raise RunnerError(f"the server answered {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise RunnerError(f"cannot reach {api_url}: {exc}") from exc
        print(f"connected to {server} as {role}")
    path = config.save(config.Connection(server, api_url, token))
    print(f"saved to {path}")
    return 0


def _cmd_logout() -> int:
    print("forgotten" if config.forget() else "nothing was saved")
    return 0


def _cmd_resolve(args: argparse.Namespace, client: list[RunnerClient]) -> int:
    package_id: str | None = None
    path = Path(args.package)
    if path.is_file():
        manifest = PackageManifest.model_validate(json.loads(path.read_text("utf-8")))
        api = None
    else:
        api = _client(args.api_url)
        client.append(api)
        manifest = api.get_package(args.package)
        package_id = args.package
    plan = build_plan(manifest, Path(args.workdir).resolve())
    runner = Runner(
        dry_run=not args.execute,
        ffmpeg=args.ffmpeg,
        downloader=api.download if api else None,
        resolve_factory=lambda: RealResolve(args.template),
    )
    result = runner.execute(plan, args.steps or None)
    if args.execute and api and package_id and not args.no_report:
        api.put_report(package_id, result.report(plan))
        print("report uploaded")
        mix = plan.reference_mix
        ran_step_9 = any(st["id"] == "9" and st["status"] == "done" for st in result.steps)
        if mix and ran_step_9 and Path(mix).is_file():
            try:
                api.put_mix(package_id, Path(mix))
            except httpx.HTTPStatusError as exc:
                raise RunnerError(
                    f"the report was uploaded but the reference mix was not "
                    f"(server answered {exc.response.status_code})"
                ) from exc
            print("reference mix uploaded")
    elif not args.execute:
        print("dry-run: nothing was written. Re-run with --execute to apply.")
    return 0


def _cmd_rushes(args: argparse.Namespace, client: list[RunnerClient]) -> int:
    dry = not args.execute
    project: str | None = args.project
    api: RunnerClient | None = None
    if not project:
        if not args.package:
            raise RunnerError("give --package or --project")
        path = Path(args.package)
        if path.is_file():
            project = PackageManifest.model_validate(json.loads(path.read_text("utf-8"))).project
        else:
            api = _client(args.api_url)
            client.append(api)
            project = api.get_package(args.package).project
        if not project:
            raise RunnerError("the package does not name its project; pass --project")
    probe = None if dry else rushes_mod.make_probe(args.ffprobe)
    if args.folder:
        # absolute: the instance keeps source_ref and conform reads it from any directory
        takes = rushes_mod.scan_folder(Path(args.folder).expanduser().resolve(), probe)
    elif args.markers:
        takes = rushes_mod.load_markers_file(Path(args.markers))
    else:
        takes = rushes_mod.takes_from_resolve(RealResolve(args.template))
    if not takes:
        raise RunnerError("no takes found")
    result = rushes_mod.extract_stills(
        takes, Path(args.workdir).resolve(), dry_run=dry, ffmpeg=args.ffmpeg
    )
    if dry:
        print(f"dry-run: {len(takes)} takes for '{project}'; nothing was written or uploaded.")
        print("Re-run with --execute to take the stills and upload them.")
        return 0
    api = api or _client(args.api_url)
    if api not in client:
        client.append(api)
    totals: dict[str, Any] = {"created": 0, "updated": 0, "unmatched_shots": []}
    for chunk in rushes_mod.chunks(takes):
        out = api.put_rushes(project, [t.as_report() for t in chunk], result.stills)
        totals["created"] += out["created"]
        totals["updated"] += out["updated"]
        totals["unmatched_shots"] += [
            s for s in out["unmatched_shots"] if s not in totals["unmatched_shots"]
        ]
    print(f"uploaded {totals['created']} new and {totals['updated']} known takes")
    if totals["unmatched_shots"]:
        print(f"shots not found in the project: {', '.join(totals['unmatched_shots'])}")
    return 0


def _cmd_conform(args: argparse.Namespace, client: list[RunnerClient]) -> int:
    dry = not args.execute
    path = Path(args.package)
    if path.is_file():
        data = json.loads(path.read_text("utf-8"))
    else:
        api = _client(args.api_url)
        client.append(api)
        data = api.get_conform(args.package)
    manifest = conform_mod.parse_manifest(data)
    conform_mod.run_conform(
        manifest,
        dry_run=dry,
        resolve_factory=lambda: RealResolve(args.template),
        probe=None if dry else rushes_mod.make_probe(args.ffprobe),
        name=args.timeline,
    )
    if dry:
        print("dry-run: nothing was written. Re-run with --execute to apply.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    client: list[RunnerClient] = []  # opened by the command, closed here
    try:
        match args.command:
            case "login":
                return _cmd_login(args)
            case "logout":
                return _cmd_logout()
            case "resolve":
                return _cmd_resolve(args, client)
            case "rushes":
                return _cmd_rushes(args, client)
            case _:
                return _cmd_conform(args, client)
    except (RunnerError, ResolveUnavailableError, config.ConfigError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        for c in client:
            c.close()


if __name__ == "__main__":
    raise SystemExit(main())
