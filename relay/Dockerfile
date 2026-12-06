# syntax=docker/dockerfile:1
# Build context: repository root.  docker build -f relay/Dockerfile .
#
# Stage 1 compiles a static binary (CGO off: pgx is pure Go, so no libc is needed).
# Stage 2 is distroless/static: no shell or package manager, runs as a non-root UID.
# Final image is the binary + CA certs + the registry manifests (~15-20 MB expected; not yet measured).

ARG GO_VERSION=1.27
FROM golang:${GO_VERSION}-bookworm AS build
WORKDIR /src
# Dependency layer is cached independently of source edits.
COPY relay/go.mod relay/go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY relay/*.go relay/schema.sql ./
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/relay .

FROM gcr.io/distroless/static-debian12:nonroot
WORKDIR /app
COPY --from=build /out/relay /app/relay
# Baked default registry. Compose/Kubernetes point REGISTRY_ROOT at a synced volume instead
# so the synthetic fixture and its manifests are generated together (see compose.yaml).
COPY registry /app/registry
ENV RELAY_ADDR=0.0.0.0:8080 \
    REGISTRY_ROOT=/app/registry \
    ARTIFACT_ROOT=/data/storage/artifacts
USER nonroot:nonroot
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=4s --start-period=10s --retries=5 CMD ["/app/relay", "healthcheck"]
ENTRYPOINT ["/app/relay"]
