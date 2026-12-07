# Stage 4: Prometheus and Grafana (verified 2026-12-07)

Environment: GitHub Codespace (4 vCPU / 16 GB), Docker Compose, `--profile app --profile metrics`.
Images: `prom/prometheus:v3.16.0`, `grafana/grafana:13.3.2`. Local development only.

## Tests

`go test -race -count=1 ./...` against PostgreSQL: 9/9 pass. `TestHTTPContractAndArtifactContainment`
now also checks the `/metrics` exposition (types, and exact counts after one claim and completion).

## End to end

1. Started the full stack plus metrics. All services were healthy or running.
2. Submitted 12 fake jobs (5 s each) and ran `docker kill` on the worker that held a running attempt. That simulates a crash with no graceful drain.
3. Waited until no jobs were queued or running, then checked each layer.

The database volume already held jobs from earlier Stage 1 runs, so the totals are cumulative.

| Check | Result |
|---|---|
| Prometheus target `relay:8080` | `up` |
| `relay_jobs{state="queued"}` after drain | 0 |
| `relay_jobs{state="succeeded"}` | 28 (cumulative) |
| `relay_attempts_total{state="expired"}` (lease recoveries) | 4 (cumulative, includes the killed worker's attempt) |
| `increase(relay_attempts_total{state="succeeded"}[5m])` | ~26 |
| Grafana datasource health | `Successfully queried the Prometheus API.` |
| Grafana dashboard `roadlab-relay` | provisioned; 4 panels |
| Every dashboard query run against Prometheus | `success` |
| Grafana error log lines after the mount fix | none |
