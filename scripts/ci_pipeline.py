# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decisions of the branch-driven CI/CD (ADR-041, docs/releases.md). Stdlib only: it runs on the bare runner.

`develop` -> stg builds release candidates; `main` -> pro PROMOTES the very image stg verified
(re-tag, never rebuild). The versions come from scripts/next_version.py; this file decides, from the
image tags pinned in the two GitOps overlays and the git history, what each pipeline must do.

Image tags (never overwritten):
  vX.Y.Z                      a release (what pro runs)
  vX.Y.Z-rc.<run>-<sha7>      a release candidate built from commit <sha7> of develop; the image is
                              built with APP_VERSION=X.Y.Z (so promoting it needs no rebuild and its
                              healthz already reports the final version)

Usage:
  ci_pipeline.py stg-plan     --stg FILE --run N [--force api,web]   JSON plan for develop
  ci_pipeline.py promote-plan --stg FILE --pro FILE [--ref HEAD]     JSON plan for main (exit 1 on a guard)
  ci_pipeline.py set-tags     --file FILE svc=tag ...                  edit `newTag` in an overlay
  ci_pipeline.py get-tags     --file FILE                              JSON service -> tag
  ci_pipeline.py ar-plan      --service S --images FILE --stg FILE --pro FILE   rc tags to delete (JSON)
  ci_pipeline.py verified-tree --tree T --artifacts FILE   prints true/false: did CI already pass on tree T
"""

import argparse
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("next_version", _HERE / "next_version.py")
nv = importlib.util.module_from_spec(_spec)
sys.modules["next_version"] = nv
_spec.loader.exec_module(nv)

REGISTRY = os.environ.get("REGISTRY", "registry.example.com/lightwake")
RC = re.compile(r"^v(\d+)\.(\d+)\.(\d+)-rc\.(\d+)-([0-9a-f]{7,40})$")
RELEASE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
Version = tuple[int, int, int]


@dataclass(frozen=True)
class Pin:
    """What an overlay says about one service."""

    kind: str  # rc | release
    version: Version
    sha: str | None = None  # rc only
    run: int | None = None  # rc only


def parse_pin(tag: str) -> Pin | None:
    if m := RC.match(tag):
        return Pin("rc", (int(m[1]), int(m[2]), int(m[3])), m[5], int(m[4]))
    if m := RELEASE.match(tag):
        return Pin("release", (int(m[1]), int(m[2]), int(m[3])))
    return None


def rc_tag(version: Version, run: int, sha: str) -> str:
    return f"v{nv.fmt(version)}-rc.{run}-{sha[:7]}"


# --- overlay files ----------------------------------------------------------------------------
def read_tags(text: str, registry: str = REGISTRY) -> dict[str, str]:
    """`images:` block of a kustomization -> {service: newTag}."""
    out: dict[str, str] = {}
    name = None
    for line in text.splitlines():
        if m := re.match(rf"^\s*- name: {re.escape(registry)}/([\w-]+)\s*$", line):
            name = m[1]
        elif name and (m := re.match(r"^\s*newTag:\s*(\S+)\s*$", line)):
            out[name] = m[1]
            name = None
    return out


def write_tags(text: str, tags: dict[str, str], registry: str = REGISTRY) -> str:
    lines = text.splitlines(keepends=True)
    name = None
    done: set[str] = set()
    for i, line in enumerate(lines):
        if m := re.match(rf"^\s*- name: {re.escape(registry)}/([\w-]+)\s*$", line):
            name = m[1]
        elif name and re.match(r"^\s*newTag:", line):
            if name in tags:
                indent = re.match(r"^\s*", line)[0]
                lines[i] = f"{indent}newTag: {tags[name]}\n"
                done.add(name)
            name = None
    missing = set(tags) - done
    if missing:
        raise ValueError(f"no `newTag` for {', '.join(sorted(missing))} in the overlay")
    return "".join(lines)


# --- git helpers (injectable in the pure functions) ---------------------------------------------
def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check, cwd=nv.ROOT)


def source_unchanged(sha: str, ref: str, paths: list[str]) -> bool:
    """True when `sha` exists, is an ancestor of `ref` and no service path differs between them
    (files that never reach an image, `[images] exclude` in release.toml, are not compared)."""
    if _git("cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode != 0:
        return False
    if _git("merge-base", "--is-ancestor", sha, ref, check=False).returncode != 0:
        return False
    return (
        _git("diff", "--quiet", sha, ref, "--", *nv.pathspecs(paths), check=False).returncode == 0
    )


def resolve_sha(short: str) -> str:
    return _git("rev-parse", "--verify", f"{short}^{{commit}}").stdout.strip()


# --- develop -> stg ---------------------------------------------------------------------------
@dataclass
class StgItem:
    service: str
    action: str  # build | reuse | pin
    tag: str
    version: str  # X.Y.Z the image reports
    reason: str
    sha: str = ""  # build only: the full commit to build


def plan_stg(
    states: dict[str, nv.ServiceState],
    config: dict[str, list[str]],
    stg_tags: dict[str, str],
    head: str,
    run: int,
    force: list[str] | None = None,
    unchanged: Callable[[str, str, list[str]], bool] = source_unchanged,
) -> list[StgItem]:
    """stg follows HEAD: unreleased services get a candidate, the rest sit on their release tag."""
    entries = {e.service: e for e in nv.build_plan(states)}
    if force:
        entries.update({e.service: e for e in nv.build_plan(states, force)})
    items = []
    for svc, st in states.items():
        if svc not in entries:
            if st.base_version is None:
                raise ValueError(f"{svc} has no release tag to pin stg to")
            # Never step stg back: a candidate above the release built from the same sources stays
            # (a release tag that sits on newer code than the image it names, or a forced PATCH).
            cur = parse_pin(stg_tags.get(svc, ""))
            if (
                cur
                and cur.kind == "rc"
                and cur.sha
                and cur.version > st.base_version
                and unchanged(cur.sha, head, config[svc])
            ):
                items.append(
                    StgItem(
                        svc,
                        "reuse",
                        stg_tags[svc],
                        nv.fmt(cur.version),
                        f"candidate above {st.base_tag} with the same sources: never step stg back",
                    )
                )
                continue
            v = nv.fmt(st.base_version)
            items.append(
                StgItem(svc, "pin", f"v{v}", v, f"no unreleased commits since {st.base_tag}")
            )
            continue
        e = entries[svc]
        cur = parse_pin(stg_tags.get(svc, ""))
        if (
            cur
            and cur.kind == "rc"
            and cur.version == e.version
            and cur.sha
            and unchanged(cur.sha, head, config[svc])
        ):
            items.append(
                StgItem(
                    svc,
                    "reuse",
                    stg_tags[svc],
                    nv.fmt(e.version),
                    "same sources as the candidate stg already runs",
                )
            )
            continue
        why = f"{e.commits} commit(s) since {e.base_tag or 'the start'} ({e.bump})"
        items.append(
            StgItem(svc, "build", rc_tag(e.version, run, head), nv.fmt(e.version), why, head)
        )
    return items


# --- main -> pro ------------------------------------------------------------------------------
@dataclass
class PromoteItem:
    service: str
    action: str  # promote | pin | tag-only | skip
    version: str = ""
    stg_tag: str = ""
    pro_tag: str = ""
    release_tag: str = ""  # image tag pro will run (vX.Y.Z)
    git_tag: str = ""  # annotated git tag to create (<svc>-vX.Y.Z), if not there
    src_sha: str = ""  # commit the image was built from (the git tag goes there)
    base_tag: str = ""  # previous <svc>-v* tag (changelog range, migrations diff)
    reason: str = ""
    errors: list[str] = field(default_factory=list)


def plan_promote(
    states: dict[str, nv.ServiceState],
    config: dict[str, list[str]],
    stg_tags: dict[str, str],
    pro_tags: dict[str, str],
    ref: str,
    existing_git_tags: set[str],
    unchanged: Callable[[str, str, list[str]], bool] = source_unchanged,
    resolve: Callable[[str], str] = resolve_sha,
) -> list[PromoteItem]:
    items = []
    for svc, st in states.items():
        it = PromoteItem(svc, "skip", stg_tag=stg_tags.get(svc, ""), pro_tag=pro_tags.get(svc, ""))
        items.append(it)
        stg, pro = parse_pin(it.stg_tag), parse_pin(it.pro_tag)
        if stg is None or pro is None:
            it.errors.append(f"cannot read the image tags (stg '{it.stg_tag}', pro '{it.pro_tag}')")
            continue
        n = len(nv.pending(st.commits))
        if stg.kind == "rc":
            it.version, it.src_sha = nv.fmt(stg.version), resolve(stg.sha) if stg.sha else ""
            it.release_tag = f"v{it.version}"
            it.git_tag = f"{svc}-v{it.version}"
            it.base_tag = st.base_tag or ""
            if not unchanged(it.src_sha, ref, config[svc]):
                it.errors.append(
                    f"{ref} differs from commit {it.src_sha[:7]} (the one stg's candidate was built from) "
                    f"in the paths of {svc}: stg has not verified what main would ship"
                )
                continue
            if n:
                expected = nv.next_version(st.base_version, st.commits)
                if expected != stg.version:
                    it.errors.append(
                        f"the commits since {st.base_tag} give {nv.fmt(expected)}, stg's candidate is {it.version}"
                    )
                    continue
            if stg.version < pro.version:
                it.errors.append(
                    f"stg's candidate {it.version} is below pro's {it.pro_tag}: no downgrade"
                )
                continue
            if stg.version == pro.version:
                if it.git_tag in existing_git_tags:
                    it.reason = f"pro already runs {it.release_tag}; nothing to promote"
                else:
                    it.action, it.reason = "tag-only", "pro already runs it; the git tag is missing"
                continue
            it.action = "promote"
            it.reason = f"re-tag {it.stg_tag} as {it.release_tag} (same digest) and pin pro to it"
        else:
            if n:
                it.errors.append(
                    f"{svc} has {n} unreleased commit(s) but stg runs the plain release {it.stg_tag}: "
                    "develop's stg run has not produced a candidate for them yet"
                )
                continue
            if stg.version > pro.version:
                it.action, it.version, it.release_tag = "pin", nv.fmt(stg.version), it.stg_tag
                it.reason = f"stg is on release {it.stg_tag}, pro on {it.pro_tag}"
            elif stg.version < pro.version:
                it.reason = f"stg ({it.stg_tag}) is behind pro ({it.pro_tag}): never downgrade"
            else:
                it.reason = "already the same"
    return items


# --- Artifact Registry cleanup of release candidates (ADR-041 addendum) -----------------------------
@dataclass(frozen=True)
class RcTagDrop:
    tag: str
    digest: str
    age_days: int
    also_tagged: tuple[str, ...]  # the other tags of the digest (a vX.Y.Z stays on it)
    size_bytes: int = 0  # the digest's size when the registry reports it (metadata.imageSizeBytes)


def _tag_list(raw: object) -> list[str]:
    """`gcloud artifacts docker images list --include-tags --format=json` gives a list or a CSV."""
    if isinstance(raw, str):
        return [t for t in raw.split(",") if t]
    return [str(t) for t in raw or []]


def _when(raw: str) -> datetime:
    t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def plan_rc_cleanup(
    images: list[dict],
    pinned: set[str],
    now: datetime,
    min_age_days: int = 14,
    keep_recent: int = 3,
) -> list[RcTagDrop]:
    """Release-candidate TAGS of one service that can go: only the tag, never a vX.Y.Z or a digest.

    A candidate tag is dropped when it is older than `min_age_days`, is not pinned by the stg or pro
    overlay and is not among the `keep_recent` newest candidates. A digest that also carries a plain
    release tag keeps it (promotion adds `vX.Y.Z` to the candidate's digest); one left untagged is
    collected later by the registry's own cleanup policy. `images` are the registry's rows:
    `version` (digest), `tags`, `createTime`.
    """
    rows = []
    for img in images:
        digest = img.get("version") or img.get("digest") or ""
        tags = _tag_list(img.get("tags"))
        created = _when(img.get("createTime") or img["updateTime"])
        size = int((img.get("metadata") or {}).get("imageSizeBytes") or 0)
        for tag in tags:
            if m := RC.match(tag):
                others = tuple(t for t in tags if t != tag)
                rows.append((created, int(m[4]), tag, digest, others, size))
    rows.sort(reverse=True)  # newest first; the run number breaks ties
    recent = {r[2] for r in rows[: max(keep_recent, 0)]}
    cutoff = now - timedelta(days=min_age_days)
    return [
        RcTagDrop(tag, digest, (now - created).days, others, size)
        for created, _, tag, digest, others, size in rows
        if created <= cutoff and tag not in pinned and tag not in recent
    ]


# --- reuse of a verification (deploy-stg `precheck`) -----------------------------------------------
TREE_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def verified_tree(tree: str, artifacts: object) -> bool:
    """True only if a live `verified-tree-<tree>` artifact is in `artifacts` (the Actions API JSON).

    ci.yaml's final gate publishes that marker after python and web passed on a checkout whose tree is
    <tree>. Fail-safe: anything unexpected (bad tree, malformed JSON, expired or unnamed entry) is False,
    which just means "run verify".
    """
    if not isinstance(tree, str) or not TREE_RE.match(tree):
        return False
    if not isinstance(artifacts, dict) or not isinstance(artifacts.get("artifacts"), list):
        return False
    name = f"verified-tree-{tree}"
    return any(
        isinstance(a, dict) and a.get("name") == name and a.get("expired") is False
        for a in artifacts["artifacts"]
    )


# --- CLI --------------------------------------------------------------------------------------
def _load(path: str) -> dict[str, str]:
    return read_tags(Path(path).read_text())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("stg-plan")
    p.add_argument("--stg", required=True)
    p.add_argument("--run", type=int, required=True)
    p.add_argument("--force", default="")
    p.add_argument("--ref", default="HEAD")
    p = sub.add_parser("promote-plan")
    p.add_argument("--stg", required=True)
    p.add_argument("--pro", required=True)
    p.add_argument("--ref", default="HEAD")
    p = sub.add_parser("set-tags")
    p.add_argument("--file", required=True)
    p.add_argument("pairs", nargs="+")
    p = sub.add_parser("get-tags")
    p.add_argument("--file", required=True)
    p = sub.add_parser("ar-plan")
    p.add_argument("--service", required=True)
    p.add_argument("--images", required=True, help="JSON of `gcloud artifacts docker images list`")
    p.add_argument("--stg", required=True)
    p.add_argument("--pro", required=True)
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--keep", type=int, default=3)
    p.add_argument("--now", default="", help="ISO time (tests); default: now")
    p = sub.add_parser("verified-tree")
    p.add_argument("--tree", required=True)
    p.add_argument(
        "--artifacts", required=True, help="JSON of GET /repos/{o}/{r}/actions/artifacts?name=..."
    )
    args = ap.parse_args(argv)
    try:
        if args.cmd == "verified-tree":
            try:
                data = json.loads(Path(args.artifacts).read_text())
            except OSError, ValueError:
                data = None
            print("true" if verified_tree(args.tree, data) else "false")
            return 0
        if args.cmd == "get-tags":
            print(json.dumps(_load(args.file)))
            return 0
        if args.cmd == "set-tags":
            pairs = dict(x.split("=", 1) for x in args.pairs)
            f = Path(args.file)
            f.write_text(write_tags(f.read_text(), pairs))
            return 0
        if args.cmd == "ar-plan":
            pinned = {t for f in (args.stg, args.pro) if (t := _load(f).get(args.service))}
            now = _when(args.now) if args.now else datetime.now(UTC)
            images = json.loads(Path(args.images).read_text())
            drops = plan_rc_cleanup(images, pinned, now, args.days, args.keep)
            print(json.dumps({"pinned": sorted(pinned), "drop": [asdict(d) for d in drops]}))
            return 0
        config = nv.load_config()
        head = _git("rev-parse", args.ref).stdout.strip()
        states = nv.load_states(config, args.ref)
        if args.cmd == "stg-plan":
            force = [s for s in args.force.replace(" ", "").split(",") if s]
            if bad := set(force) - set(config):
                raise ValueError(f"unknown service(s) in --force: {', '.join(sorted(bad))}")
            items = plan_stg(states, config, _load(args.stg), head, args.run, force)
            print(json.dumps([asdict(i) for i in items]))
            return 0
        tags = set(_git("tag", "--list").stdout.split())
        items = plan_promote(states, config, _load(args.stg), _load(args.pro), args.ref, tags)
        print(json.dumps([asdict(i) for i in items]))
        errs = [f"{i.service}: {e}" for i in items for e in i.errors]
        for e in errs:
            print(f"error: {e}", file=sys.stderr)
        return 1 if errs else 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
