# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "ci_pipeline", Path(__file__).resolve().parent.parent / "ci_pipeline.py"
)
cp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cp)
nv = cp.nv

HEAD = "a" * 40
SRC = "b" * 40
REG = cp.REGISTRY
CONFIG = {"api": ["apps/api"], "web": ["apps/web"]}


def state(tag, version, commits=()):
    return nv.ServiceState(tag, version, [(s, "") for s in commits])


def overlay(**tags):
    body = "".join(f"  - name: {REG}/{s}\n    newTag: {t}\n" for s, t in tags.items())
    return f"apiVersion: v1\nimages:\n{body}"


# --- overlay files ----------------------------------------------------------------------------
def test_read_and_write_tags_roundtrip():
    text = overlay(api="v1.0.0", web="v2.0.0")
    assert cp.read_tags(text) == {"api": "v1.0.0", "web": "v2.0.0"}
    out = cp.write_tags(text, {"web": "v2.0.1-rc.7-abcdef0"})
    assert cp.read_tags(out) == {"api": "v1.0.0", "web": "v2.0.1-rc.7-abcdef0"}
    assert out.count("\n") == text.count("\n")


def test_write_tags_refuses_an_unknown_service():
    with pytest.raises(ValueError):
        cp.write_tags(overlay(api="v1.0.0"), {"web": "v1.0.0"})


def test_parse_pin():
    assert cp.parse_pin("v1.2.3") == cp.Pin("release", (1, 2, 3))
    assert cp.parse_pin("v1.2.3-rc.45-abcdef0") == cp.Pin("rc", (1, 2, 3), "abcdef0", 45)
    assert cp.parse_pin("v1.2.3-amd64") is None
    assert cp.parse_pin("UNSET") is None


# --- develop -> stg ---------------------------------------------------------------------------
def test_stg_pins_the_release_when_nothing_is_pending():
    states = {"api": state("api-v1.0.0", (1, 0, 0)), "web": state("web-v2.0.0", (2, 0, 0))}
    items = cp.plan_stg(states, CONFIG, {}, HEAD, 9)
    assert [(i.service, i.action, i.tag) for i in items] == [
        ("api", "pin", "v1.0.0"),
        ("web", "pin", "v2.0.0"),
    ]


def test_stg_builds_a_candidate_for_unreleased_commits():
    states = {
        "api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"]),
        "web": state("web-v2.0.0", (2, 0, 0)),
    }
    items = cp.plan_stg(states, CONFIG, {}, HEAD, 9)
    api = items[0]
    assert (api.action, api.version, api.tag, api.sha) == (
        "build",
        "1.0.1",
        "v1.0.1-rc.9-aaaaaaa",
        HEAD,
    )
    assert items[1].action == "pin"


def test_stg_reuses_the_candidate_when_its_sources_are_unchanged():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"])}
    stg = {"api": "v1.0.1-rc.3-bbbbbbb"}
    items = cp.plan_stg(states, {"api": ["apps/api"]}, stg, HEAD, 9, unchanged=lambda *_: True)
    assert (items[0].action, items[0].tag) == ("reuse", "v1.0.1-rc.3-bbbbbbb")


def test_stg_rebuilds_when_sources_changed_or_the_version_moved():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"])}
    cfg = {"api": ["apps/api"]}
    changed = cp.plan_stg(
        states, cfg, {"api": "v1.0.1-rc.3-bbbbbbb"}, HEAD, 9, unchanged=lambda *_: False
    )
    assert changed[0].action == "build"
    moved = cp.plan_stg(
        states, cfg, {"api": "v1.1.0-rc.3-bbbbbbb"}, HEAD, 9, unchanged=lambda *_: True
    )
    assert moved[0].action == "build"


def test_stg_force_builds_an_unchanged_service_as_a_patch():
    states = {"api": state("api-v1.0.0", (1, 0, 0)), "web": state("web-v2.0.0", (2, 0, 0))}
    items = cp.plan_stg(states, CONFIG, {}, HEAD, 4, force=["web"])
    assert [(i.service, i.action, i.version) for i in items] == [
        ("api", "pin", "1.0.0"),
        ("web", "build", "2.0.1"),
    ]


def test_stg_keeps_a_candidate_above_the_release_when_nothing_is_pending():
    states = {"api": state("api-v1.0.0", (1, 0, 0))}
    cfg = {"api": ["apps/api"]}
    stg = {"api": "v1.0.1-rc.3-bbbbbbb"}
    kept = cp.plan_stg(states, cfg, stg, HEAD, 9, unchanged=lambda *_: True)
    assert (kept[0].action, kept[0].tag, kept[0].version) == (
        "reuse",
        "v1.0.1-rc.3-bbbbbbb",
        "1.0.1",
    )
    changed = cp.plan_stg(states, cfg, stg, HEAD, 9, unchanged=lambda *_: False)
    assert (changed[0].action, changed[0].tag) == ("pin", "v1.0.0")
    older = cp.plan_stg(
        states, cfg, {"api": "v0.9.1-rc.3-bbbbbbb"}, HEAD, 9, unchanged=lambda *_: True
    )
    assert (older[0].action, older[0].tag) == ("pin", "v1.0.0")


# --- main -> pro ------------------------------------------------------------------------------
def promote(states, stg, pro, tags=(), unchanged=lambda *_: True):
    return cp.plan_promote(
        states, CONFIG, stg, pro, "main", set(tags), unchanged=unchanged, resolve=lambda s: SRC
    )


def test_promote_retags_the_candidate_stg_runs():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"])}
    [it] = promote(states, {"api": "v1.0.1-rc.3-bbbbbbb"}, {"api": "v1.0.0"})
    assert (it.action, it.release_tag, it.git_tag, it.src_sha, it.base_tag) == (
        "promote",
        "v1.0.1",
        "api-v1.0.1",
        SRC,
        "api-v1.0.0",
    )
    assert not it.errors


def test_promote_refuses_when_main_differs_from_what_stg_verified():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"])}
    [it] = promote(
        states, {"api": "v1.0.1-rc.3-bbbbbbb"}, {"api": "v1.0.0"}, unchanged=lambda *_: False
    )
    assert it.errors and it.action == "skip"


def test_promote_refuses_when_the_version_does_not_match_the_commits():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["feat(api): y"])}
    [it] = promote(states, {"api": "v1.0.1-rc.3-bbbbbbb"}, {"api": "v1.0.0"})
    assert it.errors


def test_promote_never_downgrades():
    states = {"api": state("api-v1.1.0", (1, 1, 0))}
    [it] = promote(states, {"api": "v1.0.0"}, {"api": "v1.1.0"})
    assert it.action == "skip" and not it.errors
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix: x"])}
    [it] = promote(states, {"api": "v1.0.1-rc.1-bbbbbbb"}, {"api": "v1.2.0"})
    assert it.errors


def test_promote_refuses_unreleased_commits_stg_has_not_seen():
    states = {"api": state("api-v1.0.0", (1, 0, 0), ["fix(api): x"])}
    [it] = promote(states, {"api": "v1.0.0"}, {"api": "v1.0.0"})
    assert it.errors


def test_promote_is_idempotent_and_can_finish_a_missing_git_tag():
    states = {"api": state("api-v1.0.1", (1, 0, 1))}
    stg = {"api": "v1.0.1-rc.3-bbbbbbb"}
    [done] = promote(states, stg, {"api": "v1.0.1"}, tags=["api-v1.0.1"])
    assert done.action == "skip" and not done.errors
    [missing] = promote(states, stg, {"api": "v1.0.1"})
    assert missing.action == "tag-only"


def test_promote_pins_a_newer_plain_release():
    states = {"web": state("web-v2.1.0", (2, 1, 0))}
    [it] = promote(states, {"web": "v2.1.0"}, {"web": "v2.0.0"})
    assert (it.action, it.release_tag) == ("pin", "v2.1.0")


# --- Artifact Registry cleanup of candidates ---------------------------------------------------
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def img(digest, tags, day, hour=0):
    return {"version": digest, "tags": tags, "createTime": f"2026-11-{day:02d}T{hour:02d}:00:00Z"}


def drops(images, pinned=(), **kw):
    return [d.tag for d in cp.plan_rc_cleanup(images, set(pinned), NOW, **kw)]


def test_ar_drops_old_candidates_but_keeps_the_newest_three():
    images = [img(f"sha256:{i}", [f"v0.1.{i}-rc.{i}-abcdef{i}"], i) for i in range(1, 8)]
    # days 1..7 are all older than 14 days from Dec 1; the three newest candidates stay
    assert sorted(drops(images)) == [f"v0.1.{i}-rc.{i}-abcdef{i}" for i in range(1, 5)]


def test_ar_keeps_young_pinned_and_recent_candidates():
    images = [
        img("sha256:a", ["v0.1.0-rc.1-aaaaaaa"], 1),
        img("sha256:b", ["v0.1.0-rc.2-bbbbbbb"], 2),
        img("sha256:c", ["v0.1.0-rc.3-ccccccc"], 20),  # young
        img("sha256:d", ["v0.1.0-rc.4-ddddddd"], 3),
        img("sha256:e", ["v0.1.0-rc.5-eeeeeee"], 4),
        img("sha256:f", ["v0.1.0-rc.6-fffffff"], 5),
    ]
    # newest three: rc.3 (day 20), rc.6 (5), rc.5 (4); rc.1 is pinned by stg
    assert sorted(drops(images, pinned={"v0.1.0-rc.1-aaaaaaa"})) == [
        "v0.1.0-rc.2-bbbbbbb",
        "v0.1.0-rc.4-ddddddd",
    ]


def test_ar_never_touches_plain_releases_and_reports_them_on_the_digest():
    images = [
        img("sha256:a", ["v0.1.0-rc.1-aaaaaaa", "v0.1.0"], 1),
        img("sha256:b", ["v0.0.9"], 1),
        img("sha256:c", None, 1),
        img("sha256:d", ["latest", "main"], 1),
    ]
    got = cp.plan_rc_cleanup(images, set(), NOW, keep_recent=0)
    assert [(d.tag, d.also_tagged) for d in got] == [("v0.1.0-rc.1-aaaaaaa", ("v0.1.0",))]


def test_ar_accepts_csv_tags_and_breaks_time_ties_by_run_number():
    images = [
        {
            "version": "sha256:a",
            "tags": "v0.1.0-rc.7-aaaaaaa,v0.1.0",
            "createTime": "2026-11-01T00:00:00Z",
        },
        {
            "version": "sha256:b",
            "tags": "v0.1.0-rc.9-bbbbbbb",
            "createTime": "2026-11-01T00:00:00Z",
        },
    ]
    assert drops(images, keep_recent=1) == ["v0.1.0-rc.7-aaaaaaa"]


def test_ar_ignores_a_boundary_young_candidate():
    just_young = {
        "version": "sha256:a",
        "tags": ["v0.1.0-rc.1-aaaaaaa"],
        "createTime": "2026-11-17T00:00:01Z",
    }
    assert drops([just_young], keep_recent=0) == []
    on_the_line = dict(just_young, createTime="2026-11-17T00:00:00Z")
    assert drops([on_the_line], keep_recent=0) == ["v0.1.0-rc.1-aaaaaaa"]


# --- verified-tree (reuse of a CI pass) -----------------------------------------------------------
TREE = "c" * 40


def marker(tree=TREE, expired=False):
    return {"name": f"verified-tree-{tree}", "expired": expired}


def test_verified_tree_match():
    assert cp.verified_tree(TREE, {"artifacts": [marker("d" * 40), marker()]})


def test_verified_tree_no_match():
    assert not cp.verified_tree(TREE, {"artifacts": [marker("d" * 40)]})
    assert not cp.verified_tree(TREE, {"total_count": 0, "artifacts": []})


def test_verified_tree_expired():
    assert not cp.verified_tree(TREE, {"artifacts": [marker(expired=True)]})
    assert not cp.verified_tree(TREE, {"artifacts": [{"name": f"verified-tree-{TREE}"}]})


@pytest.mark.parametrize(
    "data", [None, [], "x", {}, {"artifacts": None}, {"artifacts": ["x", None, 3]}]
)
def test_verified_tree_malformed(data):
    assert not cp.verified_tree(TREE, data)


@pytest.mark.parametrize("tree", ["", "abc", "g" * 40, TREE.upper(), None])
def test_verified_tree_bad_tree(tree):
    assert not cp.verified_tree(tree, {"artifacts": [marker(tree or "")]})


def test_verified_tree_cli(tmp_path, capsys):
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps({"artifacts": [marker()]}))
    bad.write_text("not json")
    assert cp.main(["verified-tree", "--tree", TREE, "--artifacts", str(good)]) == 0
    assert capsys.readouterr().out.strip() == "true"
    assert cp.main(["verified-tree", "--tree", TREE, "--artifacts", str(bad)]) == 0
    assert capsys.readouterr().out.strip() == "false"
    assert cp.main(["verified-tree", "--tree", TREE, "--artifacts", str(tmp_path / "none")]) == 0
    assert capsys.readouterr().out.strip() == "false"


# --- tests-only changes, on a real repository ---------------------------------------------------
@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    def git(*args):
        return cp._git("-c", "user.email=t@t", "-c", "user.name=t", *args).stdout.strip()

    def commit(msg, *paths):
        for p in paths:
            f = tmp_path / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f.read_text() + "x\n" if f.exists() else "x\n")
        git("add", "-A")
        git("commit", "-m", msg)
        return git("rev-parse", "HEAD")

    monkeypatch.setattr(nv, "ROOT", tmp_path)
    git("init", "-q")
    commit("feat: all", "apps/api/a.py", "apps/web/a.ts")
    git("tag", "-a", "v0.3.0", "-m", "v0.3.0")
    return commit, git


def test_a_tests_only_fix_after_an_rc_keeps_the_rc_and_promotes(git_repo):
    commit, git = git_repo
    cfg = {"api": ["apps/api"], "web": ["apps/web"]}
    rc_sha = commit("fix(api): bug", "apps/api/b.py")
    short = rc_sha[:7]
    stg = {"api": f"v0.3.1-rc.4-{short}", "web": "v0.3.0"}
    tests_sha = commit("fix(api): tests only", "apps/api/tests/t.py", "apps/api/Taskfile.yml")
    states = nv.load_states(cfg, "HEAD")
    items = {i.service: i for i in cp.plan_stg(states, cfg, stg, tests_sha, 5)}
    assert items["api"].action == "reuse" and items["api"].tag == stg["api"]
    assert items["web"].action == "pin"
    promo = cp.plan_promote(states, cfg, stg, {"api": "v0.3.0", "web": "v0.3.0"}, "HEAD", set())
    api = next(i for i in promo if i.service == "api")
    assert api.errors == [] and api.action == "promote" and api.version == "0.3.1"


def test_a_tests_only_fix_after_a_release_builds_nothing(git_repo):
    commit, git = git_repo
    cfg = {"api": ["apps/api"], "web": ["apps/web"]}
    commit("fix(api): bug", "apps/api/b.py")
    commit("chore(release): api-v0.3.1", "apps/api/CHANGELOG.md")
    git("tag", "-a", "api-v0.3.1", "-m", "api")
    head = commit("fix(api): tests only", "apps/api/tests/t.py")
    states = nv.load_states(cfg, "HEAD")
    items = cp.plan_stg(states, cfg, {}, head, 6)
    assert [(i.service, i.action, i.tag) for i in items] == [
        ("api", "pin", "v0.3.1"),
        ("web", "pin", "v0.3.0"),
    ]
