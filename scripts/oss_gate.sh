#!/usr/bin/env bash
# OSS gate: fails if any tracked file (or its name, or image metadata) contains
# personal references. The denylist lives OUTSIDE the repo and is never committed.
#
#   scripts/oss_gate.sh /path/to/denylist.txt
#   OSS_DENYLIST=/path/to/denylist.txt scripts/oss_gate.sh
#
# Denylist format: one term per line, '#' comments, matched case- and
# accent-insensitively. Besides the denylist, the gate detects on its own:
# money amounts, IP addresses, non-example emails, GCP project ids, internal
# hosts, and EXIF/XMP/IPTC/GPS metadata in images.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
LIST="${1:-${OSS_DENYLIST:-}}"
if [[ -z "$LIST" || ! -f "$LIST" ]]; then
  echo "usage: oss_gate.sh <denylist-file>   (or set OSS_DENYLIST)" >&2
  exit 2
fi
exec python3 -I - "$LIST" <<'PY'
import os, re, subprocess, sys, unicodedata

def norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()

terms = []   # plain substrings
rx_terms = []  # `re:<pattern>` lines, matched against the normalized line
for raw in open(sys.argv[1], encoding="utf-8"):
    t = raw.strip()
    if t.startswith("re:"):
        rx_terms.append(re.compile(norm(t[3:])))
    elif t and not t.startswith("#"):
        terms.append(norm(t))

def denied(nl: str) -> bool:
    return any(t in nl for t in terms) or any(r.search(nl) for r in rx_terms)

files = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout.split(b"\0")
files = [f.decode() for f in files if f and os.path.isfile(f)]

hits: list[tuple[str, str, str]] = []
def hit(path, line, why):
    hits.append((path, str(line), why))

IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.]*\w)(?!\.\d)")
RFC_CIDR = re.compile(r"['\"](10\.0\.0\.0/8|172\.16\.0\.0/12|192\.168\.0\.0/16|100\.64\.0\.0/10|169\.254\.0\.0/16|127\.0\.0\.0/8)['\"]")
IP_OK_EXACT = {"169.254.169.254", "93.184.216.34"}  # cloud metadata IP, example.com
PRIVATE = re.compile(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.)")
IP_OK_PREFIX = ("127.", "0.0.0.0", "255.255.", "192.0.2.", "198.51.100.", "203.0.113.")
MONEY = re.compile(r"(\d[\d.,]*\s?(€|EUR\b))|((€|\bEUR\s)\s?\d)", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
EMAIL_OK_DOMAIN = re.compile(r"(^|\.)(example\.(com|org|net)|[a-z0-9-]*\.?test|invalid|example|localhost|lightwake\.app|users\.noreply\.github\.com)$", re.I)
EMAIL_OK = set()
GCP = [
    re.compile(r"\bprojects/\d{6,}"),
    re.compile(r"(?<!/v1)(?<!/v0)\bprojects/(?!does-not-exist|_|-|\{|\$|<|PROJECT|YOUR|my-|example|your-)[a-z][a-z0-9-]{4,28}[a-z0-9]/(locations|secrets|serviceAccounts|topics|buckets|datasets)\b"),
    re.compile(r"[\w-]+@([a-z][a-z0-9-]{4,28}[a-z0-9])\.iam\.gserviceaccount\.com"),
    re.compile(r"[a-z0-9-]+-docker\.pkg\.dev/(?!PROJECT|YOUR|my-|example|\$|\{|<)([a-z][a-z0-9-]{4,28}[a-z0-9])/"),
    re.compile(r"\bgcr\.io/(?!PROJECT|YOUR|my-|example|\$|\{|<)([a-z][a-z0-9-]{4,28}[a-z0-9])/"),
    re.compile(r"""(?i)\b(?:gcp|google_cloud|gcloud)?_?project(?:[_-]?id)?["']?\s*[:=]\s*["']?(?!PROJECT|YOUR|my-|example|your-|\$|\{|<|None|null|"|'|\s)([a-z][a-z0-9-]{4,28}[a-z0-9])["']?\s*$"""),
]
ENV_PROJECT = re.compile(r"\b[A-Z][A-Z0-9_]*PROJECT(?:_ID)?\s*[=:]\s*['\"]?(?!PROJECT|YOUR|my-|example|your-|\$|\{|<|None|null|['\"]|\s|$)[a-z][a-z0-9-]{4,}")
PERSONAL_PATH = re.compile(r"(/Users/(?!someone\b)[A-Za-z][\w.-]*|/home/(?!runner\b|user\b|app\b|node\b|nonroot\b)[a-z][\w.-]*|~/(?:build|Development|Documents|[D]ropbox)\b|\b[D]ropbox\b)")
EURO_WORDS = re.compile(r"\b\d[\d.,]*\s*(euros?|nanoeuros?|c[eé]ntimos)\b", re.I)
DATA_URI = re.compile(r"data:image/[a-z+.-]+;base64,[A-Za-z0-9+/]{20000,}")
HOSTS = re.compile(r"\b[\w.-]+\.(svc\.cluster\.local|cluster\.local|internal|lan|corp|home\.arpa|ts\.net|intranet)\b", re.I)

LOCKFILES = ("pnpm-lock.yaml", "uv.lock")  # hashes/registry metadata: only the denylist applies

def scan_text(path, text):
    lock = os.path.basename(path) in LOCKFILES
    is_test = bool(re.search(r"(^|/)(tests?|__tests__)/|\.test\.[tj]sx?$|(^|/)test_[^/]*\.py$", path))
    for n, line in enumerate(text.splitlines(), 1):
        nl = norm(line)
        if denied(re.sub(r"[0-9a-f]{32,}", "", nl) if lock else nl):
            hit(path, n, "denylist")
        if lock:
            continue
        if MONEY.search(line):
            hit(path, n, "money")
        for m in ([] if ("<path" in line or RFC_CIDR.search(line)) else IPV4.finditer(line)):
            octs = [int(x) for x in m.groups()]
            ip = m.group(0)
            if ip in IP_OK_EXACT or ip.startswith(IP_OK_PREFIX) or (is_test and PRIVATE.match(ip)):
                continue
            if all(o <= 255 for o in octs):
                hit(path, n, "ip")
        for m in EMAIL.finditer(line):
            if m.group(0).split("@")[0].isupper() or re.fullmatch(r"[A-Z_]+", m.group(0).split("@")[0]) or m.group(0).lower() in EMAIL_OK or EMAIL_OK_DOMAIN.search(m.group(1)):
                continue
            hit(path, n, "email")
        for rx in GCP:
            if rx.search(line):
                hit(path, n, "gcp-project")
                break
        if HOSTS.search(line):
            hit(path, n, "internal-host")
        if ENV_PROJECT.search(line):
            hit(path, n, "gcp-project (env)")
        if PERSONAL_PATH.search(line):
            hit(path, n, "personal-path")
        if EURO_WORDS.search(line):
            hit(path, n, "money")
        if DATA_URI.search(line):
            hit(path, n, "embedded-image")

IMG = (".jpg", ".jpeg", ".png", ".webp", ".avif", ".heic", ".tif", ".tiff", ".gif")
MARKERS = (b"Exif\0\0", b"http://ns.adobe.com/xap", b"Photoshop 3.0", b"<x:xmpmeta", b"GPSLatitude",
           b"eXIf", b"iTXt", b"tEXt", b"zTXt", b"EXIF", b"XMP ", b"ICCP")

def scan_image(path, data):
    if denied(norm(data.decode("latin-1"))):
        hit(path, 0, "denylist-in-image-bytes")
    if path.lower().endswith((".jpg", ".jpeg")):
        i = 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            mk = data[i + 1]
            if mk in (0xDA, 0xD9):
                break
            ln = int.from_bytes(data[i + 2:i + 4], "big")
            seg = data[i + 4:i + 2 + ln]
            if mk == 0xE1 and (seg.startswith(b"Exif") or b"ns.adobe.com/xap" in seg[:40]):
                hit(path, 0, "image-metadata (EXIF/XMP)")
            elif mk == 0xED:
                hit(path, 0, "image-metadata (IPTC)")
            elif mk == 0xFE:
                hit(path, 0, "image-metadata (comment)")
            i += 2 + ln
    elif path.lower().endswith(".png"):
        i = 8
        while i + 8 <= len(data):
            ln = int.from_bytes(data[i:i + 4], "big")
            typ = data[i + 4:i + 8]
            if typ in (b"eXIf", b"iTXt", b"tEXt", b"zTXt"):
                hit(path, 0, f"image-metadata (PNG {typ.decode()})")
            i += 12 + ln
    elif path.lower().endswith((".webp", ".avif", ".heic")):
        for mk in (b"EXIF", b"XMP ", b"Exif\0\0", b"<x:xmpmeta", b"ns.adobe.com/xap", b"mime\0application/rdf+xml"):
            if mk in data:
                hit(path, 0, "image-metadata (EXIF/XMP)")
                break
    # exiftool, when present, is the authoritative check
    if os.environ.get("_OSS_EXIFTOOL"):
        out = subprocess.run(["exiftool", "-q", "-GPS:all", "-Artist", "-Copyright", "-Make", "-Model",
                              "-XMP:all", "-IPTC:all", "-Comment", "-UserComment", "-ImageDescription", path],
                             capture_output=True, text=True).stdout
        if out.strip():
            hit(path, 0, "image-metadata (exiftool)")
        if denied(norm(out)):
            hit(path, 0, "denylist-in-image-metadata")

if subprocess.run(["which", "exiftool"], capture_output=True).returncode == 0:
    os.environ["_OSS_EXIFTOOL"] = "1"

for f in files:
    nf = norm(f)
    if denied(nf):
        hit(f, 0, "denylist-in-filename")
    data = open(f, "rb").read()
    if f.lower().endswith(IMG):
        scan_image(f, data)
        continue
    if b"\0" in data[:8192]:
        if denied(norm(data.decode("latin-1"))):
            hit(f, 0, "denylist-in-binary")
        continue
    scan_text(f, data.decode("utf-8", "replace"))

if hits:
    seen = set()
    for p, l, w in hits:
        k = (p, l, w)
        if k not in seen:
            seen.add(k)
            print(f"{p}:{l}: {w}")
    print(f"\nOSS gate FAILED: {len(seen)} finding(s)", file=sys.stderr)
    sys.exit(1)
print("OSS gate OK: 0 findings")
PY
