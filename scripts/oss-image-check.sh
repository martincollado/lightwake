#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Checks a BUILT image (not the source tree): the Community image must carry nothing of the private
# Cloud / Enterprise editions, no secret and no value of the instance that built it.
#
#   scripts/oss-image-check.sh <image-ref>          the image must be in the local Docker daemon
#
# Optional: OSS_DENYLIST_FILE=<file>  one term per line ('#' comments), matched case-insensitively.
#   The list of instance values lives OUTSIDE every repository (a secret of the private build
#   repository); it is never committed. Without it only the generic checks run.
# Optional: OSS_FORBID_NAMES="a b c"  extra forbidden path-segment names (added to the built-in list).
#
# What it checks:
#   1 the image runs as a non-root user;
#   2 the environment, the labels and the build history carry no secret-looking value;
#   3 the filesystem has no Cloud/EE/back-office/billing code (by path and by package name), no
#     .env/.git/key files, and no secret pattern or instance hostname in the application files
#     (the installed third-party packages are skipped for the content scan, not for the names).
# Exit 0 = clean, 1 = findings (listed), 2 = usage.
set -euo pipefail
IMG="${1:-}"
[ -n "$IMG" ] || { echo "usage: $0 <image-ref>" >&2; exit 2; }

work=$(mktemp -d)
cid=""
cleanup() { [ -z "$cid" ] || docker rm -f "$cid" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

docker inspect "$IMG" > "$work/inspect.json"
docker history --no-trunc --format '{{.CreatedBy}}' "$IMG" > "$work/history.txt"
cid=$(docker create "$IMG" true)
mkdir "$work/fs"
docker export "$cid" | tar -x -C "$work/fs" --no-same-owner --no-same-permissions 2>/dev/null || true

# no `exec`: the EXIT trap must still remove the container and the temp dir
python3 -I - "$work" <<'PY'
import json, os, re, sys, unicodedata

work = sys.argv[1]
fs = os.path.join(work, "fs")
findings: list[str] = []

def bad(msg: str) -> None:
    findings.append(msg)

def norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()

# ---- 1 user, 2 env / labels / history -------------------------------------------------------
cfg = json.load(open(os.path.join(work, "inspect.json")))[0]["Config"]
user = (cfg.get("User") or "").strip()
if user in ("", "0", "root") or user.startswith(("0:", "root:")):
    bad(f"image runs as root (Config.User={user!r})")

SECRET_NAME = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)", re.I)
SAFE_NAME = re.compile(r"(_FILE|_PATH|_DIR|_URL|_ID)$|^(PYTHON|PIP|UV|NODE|PNPM|NPM|COREPACK)", re.I)
for kv in cfg.get("Env") or []:
    name, _, val = kv.partition("=")
    if SECRET_NAME.search(name) and val and not SAFE_NAME.search(name):
        bad(f"environment variable {name} has a baked value")
for k, v in (cfg.get("Labels") or {}).items():
    if SECRET_NAME.search(k) and v:
        bad(f"label {k} looks like a secret")

PATTERNS = {
    "Stripe key": re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[0-9A-Za-z]{10,}"),
    "Stripe webhook secret": re.compile(r"\bwhsec_[0-9A-Za-z]{10,}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA(?!IOSFODNN7EXAMPLE)[0-9A-Z]{16}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "GitHub token": re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[0-9A-Za-z_]{20,}"),
    "Slack token": re.compile(r"\bxox[abpr]-[0-9A-Za-z-]{10,}"),
    "Anthropic/OpenAI key": re.compile(r"\bsk-(?:ant-)?[0-9A-Za-z_\-]{32,}"),
    "instance host": re.compile(r"[\w.-]+\.pkg\.dev/|\bgcr\.io/[\w-]+/|[\w-]+@[\w-]+\.iam\.gserviceaccount\.com"),
}
hist = open(os.path.join(work, "history.txt"), encoding="utf-8", errors="replace").read()
for label, rx in PATTERNS.items():
    if rx.search(hist):
        bad(f"build history: {label}")
if re.search(r"\bARG\s+\w*(KEY|SECRET|TOKEN|PASSWORD)\w*=\S+", hist, re.I):
    bad("build history: an ARG with a secret-looking name has a value")

# ---- 3 filesystem ----------------------------------------------------------------------------
FORBID = {"ee", "aerset-cloud", "aerset_cloud", "lightwake_ee", "lightwake-ee", "lightwake_cloud",
          "lightwake-cloud", "backoffice", "backoffice-api", "backoffice-web", "agent-admin",
          "agent_admin", "stripe", ".git", ".env", "secrets", "private"}
FORBID |= set(os.environ.get("OSS_FORBID_NAMES", "").split())
FORBID_DIST = re.compile(r"^(stripe|aerset[_-]cloud|lightwake[_-](?:ee|cloud))-[\d.]+\.(dist|egg)-info$", re.I)
SKIP_ROOTS = ("proc", "sys", "dev", "usr/share", "usr/lib", "lib", "var/lib/dpkg", "var/cache", "etc/ssl", "usr/local/lib/node_modules")
SKIP_CONTENT = re.compile(r"(^|/)(site-packages|node_modules|dist-packages)(/|$)|(^|/)\.venv(/|$)|(^|/)venv(/|$)")
KEYFILE = re.compile(r"(^|/)(id_rsa|id_ed25519|.*\.(pem|key|p12|pfx|jks|kdbx))$", re.I)
CA_OK = re.compile(r"(^|/)(certifi|ca-certificates|ssl[\d.]*|certs|pip/_vendor)/")

deny: list[str] = []
dl = os.environ.get("OSS_DENYLIST_FILE")
if dl and os.path.isfile(dl):
    for raw in open(dl, encoding="utf-8"):
        t = raw.strip()
        if t and not t.startswith(("#", "re:")):
            deny.append(norm(t))

for root, dirs, files in os.walk(fs):
    rel_root = os.path.relpath(root, fs)
    rel_root = "" if rel_root == "." else rel_root
    if any(rel_root == s or rel_root.startswith(s + "/") for s in SKIP_ROOTS):
        dirs[:] = []
        continue
    for d in list(dirs):
        rel = f"{rel_root}/{d}".lstrip("/")
        if d in FORBID or FORBID_DIST.match(d):
            # `private`/`secrets` inside third-party packages are theirs, not ours
            if SKIP_CONTENT.search(rel) and d in ("private", "secrets", "ee"):
                continue
            bad(f"forbidden directory in the image: /{rel}")
            dirs.remove(d)
    for f in files:
        rel = f"{rel_root}/{f}".lstrip("/")
        full = os.path.join(root, f)
        if f in (".env", ".git") or f.startswith(".env."):
            bad(f"forbidden file in the image: /{rel}")
            continue
        if KEYFILE.search(rel) and not CA_OK.search(rel) and not SKIP_CONTENT.search(rel):
            bad(f"key or certificate file in the image: /{rel}")
        if os.path.islink(full) or SKIP_CONTENT.search(rel):
            continue
        try:
            if os.path.getsize(full) > 8_000_000:
                continue
            data = open(full, "rb").read()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        for label, rx in PATTERNS.items():
            if rx.search(text):
                bad(f"{label} in /{rel}")
        if deny:
            nt = norm(text)
            for t in deny:
                if t in nt:
                    bad(f"denylisted instance value in /{rel}")  # the term itself is never printed
                    break

if findings:
    print("oss-image-check: FAILED")
    for m in sorted(set(findings)):
        print(f"  - {m}")
    sys.exit(1)
print("oss-image-check: clean (user, env, history, filesystem)")
PY
