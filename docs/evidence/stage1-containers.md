# Stage 1 verification: containers (2026-12-07)

Environment: GitHub Codespace, 4 vCPU / 16 GB, linux/amd64, Docker 29.10.1, Compose v2.40.3,
Go 1.27.4, Python 3.12.11, Node 24.23.0. This is a single shared cloud VM, i.e. simulated local
infrastructure, not a production deployment.

## Tests (native toolchain in the Codespace, Compose PostgreSQL 16.13)

- `go vet ./...`: clean. `go test -race -count=1 ./...`: 9/9 passed (7 original + 2 new
  access-policy tests).
- Python `unittest`: 9/9 passed, with the lockfile installed from the PyTorch CPU index
  (torch 2.10.0+cpu, numpy 2.2.6, Pillow 11.3.0).
- Dashboard: `tsc --noEmit` passed. The native `next build` produced no standalone output, so
  the native path is unchanged. The `NEXT_OUTPUT=standalone` build baked the `/api` rewrite as
  `http://relay:8080/:path*` into `routes-manifest.json`.

## Images (cold build, no cache)

| Image | Size | Build |
| --- | --- | --- |
| roadlab/relay (distroless static, nonroot) | 22.5 MB | 57 s |
| roadlab/worker (python slim + CPU torch, uid 10001) | 1.45 GB | 125 s |
| roadlab/web (Next standalone) | 412 MB | 67 s |

## Compose stack (`docker compose --profile app up -d --wait`)

- All services were healthy 13 s after `up` (images prebuilt).
- Relay rejects `Host: evil.example` with 403. The default localhost-only policy still applies
  to every name that was not explicitly allowed.
- Through the dashboard proxy, `/api/registry` returns 12 datasets and 3 models.
- A fake job and a synthetic `evaluate` job (demo model on `synthetic-internal_test`) both
  succeeded. The evaluation result is labelled `synthetic demo`.
- Worker SIGKILL mid-job (8 s fake job): attempt 1 `expired` ("lease expired"), attempt 2
  succeeded on a different worker container. Kill to success took 21.7 s, made up of the lease
  remaining (≤12 s), the expiry sweep (≤1 s), the 2 s backoff, the 0.4 s poll and the 8 s job.
- `--scale worker=4` brought up 4 worker replicas.

## Finding: the synthetic fixture is not byte-identical across platforms

Regenerating the fixture on Linux changed all 48 `image_sha256`/`mask_sha256` values in the
committed (macOS-generated) manifests. Nothing else changed: the PNG encoder output differs,
not the pixels. Images built from the committed manifests would therefore fail hash checks.
The Compose `init` service regenerates images and manifests together, so they always agree.

Note: `docker kill` counts as an explicit stop, so `restart: unless-stopped` does not restart
that container. Restart-after-crash is demonstrated under Kubernetes instead.
