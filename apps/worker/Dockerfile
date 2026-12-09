# SPDX-License-Identifier: AGPL-3.0-or-later
# Build from the repository root: docker build -f apps/worker/Dockerfile .
# Multi-arch (linux/amd64, linux/arm64): ffmpeg is a pinned static build (stage below).
# Memory: the allocator is jemalloc (libjemalloc2 from the distro, preloaded). glibc's malloc keeps
# the fragmented arenas of a big render (libvips + libaom, WeasyPrint) for hours: a worker that
# once peaked at 1.7 GB stayed near 730 MB. jemalloc returns freed pages to the kernel on a timer
# (decay of 1 s, in a background thread), measured in scripts/bench_worker_memory.py (docs in the PR that added it).
# The client dossier PDF (WeasyPrint) needs Pango and a font: python:3.15-slim ships none, and
# without one the text renders blank. DejaVu is named in the dossier's font stacks as the fallback.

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

RUN uv sync --frozen --no-dev --package lightwake-worker

# FFmpeg 9.0 (ADR-028): a pinned static GPL build (BtbN/FFmpeg-Builds, LGPL/GPL, compatible with
# AGPL) with libopus, libx264, SVT-AV1 and libvmaf, verified by sha256. Debian's package lags a
# major version behind. BtbN prunes autobuilds after ~2 weeks, so the build downloads our own copy
# (Release `vendor-ffmpeg-<tag>` of this repo). To update: `task ffmpeg-mirror TAG=... NAME=...`.
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS ffmpeg
ARG TARGETARCH
ARG FFMPEG_TAG=autobuild-2026-11-27-12-42
ARG FFMPEG_NAME=ffmpeg-n9.0.2-982-g836df4e858
ARG FFMPEG_SERIES=9.0
ARG FFMPEG_SHA256_AMD64=a236601b679237dece06c8dbf1662cdb138f197c8109c9fa4ae5f0e884d61ffb
ARG FFMPEG_SHA256_ARM64=c384a7a2bc6268a51b0a4d2d79ac647cd5e0360379f13db563646262dd3525da
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils \
    && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) arch=linux64; sum="$FFMPEG_SHA256_AMD64" ;; \
      arm64) arch=linuxarm64; sum="$FFMPEG_SHA256_ARM64" ;; \
      *) echo "unsupported arch $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    file="$FFMPEG_NAME-$arch-gpl-$FFMPEG_SERIES.tar.xz"; \
    curl -fsSL --retry 3 -o /tmp/ffmpeg.tar.xz \
      "https://github.com/martincollado/lightwake/releases/download/vendor-ffmpeg-$FFMPEG_TAG/$file"; \
    echo "$sum  /tmp/ffmpeg.tar.xz" | sha256sum -c -; \
    mkdir /opt/ffmpeg && tar -xJf /tmp/ffmpeg.tar.xz -C /opt/ffmpeg --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe'; \
    /opt/ffmpeg/ffmpeg -hide_banner -version | head -1

# libjxl 0.13.0 tools (ADR-028): the reference SSIMULACRA2 that picks image quality, static and
# sha256-verified per architecture (BSD-3).
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS jxl
ARG TARGETARCH
ARG JXL_VERSION=v0.13.0
ARG JXL_SHA256_AMD64=637599dae477dbb4e6d6ee71b0554e8a65c20dc25fd2892cf2bebb935d54d527
ARG JXL_SHA256_ARM64=387ccda06301ebda7128c33dc2cce39962cf978eca5ddb6fb288775fc53ee2fc
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl lzip \
    && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) arch=x86_64; sum="$JXL_SHA256_AMD64" ;; \
      arm64) arch=aarch64; sum="$JXL_SHA256_ARM64" ;; \
      *) echo "unsupported arch $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/jxl.tar.lz "https://github.com/libjxl/libjxl/releases/download/$JXL_VERSION/jxl-linux-$arch-static.tar.lz"; \
    echo "$sum  /tmp/jxl.tar.lz" | sha256sum -c -; \
    mkdir /opt/jxl && tar --lzip -xf /tmp/jxl.tar.lz -C /opt/jxl tools/ssimulacra2 tools/butteraugli_main LICENSE.jpeg-xl; \
    test -x /opt/jxl/tools/ssimulacra2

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

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core libjemalloc2 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s "/usr/lib/$(uname -m)-linux-gnu/libjemalloc.so.2" /usr/local/lib/libjemalloc.so.2 \
    && test -e /usr/local/lib/libjemalloc.so.2 \
    && groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --no-create-home --shell /usr/sbin/nologin app \
    # pip is not needed at runtime (the venv is copied in) and vendors urllib3, msgpack and setuptools
    # that the scanners report (CVE-2026-97687, CVE-2026-114613, CVE-2025-47273): remove it.
    && /usr/local/bin/python3 -m pip uninstall -y pip

COPY --from=ffmpeg /opt/ffmpeg/ffmpeg /opt/ffmpeg/ffprobe /usr/local/bin/
COPY --from=jxl /opt/jxl/tools/ssimulacra2 /opt/jxl/tools/butteraugli_main /usr/local/bin/
COPY --from=jxl /opt/jxl/LICENSE.jpeg-xl /usr/share/licenses/libjxl/LICENSE
# The model: read-only, root-owned, found through CINE_MODEL_DIR (no download at pod start).
COPY --from=model /models/multilingual-e5-small /opt/lightwake/models/multilingual-e5-small
ENV CINE_MODEL_DIR=/opt/lightwake/models/multilingual-e5-small

# Set after the apt step above so the build tools do not load it. The static ffmpeg and
# ssimulacra2 binaries ignore LD_PRELOAD; Python, libvips and the render child processes use it.
# Unset LD_PRELOAD to fall back to glibc (MALLOC_ARENA_MAX=2 is the usual fallback).
ENV LD_PRELOAD=/usr/local/lib/libjemalloc.so.2 \
    MALLOC_CONF=background_thread:true,dirty_decay_ms:1000,muzzy_decay_ms:1000

COPY --from=builder --chown=1001:1001 /opt/venv /opt/venv
COPY --from=builder --chown=1001:1001 /app /app

# Local file storage (STORAGE_BACKEND=local): a named volume inherits this owner on first use.
RUN mkdir -p /var/lib/lightwake/storage && chown 1001:1001 /var/lib/lightwake/storage

WORKDIR /app
USER 1001:1001

CMD ["python", "-m", "lightwake_worker.main"]
