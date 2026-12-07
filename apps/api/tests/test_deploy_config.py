# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deploy files stay safe and consistent (security-audit regressions). No database needed.

`yaml` is PyYAML, present in the workspace lock as a transitive dependency.
"""

import re

import yaml

from .conftest import ROOT

DEPLOY = ROOT / "deploy"


def _compose() -> dict:
    return yaml.safe_load((DEPLOY / "compose.yml").read_text())


def test_caddy_strips_the_api_prefix():
    lines = (DEPLOY / "Caddyfile").read_text().splitlines()
    caddy = "\n".join(ln for ln in lines if not ln.lstrip().startswith("#"))
    block = re.search(r"handle @api \{(.*?)\n\t\}", caddy, re.S)
    assert block and "uri strip_prefix /api" in block.group(1)
    assert "reverse_proxy api:8000" in block.group(1)
    # `handle_path` only accepts an inline path (a named matcher fails to parse), and a blanket
    # /api/* would swallow Better Auth's /api/auth/*, which belongs to the web app.
    assert re.search(r"@api path /api/v1/\*", caddy)
    assert "handle_path @" not in caddy and not re.search(r"handle_path\s+/api/\*", caddy)


def test_images_that_use_local_storage_own_the_directory():
    for app in ("api", "worker"):
        text = (ROOT / "apps" / app / "Dockerfile").read_text()
        assert "chown 1001:1001 /var/lib/lightwake/storage" in text
        assert text.index("chown 1001:1001 /var/lib/lightwake/storage") < text.index("USER 1001")


def test_mcp_gets_the_owner_connection_and_owner_email():
    env = _compose()["services"]["mcp"]["environment"]
    assert "OWNER_DATABASE_URL" in env and "OWNER_EMAIL" in env


def test_storage_defaults_to_local_with_a_volume():
    c = _compose()
    assert c["x-app-env"]["STORAGE_BACKEND"].startswith("${STORAGE_BACKEND:-local}")
    for svc in ("api", "worker"):
        assert any("/var/lib/lightwake/storage" in v for v in c["services"][svc]["volumes"])
        assert "minio-init" not in c["services"][svc]["depends_on"]
    assert "storage_data" in c["volumes"]
    cm = yaml.safe_load((DEPLOY / "kustomize/base/configmap.yaml").read_text())
    assert cm["data"]["STORAGE_BACKEND"] == "local"


def test_no_service_connects_as_the_superuser():
    services = _compose()["services"]
    for name, svc in services.items():
        env = svc.get("environment", {}) or {}
        for key in ("OWNER_DATABASE_URL", "DATABASE_URL"):
            url = str(env.get(key, ""))
            assert "://lightwake:" not in url, (name, key)
    owner_urls = [
        s["environment"]["OWNER_DATABASE_URL"]
        for s in services.values()
        if "OWNER_DATABASE_URL" in (s.get("environment") or {})
    ]
    assert owner_urls and all("lightwake_owner:" in u for u in owner_urls)
    env_example = (DEPLOY / ".env.example").read_text()
    assert "POSTGRES_ADMIN_PASSWORD" in env_example and "POSTGRES_OWNER_PASSWORD" in env_example
    assert "lightwake_owner" in (ROOT / ".env.example").read_text()
    dev = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    for name in ("api", "mcp", "worker"):
        assert "lightwake_owner" in dev["services"][name]["environment"]["OWNER_DATABASE_URL"]


def test_owner_role_is_not_a_superuser_but_bypasses_rls():
    for path in ("init-roles.sql", "init-roles.sh"):
        text = (DEPLOY / "postgres" / path).read_text()
        owner_line = next(ln for ln in text.splitlines() if "CREATE ROLE lightwake_owner" in ln)
        assert "NOSUPERUSER" in owner_line and " BYPASSRLS" in owner_line
        assert "NOBYPASSRLS" in next(
            ln for ln in text.splitlines() if "CREATE ROLE lightwake_app" in ln
        )
        assert "OWNER TO lightwake_owner" in text


def test_init_script_never_interpolates_passwords_into_sql():
    sh = (DEPLOY / "postgres" / "init-roles.sh").read_text()
    assert "<<'SQL'" in sh  # quoted heredoc: the shell expands nothing
    assert "PASSWORD :'app_pw'" in sh and "PASSWORD :'owner_pw'" in sh
    assert not re.search(r"PASSWORD\s+'\$\{", sh)


def test_every_network_policy_ingress_rule_has_a_source():
    text = (DEPLOY / "kustomize/base/networkpolicy.yaml").read_text()
    for doc in yaml.safe_load_all(text):
        for rule in doc["spec"].get("ingress", []):
            assert rule.get("from"), f"{doc['metadata']['name']}: ingress rule without `from`"


def test_web_image_is_built_from_its_dockerfile():
    text = (DEPLOY / "compose.yml").read_text()
    assert "lightwake-web" in text
    assert (DEPLOY.parent / "apps/web/Dockerfile").is_file()


def test_pods_get_no_service_link_env_vars():
    # A Service named `mcp` makes Kubernetes inject MCP_PORT=tcp://<ip>:8001 into every pod of the
    # namespace, which pydantic reads as the integer setting `mcp_port` and the MCP crashes at start.
    for name in ("api", "mcp", "web", "worker", "migrate-job"):
        doc = yaml.safe_load((DEPLOY / f"kustomize/base/{name}.yaml").read_text())
        assert doc["spec"]["template"]["spec"].get("enableServiceLinks") is False, name


def test_internal_routes_are_never_public():
    """`/internal/*` (the admission check of the web's sign-up hook, the sign-in mail it renders)
    answers whether an email could join, so no public route may reach it: the API only gets
    `/api/v1/*` and `/api/healthz`."""
    lines = (DEPLOY / "Caddyfile").read_text().splitlines()
    caddy = "\n".join(ln for ln in lines if not ln.lstrip().startswith("#"))
    matcher = re.search(r"@api path (.*)", caddy)
    assert matcher and matcher.group(1).split() == ["/api/v1/*", "/api/healthz"]
    assert "/internal" not in caddy
    for overlay in ("pro", "example"):
        path = DEPLOY / f"kustomize/overlays/{overlay}/httproute.yaml"
        if not path.exists():
            continue
        for route in yaml.safe_load_all(path.read_text()):
            for rule in (route or {}).get("spec", {}).get("rules", []):
                backends = [b["name"] for b in rule.get("backendRefs", [])]
                if "api" not in backends:
                    continue
                paths = [(m["path"]["type"], m["path"]["value"]) for m in rule["matches"]]
                assert paths in ([("PathPrefix", "/api/v1")], [("Exact", "/api/healthz")]), paths
