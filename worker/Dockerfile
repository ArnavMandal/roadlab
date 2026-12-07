# syntax=docker/dockerfile:1
# Build context: repository root.  docker build -f worker/Dockerfile .
#
# PyTorch dominates image size. On linux/amd64 the default PyPI torch wheel pulls
# multi-GB CUDA libraries; the CPU index serves the same pinned version (2.10.0+cpu),
# which satisfies `torch==2.10.0` in the lockfile (PEP 440 ignores the local label).
# GPU images would need a different base and index; out of scope for local development.

ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim-bookworm AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
COPY worker/requirements-lock.txt /tmp/requirements-lock.txt
RUN /opt/venv/bin/pip install \
      --index-url https://download.pytorch.org/whl/cpu \
      --extra-index-url https://pypi.org/simple \
      -r /tmp/requirements-lock.txt

FROM python:${PYTHON_VERSION}-slim-bookworm
# Only the populated venv is copied; pip caches and build tooling stay in the build stage.
COPY --from=build /opt/venv /opt/venv
RUN useradd --uid 10001 --create-home roadlab \
 && mkdir -p /data/storage /data/registry \
 && chown -R roadlab:roadlab /data
WORKDIR /app
COPY worker /app/worker
COPY registry /app/registry
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TORCH_DEVICE_BACKEND_AUTOLOAD=0 \
    RELAY_URL=http://relay:8080 \
    STORAGE_ROOT=/data/storage \
    ARTIFACT_ROOT=/data/storage/artifacts \
    REGISTRY_ROOT=/data/registry
USER roadlab
# Worker name defaults to worker-<pid>; Compose/Kubernetes pass the container hostname
# so attempts in the database identify the replica that ran them.
ENTRYPOINT ["python", "-m", "worker.run"]
