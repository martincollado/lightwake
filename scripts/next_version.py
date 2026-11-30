# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-service release plan from conventional commits (ADR-035, supersedes the coupling of ADR-034).

Every service (api, mcp, worker, web) has its own SemVer line and its own tags
`<service>-vX.Y.Z`. The path -> service map lives in `release.toml`. A service is released when a
commit since its last tag touches its paths. Pre-1.0: a `feat` or a breaking change (`!` or a
`BREAKING CHANGE:` footer) bumps MINOR, anything else bumps PATCH. A service without a
`<service>-v*` tag starts from the latest shared `vX.Y.Z` tag (the old all-in-one releases).

Environment (read by `plan`):
  SERVICES=api,web    release exactly these services (even with no commits: a PATCH bump)
  VERSION_API=0.4.0   override one service's version (also adds it to the release set)

Usage: `python scripts/next_version.py [plan|status|paths SERVICE] [--ref HEAD]`.
  plan    TSV `service version base_tag commits bump` of the services to release, one per line,
          in rollout order; warnings on stderr; exit 1 if there is nothing to release.
  status  table per service: current tag, commits pending, proposed next version.
  paths   the git-cliff `--include-path` globs of a service, one per line.
  excludes  the `[images] exclude` globs (files that never reach an image), one per line.
"""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "release.toml"
FIRST_RELEASE = (0, 1, 0)
HEADER = re.compile(r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?:\s")
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.MULTILINE)
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
Version = tuple[int, int, int]
Commit = tuple[str, str]
Config = dict[str, list[str]]


# --- config and path mapping ------------------------------------------------------------------
def load_config(path: Path = CONFIG_FILE) -> Config:
    """Service name -> paths, in file order (the rollout order)."""
    data = tomllib.loads(path.read_text())
    return {name: list(spec["paths"]) for name, spec in data["services"].items()}


def load_exclude(path: Path = CONFIG_FILE) -> list[str]:
    """Globs of files that never reach an image (`[images] exclude`): they do not count."""
    return list(tomllib.loads(path.read_text()).get("images", {}).get("exclude", []))


EXCLUDE = load_exclude()


def glob_matches(path: str, pattern: str) -> bool:
    """Git-style glob: `**/` is any depth (also none), `/**` anything below, `*` stays in a segment."""
    rx = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"/\*\*", "/.*")
    return re.fullmatch(rx.replace(r"\*", "[^/]*"), path) is not None


def excluded(path: str, exclude: list[str] | None = None) -> bool:
    return any(glob_matches(path, g) for g in (EXCLUDE if exclude is None else exclude))


def pathspecs(paths: list[str], exclude: list[str] | None = None) -> list[str]:
    """`git log/diff -- <this>`: the service paths minus the files that never reach an image."""
    return [*paths, *(f":(exclude,glob){g}" for g in (EXCLUDE if exclude is None else exclude))]


def path_matches(path: str, prefix: str) -> bool:
    prefix = prefix.rstrip("/")
    return path == prefix or path.startswith(prefix + "/")


def services_for_paths(paths: list[str], config: Config) -> set[str]:
    """Services whose image content changes when any of `paths` changes."""
    return {
        s
        for s, prefixes in config.items()
        if any(path_matches(p, x) for p in paths if not excluded(p) for x in prefixes)
    }


def cliff_globs(paths: list[str]) -> list[str]:
    """git-cliff `--include-path` patterns: directories become `dir/**`."""
    return [p if "." in p.rsplit("/", 1)[-1] else p.rstrip("/") + "/**" for p in paths]


# --- tags and versions ------------------------------------------------------------------------
def parse_tag(tag: str, service: str | None = None) -> Version | None:
    """`vX.Y.Z` (shared, service=None) or `<service>-vX.Y.Z`."""
    prefix = f"{service}-v" if service else "v"
    if not tag.startswith(prefix):
        return None
    m = SEMVER.match(tag[len(prefix) :])
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def current_tag(service: str, tags: list[str]) -> tuple[str, Version] | None:
    """The service's own latest tag, else the latest shared `vX.Y.Z` (baseline), else None.

    Old `v0.1.0-lightwake.N` names are ignored: they are not strict SemVer.
    """
    for svc in (service, None):
        found = [(v, t) for t in tags if (v := parse_tag(t, svc))]
        if found:
            version, tag = max(found)
            return tag, version
    return None


def fmt(version: Version) -> str:
    return ".".join(map(str, version))


def is_release_commit(subject: str) -> bool:
    m = HEADER.match(subject)
    return bool(m and m["type"] == "chore" and m["scope"] == "release")


def classify(subject: str, body: str = "") -> str:
    """'major' for a breaking change, 'minor' for feat, else 'patch'."""
    m = HEADER.match(subject)
    if (m and m["bang"]) or BREAKING_FOOTER.search(body):
        return "major"
    return "minor" if m and m["type"] == "feat" else "patch"


def pending(commits: list[Commit]) -> list[Commit]:
    return [c for c in commits if not is_release_commit(c[0])]


def next_version(base: Version | None, commits: list[Commit]) -> Version:
    """Pure: `commits` are (subject, body) since `base`; `base=None` means no tag at all."""
    relevant = pending(commits)
    if not relevant:
        raise ValueError("no commits since the last release")
    if base is None:
        return FIRST_RELEASE
    kinds = {classify(*c) for c in relevant}
    major, minor, patch = base
    if "major" in kinds and major >= 1:
        return (major + 1, 0, 0)
    if kinds & {"major", "minor"}:
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


# --- the plan ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class ServiceState:
    base_tag: str | None
    base_version: Version | None
    commits: list[Commit]  # touching the service's paths since base_tag


@dataclass(frozen=True)
class Entry:
    service: str
    version: Version
    base_tag: str | None
    commits: int
    bump: str  # feat | patch | forced | override | resume


def build_plan(
    states: dict[str, ServiceState],
    services: list[str] | None = None,
    overrides: dict[str, Version] | None = None,
) -> list[Entry]:
    """Services to release, in `states` order. Pure.

    Without `services`: those with pending commits plus those with an override. With `services`:
    exactly those (a forced service without commits gets a PATCH bump).
    """
    overrides = overrides or {}
    unknown = (set(services or []) | set(overrides)) - set(states)
    if unknown:
        raise ValueError(f"unknown service(s): {', '.join(sorted(unknown))}")
    if services is not None and set(overrides) - set(services):
        raise ValueError(
            f"VERSION_<SVC> for a service outside SERVICES: {', '.join(sorted(set(overrides) - set(services)))}"
        )
    detected = {s for s, st in states.items() if pending(st.commits)}
    chosen = set(services) if services is not None else detected | set(overrides)
    plan = []
    for name, st in states.items():
        if name not in chosen:
            continue
        n = len(pending(st.commits))
        if name in overrides:
            version, bump = overrides[name], "override"
            if st.base_version and version <= st.base_version:
                raise ValueError(
                    f"VERSION_{name.upper()}={fmt(version)} is not above {fmt(st.base_version)}"
                )
        elif n:
            version = next_version(st.base_version, st.commits)
            bump = (
                "feat" if st.base_version is None or version[:2] != st.base_version[:2] else "patch"
            )
        else:
            b = st.base_version
            version, bump = (FIRST_RELEASE if b is None else (b[0], b[1], b[2] + 1)), "forced"
        plan.append(Entry(name, version, st.base_tag, n, bump))
    return plan


def compat_warnings(released: set[str], detected: set[str]) -> list[str]:
    """API contract changes must ship before (or with) the web that consumes them."""
    if "web" in released and "api" in detected and "api" not in released:
        return [
            "web is released but api has unreleased changes and is NOT in the release set: "
            "if the web depends on them it will talk to an older API; release the api first "
            "(or together, SERVICES=api,web)"
        ]
    return []


def env_selection(
    config: Config, environ: dict[str, str]
) -> tuple[list[str] | None, dict[str, Version]]:
    """`SERVICES` and `VERSION_<SVC>` from the environment."""
    if environ.get("VERSION"):
        raise ValueError(
            "VERSION is gone: versions are per service, use VERSION_API, VERSION_WEB..."
        )
    raw = environ.get("SERVICES", "").strip()
    services = [s.strip() for s in raw.split(",") if s.strip()] if raw else None
    if services is not None and (bad := set(services) - set(config)):
        raise ValueError(f"unknown service(s) in SERVICES: {', '.join(sorted(bad))}")
    overrides: dict[str, Version] = {}
    for name in config:
        value = environ.get(f"VERSION_{name.upper()}", "").strip().removeprefix("v")
        if value:
            m = SEMVER.match(value)
            if not m:
                raise ValueError(f"VERSION_{name.upper()}='{value}' is not X.Y.Z")
            overrides[name] = (int(m[1]), int(m[2]), int(m[3]))
    return services, overrides


# --- git layer --------------------------------------------------------------------------------
def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, cwd=ROOT
    ).stdout


def merged_tags(ref: str) -> list[str]:
    return _git("tag", "--merged", ref, "--list").split()


def commits_since(tag: str | None, ref: str, paths: list[str]) -> list[Commit]:
    out = _git(
        "log", "--format=%s%x1f%b%x1e", f"{tag}..{ref}" if tag else ref, "--", *pathspecs(paths)
    )
    pairs = (rec.strip("\n").split("\x1f", 1) for rec in out.split("\x1e") if rec.strip())
    return [(p[0], p[1] if len(p) > 1 else "") for p in pairs]


def load_states(config: Config, ref: str) -> dict[str, ServiceState]:
    tags = merged_tags(ref)
    states = {}
    for name, paths in config.items():
        cur = current_tag(name, tags)
        tag, version = cur if cur else (None, None)
        states[name] = ServiceState(tag, version, commits_since(tag, ref, paths))
    return states


def resume_entries(config: Config, ref: str) -> list[Entry]:
    """Services whose release tag already sits on `ref` (an interrupted release to resume)."""
    at_ref = _git("tag", "--points-at", ref).split()
    before = merged_tags(f"{ref}^")
    out = []
    for name in config:
        found = [(v, t) for t in at_ref if (v := parse_tag(t, name))]
        if found:
            version, _ = max(found)
            prev = current_tag(name, before)
            out.append(Entry(name, version, prev[0] if prev else None, 0, "resume"))
    return out


# --- CLI --------------------------------------------------------------------------------------
def cmd_plan(config: Config, ref: str) -> int:
    resumed = resume_entries(config, ref)
    if resumed:
        print("note: release tags already on this commit, resuming that release", file=sys.stderr)
        plan = resumed
    else:
        states = load_states(config, ref)
        services, overrides = env_selection(config, dict(os.environ))
        plan = build_plan(states, services, overrides)
        detected = {s for s, st in states.items() if pending(st.commits)}
        for warning in compat_warnings({e.service for e in plan}, detected):
            print(f"WARNING: {warning}", file=sys.stderr)
    for e in plan:
        print("\t".join([e.service, fmt(e.version), e.base_tag or "-", str(e.commits), e.bump]))
    return 0 if plan else 1


def cmd_status(config: Config, ref: str) -> int:
    states = load_states(config, ref)
    print(f"{'service':<8} {'current tag':<16} {'baseline':<9} {'pending':>7}  next")
    for name, st in states.items():
        n = len(pending(st.commits))
        own = st.base_tag is not None and st.base_tag.startswith(f"{name}-v")
        nxt = fmt(next_version(st.base_version, st.commits)) if n else "-"
        print(f"{name:<8} {st.base_tag or '(none)':<16} {'no' if own else 'yes':<9} {n:>7}  {nxt}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--ref", default="HEAD")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("plan")
    sub.add_parser("status")
    p = sub.add_parser("paths")
    p.add_argument("service")
    sub.add_parser("excludes")
    args = ap.parse_args(argv)
    config = load_config()
    try:
        if args.cmd == "excludes":
            print("\n".join(EXCLUDE))
            return 0
        if args.cmd == "paths":
            if args.service not in config:
                raise ValueError(f"unknown service '{args.service}'")
            print("\n".join(cliff_globs(config[args.service])))
            return 0
        return cmd_plan(config, args.ref) if args.cmd == "plan" else cmd_status(config, args.ref)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
