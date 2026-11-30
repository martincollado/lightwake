# SPDX-License-Identifier: AGPL-3.0-or-later
import importlib.util
from pathlib import Path
import subprocess

import pytest

_spec = importlib.util.spec_from_file_location(
    "next_version", Path(__file__).resolve().parent.parent / "next_version.py"
)
nv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nv)

CONFIG = nv.load_config()


def c(subject, body=""):
    return (subject, body)


# --- bump rules -------------------------------------------------------------------------------
def test_feat_bumps_minor():
    assert nv.next_version((0, 2, 0), [c("fix(api): x"), c("feat(web): y")]) == (0, 3, 0)


def test_fix_and_others_bump_patch():
    commits = [c("fix: a"), c("docs: b"), c("refactor(x): c"), c("perf: d"), c("chore: e")]
    assert nv.next_version((0, 2, 3), commits) == (0, 2, 4)


def test_breaking_bang_bumps_minor_before_1_0():
    assert nv.next_version((0, 2, 3), [c("fix(api)!: drop field")]) == (0, 3, 0)


def test_breaking_footer_bumps_minor_before_1_0():
    body = "details\n\nBREAKING CHANGE: renamed"
    assert nv.next_version((0, 2, 3), [c("refactor: x", body)]) == (0, 3, 0)


def test_breaking_bumps_major_from_1_0():
    assert nv.next_version((1, 4, 2), [c("feat!: new api")]) == (2, 0, 0)


def test_no_previous_tag_is_first_release():
    assert nv.next_version(None, [c("fix: a")]) == (0, 1, 0)


def test_release_commits_do_not_count():
    with pytest.raises(ValueError):
        nv.next_version((0, 2, 0), [c("chore(release): api-v0.2.0, web-v0.2.1")])


def test_nothing_to_release():
    with pytest.raises(ValueError):
        nv.next_version((0, 2, 0), [])


def test_classify_non_conventional_is_patch():
    assert nv.classify("Merge branch x") == "patch"


# --- path -> service map ----------------------------------------------------------------------
def svcs(*paths):
    return nv.services_for_paths(list(paths), CONFIG)


def test_service_order_is_rollout_order():
    assert list(CONFIG) == ["api", "mcp", "worker", "web"]


def test_shared_domain_hits_all_python_services():
    assert svcs("packages/shared-domain/src/lightwake_domain/x.py") == {"api", "mcp", "worker"}


def test_canvas_ui_hits_only_web():
    assert svcs("packages/canvas-ui/src/index.ts") == {"web"}


def test_lockfiles_split_by_ecosystem():
    assert svcs("uv.lock") == {"api", "mcp", "worker"}
    assert svcs("pyproject.toml") == {"api", "mcp", "worker"}
    assert svcs("pnpm-lock.yaml") == {"web"}
    assert svcs("pnpm-workspace.yaml") == {"web"}


def test_app_code_and_dockerfile_hit_their_own_service_only():
    assert svcs("apps/api/src/lightwake_api/main.py") == {"api"}
    assert svcs("apps/api/Dockerfile") == {"api"}
    assert svcs("apps/mcp/Dockerfile") == {"mcp"}
    assert svcs("apps/worker/Dockerfile") == {"worker"}
    assert svcs("apps/web/Dockerfile") == {"web"}
    assert svcs("apps/web/Dockerfile.dockerignore") == {"web"}


def test_root_dockerignore_hits_python_images_not_web():
    assert svcs(".dockerignore") == {"api", "mcp", "worker"}


def test_migrations_belong_to_api():
    assert svcs("apps/api/alembic/versions/0037_x.py") == {"api"}


def test_docs_and_tooling_trigger_nothing():
    assert (
        svcs(
            "docs/releases.md",
            "README.md",
            "CHANGELOG.md",
            "design/lightwake.pen",
            "deploy/compose.yml",
            "scripts/release.sh",
            "scripts/next_version.py",
            "release.toml",
            "Makefile",
            "Taskfile.yml",
            "cliff.toml",
        )
        == set()
    )


def test_the_runner_ships_inside_the_web_image():
    # apps/web/Dockerfile (stage runner-wheels) builds the wheel that the web app serves.
    assert svcs("apps/local/src/lightwake_local/__main__.py") == {"web"}
    assert svcs("scripts/build_runner_index.py") == {"web"}


def test_prefix_match_is_by_path_segment():
    assert svcs("apps/api-extra/x.py") == set()
    assert svcs("apps/webby/x.ts") == set()


def test_tests_and_taskfiles_do_not_count_as_a_change():
    assert svcs("packages/shared-domain/tests/test_x.py") == set()
    assert svcs("apps/api/tests/unit/conftest.py", "apps/web/tests/a.ts") == set()
    assert svcs("apps/api/Taskfile.yml", "packages/canvas-ui/Taskfile.yml") == set()
    # a real change next to a tests one still counts
    assert svcs("packages/shared-domain/tests/t.py", "apps/api/a.py") == {"api"}
    # `tests` only as a whole directory name
    assert svcs("apps/api/contests/a.py") == {"api"}


def test_exclude_globs():
    assert nv.excluded("a/b/tests/c/d.py", ["**/tests/**"])
    assert not nv.excluded("a/tests", ["**/tests/**"])
    assert nv.excluded("Taskfile.yml", ["**/Taskfile.yml"])
    assert not nv.excluded("a/MyTaskfile.yml", ["**/Taskfile.yml"])


def test_release_toml_excludes_what_every_image_excludes():
    assert nv.EXCLUDE == ["**/tests/**", "**/Taskfile.yml"]
    root = nv.ROOT
    for ignore in (".dockerignore", "apps/web/Dockerfile.dockerignore"):
        assert "**/tests" in (root / ignore).read_text().split(), ignore


def test_cliff_globs():
    assert nv.cliff_globs(CONFIG["web"]) == [
        "apps/web/**",
        "packages/canvas-ui/**",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "package.json",
        "apps/local/**",
        "scripts/build_runner_index.py",
    ]
    assert "apps/api/**" in nv.cliff_globs(CONFIG["api"]) and "uv.lock" in nv.cliff_globs(
        CONFIG["api"]
    )


# --- tags and baseline ------------------------------------------------------------------------
def test_parse_tag_shared_and_per_service():
    assert nv.parse_tag("v0.3.0") == (0, 3, 0)
    assert nv.parse_tag("api-v0.3.1", "api") == (0, 3, 1)
    assert nv.parse_tag("api-v0.3.1") is None
    assert nv.parse_tag("api-v0.3.1", "web") is None
    assert nv.parse_tag("v0.1.0-lightwake.23") is None


def test_baseline_is_latest_shared_tag_when_no_service_tag():
    tags = ["v0.1.0-lightwake.23", "v0.2.0", "v0.3.0", "web-v0.4.0"]
    assert nv.current_tag("api", tags) == ("v0.3.0", (0, 3, 0))


def test_service_tag_wins_and_sorts_numerically():
    tags = ["v0.3.0", "api-v0.9.0", "api-v0.10.0", "web-v0.3.1"]
    assert nv.current_tag("api", tags) == ("api-v0.10.0", (0, 10, 0))
    assert nv.current_tag("web", tags) == ("web-v0.3.1", (0, 3, 1))
    assert nv.current_tag("mcp", tags) == ("v0.3.0", (0, 3, 0))


def test_no_tag_at_all():
    assert nv.current_tag("api", []) is None


# --- plan: bump per service, forced subset, overrides -----------------------------------------
def state(commits, tag="v0.3.0", version=(0, 3, 0)):
    return nv.ServiceState(tag, version, commits)


def states(**by_service):
    return {s: by_service.get(s, state([])) for s in CONFIG}


def plan_of(entries):
    return {e.service: (nv.fmt(e.version), e.bump) for e in entries}


def test_each_service_bumps_on_its_own_commits():
    st = states(api=state([c("feat(api): x")]), web=state([c("fix(web): y")]))
    assert plan_of(nv.build_plan(st)) == {"api": ("0.4.0", "feat"), "web": ("0.3.1", "patch")}


def test_no_touching_commits_releases_nothing():
    assert nv.build_plan(states()) == []
    assert nv.build_plan(states(api=state([c("chore(release): api-v0.3.0")]))) == []


def test_service_with_own_tag_bumps_from_it():
    st = states(api=state([c("fix: z")], "api-v0.4.2", (0, 4, 2)))
    assert plan_of(nv.build_plan(st)) == {"api": ("0.4.3", "patch")}


def test_forced_subset_releases_exactly_those():
    st = states(api=state([c("feat: x")]))
    entries = nv.build_plan(st, services=["web"])
    assert plan_of(entries) == {"web": ("0.3.1", "forced")}
    assert entries[0].commits == 0


def test_forced_subset_uses_commits_when_there_are():
    st = states(web=state([c("feat(web): y")]))
    assert plan_of(nv.build_plan(st, services=["web", "api"])) == {
        "api": ("0.3.1", "forced"),
        "web": ("0.4.0", "feat"),
    }


def test_plan_order_is_rollout_order_not_input_order():
    st = states(web=state([c("fix: a")]), api=state([c("fix: b")]), mcp=state([c("fix: c")]))
    assert [e.service for e in nv.build_plan(st, services=["web", "mcp", "api"])] == [
        "api",
        "mcp",
        "web",
    ]


def test_override_sets_version_and_adds_service():
    st = states(api=state([c("fix: x")]))
    entries = nv.build_plan(st, overrides={"api": (0, 5, 0), "worker": (0, 3, 5)})
    assert plan_of(entries) == {"api": ("0.5.0", "override"), "worker": ("0.3.5", "override")}


def test_override_must_be_above_baseline():
    with pytest.raises(ValueError, match="not above"):
        nv.build_plan(states(), overrides={"api": (0, 3, 0)})


def test_override_outside_services_and_unknown_service_rejected():
    with pytest.raises(ValueError, match="outside SERVICES"):
        nv.build_plan(states(), services=["web"], overrides={"api": (0, 4, 0)})
    with pytest.raises(ValueError, match="unknown"):
        nv.build_plan(states(), services=["db"])


def test_no_baseline_at_all_first_release():
    st = states(api=nv.ServiceState(None, None, [c("fix: x")]))
    assert plan_of(nv.build_plan(st)) == {"api": ("0.1.0", "feat")}


# --- environment ------------------------------------------------------------------------------
def test_env_selection():
    assert nv.env_selection(CONFIG, {}) == (None, {})
    services, overrides = nv.env_selection(
        CONFIG, {"SERVICES": "api, web", "VERSION_API": "v0.4.0"}
    )
    assert services == ["api", "web"] and overrides == {"api": (0, 4, 0)}


def test_env_rejects_bad_input():
    with pytest.raises(ValueError, match="unknown"):
        nv.env_selection(CONFIG, {"SERVICES": "api,db"})
    with pytest.raises(ValueError, match=r"X\.Y\.Z"):
        nv.env_selection(CONFIG, {"VERSION_WEB": "1.2"})
    with pytest.raises(ValueError, match="VERSION is gone"):
        nv.env_selection(CONFIG, {"VERSION": "0.4.0"})


# --- compatibility guard ----------------------------------------------------------------------
def test_warns_when_web_ships_without_pending_api():
    assert nv.compat_warnings({"web"}, {"api", "web"})
    assert not nv.compat_warnings({"api", "web"}, {"api", "web"})
    assert not nv.compat_warnings({"web"}, {"web"})
    assert not nv.compat_warnings({"api"}, {"api"})


# --- git integration on a scratch repository --------------------------------------------------
@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    def commit(msg, *paths):
        for p in paths:
            f = tmp_path / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f.read_text() + "x\n" if f.exists() else "x\n")
        git("add", "-A")
        git("commit", "-m", msg)

    git("init", "-q")
    commit(
        "feat: everything",
        "apps/api/a.py",
        "apps/mcp/a.py",
        "apps/worker/a.py",
        "apps/web/a.ts",
        "docs/a.md",
    )
    git("tag", "-a", "v0.3.0", "-m", "v0.3.0")
    monkeypatch.setattr(nv, "ROOT", tmp_path)
    return commit, git


def test_git_plan_from_shared_baseline(repo):
    commit, _ = repo
    commit("docs: only docs", "docs/b.md", "scripts/x.sh")
    assert nv.build_plan(nv.load_states(CONFIG, "HEAD")) == []
    commit("fix(web): button", "apps/web/b.ts")
    commit("feat(domain): shared", "packages/shared-domain/x.py")
    entries = nv.build_plan(nv.load_states(CONFIG, "HEAD"))
    assert plan_of(entries) == {
        "api": ("0.4.0", "feat"),
        "mcp": ("0.4.0", "feat"),
        "worker": ("0.4.0", "feat"),
        "web": ("0.3.1", "patch"),
    }


def test_git_release_then_next_cycle_uses_service_tags(repo):
    commit, git = repo
    commit("fix(api): bug", "apps/api/b.py")
    commit("chore(release): api-v0.3.1", "apps/api/CHANGELOG.md")
    git("tag", "-a", "api-v0.3.1", "-m", "api")
    assert nv.build_plan(nv.load_states(CONFIG, "HEAD")) == []
    assert [e.service for e in nv.resume_entries(CONFIG, "HEAD")] == ["api"]
    assert nv.resume_entries(CONFIG, "HEAD")[0].base_tag == "v0.3.0"
    commit("feat(web): next", "apps/web/c.ts")
    assert plan_of(nv.build_plan(nv.load_states(CONFIG, "HEAD"))) == {"web": ("0.4.0", "feat")}
    assert nv.resume_entries(CONFIG, "HEAD") == []


def test_git_tests_only_commit_is_not_a_change(repo):
    commit, git = repo
    commit("fix(domain): tests only", "packages/shared-domain/tests/t.py", "apps/api/tests/t.py")
    commit("chore: taskfile", "apps/web/Taskfile.yml")
    assert nv.build_plan(nv.load_states(CONFIG, "HEAD")) == []
    # tests next to code: the commit counts, once
    commit("fix(api): bug", "apps/api/b.py", "apps/api/tests/t.py")
    assert plan_of(nv.build_plan(nv.load_states(CONFIG, "HEAD"))) == {"api": ("0.3.1", "patch")}
    # after the release the service stays pinned when only tests change
    commit("chore(release): api-v0.3.1", "apps/api/CHANGELOG.md")
    git("tag", "-a", "api-v0.3.1", "-m", "api")
    commit("fix(domain): more tests", "packages/shared-domain/tests/u.py")
    assert nv.build_plan(nv.load_states(CONFIG, "HEAD")) == []
