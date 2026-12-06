# SPDX-License-Identifier: AGPL-3.0-or-later
# Build from the repository root: docker build -f apps/mcp/Dockerfile .
# Multi-arch friendly (linux/amd64, linux/arm64): no architecture-specific steps.

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY apps ./apps

RUN uv sync --frozen --no-dev --package lightwake-mcp

# The E5 model for cine_search (ADR-030, ~470 MB) baked in as its own layer. This stage depends on
# nothing from the repository, so Docker caches it across builds and the layer is identical in the
# api, mcp and worker images. Keep it byte-identical in the three Dockerfiles. Revision and sha256
# are duplicated from packages/shared-domain/src/lightwake_domain/cine/embedding.py (MODEL_REVISION,
# MODEL_FILES): update both together. A hash mismatch fails the build.
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS model
RUN python - <<'PYEOF'
import hashlib, os, urllib.request
revision = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
files = {
    "config.json": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959",
    "sentencepiece.bpe.model": "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
    "model.safetensors": "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477",
}
os.makedirs("/models/multilingual-e5-small")
for name, digest in files.items():
    url = f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{revision}/{name}"
    path = f"/models/multilingual-e5-small/{name}"
    urllib.request.urlretrieve(url, path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != digest:
        raise SystemExit(f"{name}: sha256 mismatch, refusing the model")
    os.chmod(path, 0o644)
    os.utime(path, (0, 0))
print("model verified")
PYEOF

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

# Release version (scripts/release.sh passes it; ADR-034). Read at runtime as LIGHTWAKE_VERSION.
ARG APP_VERSION=dev
ENV LIGHTWAKE_VERSION=$APP_VERSION

RUN groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --no-create-home --shell /usr/sbin/nologin app \
    # pip is not needed at runtime (the venv is copied in) and vendors urllib3, msgpack and setuptools
    # that the scanners report (CVE-2026-97687, CVE-2026-114613, CVE-2025-47273): remove it.
    && /usr/local/bin/python3 -m pip uninstall -y pip

# The model: read-only, root-owned, found through CINE_MODEL_DIR (no download at pod start).
COPY --from=model /models/multilingual-e5-small /opt/lightwake/models/multilingual-e5-small
ENV CINE_MODEL_DIR=/opt/lightwake/models/multilingual-e5-small

COPY --from=builder --chown=1001:1001 /opt/venv /opt/venv
COPY --from=builder --chown=1001:1001 /app /app

WORKDIR /app
# Local file storage (STORAGE_BACKEND=local): the MCP writes frames too; a named volume inherits
# this owner on first use.
RUN mkdir -p /var/lib/lightwake/storage && chown 1001:1001 /var/lib/lightwake/storage
USER 1001:1001
EXPOSE 8001

# The MCP app has no health route (every path is auth-gated), so check that the port accepts connections.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8001), timeout=3).close()"]

# Served as ASGI with Granian (stateless HTTP), never mcp.run() (ADR-006).
CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8001", "lightwake_mcp.main:app"]
