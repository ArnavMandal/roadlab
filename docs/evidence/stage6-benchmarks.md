# Stage 6: Benchmarks (measured 2026-12-07)

**Machine:** GitHub Codespace, 4 vCPU (AMD EPYC 7763), 15 GB RAM.
**Setup:** native Go Relay (`bin/relay`), PostgreSQL 16.13 in Docker, Python 3.12 clients and workers.
Everything shares the same 4 CPUs, so these are single-machine numbers, not multi-host scalability claims.

## 1. Queue capacity (`scripts/queue_benchmark.py`)

**Method:**
- 400 fake jobs per level, with zero work per job.
- Each client is its own process with a keep-alive connection.
- Each client loops: claim, write `result.json`, complete.

So each job costs two HTTP calls and their PostgreSQL transactions. A claim also runs the lease reaper and inserts an attempt; a completion also verifies the result file hash. After each level, every job was checked through the API: state succeeded, exactly one attempt.

| Clients | Jobs/s | Claim p50 / p95 / p99 (ms) | Complete p50 / p95 / p99 (ms) | Invariants |
|---:|---:|---|---|---|
| 1 | 162.5 | 2.62 / 3.89 / 6.86 | 2.53 / 3.72 / 4.88 | ok |
| 2 | 257.0 | 3.28 / 4.81 / 7.21 | 3.17 / 4.60 / 5.81 | ok |
| 4 | 394.1 | 4.71 / 7.00 / 9.95 | 4.53 / 6.49 / 8.16 | ok |
| 8 | 389.3 | 10.95 / 16.19 / 18.14 | 8.13 / 12.25 / 13.91 | ok |
| 16 | 404.6 | 22.37 / 28.94 / 32.53 | 15.23 / 19.97 / 21.47 | ok |

**Reading:**
- Throughput levels off at about 400 jobs/s from 4 clients onward, matching the 4 CPUs.
- Above that point, extra clients only add queueing delay: latency roughly doubles with each doubling of clients, while throughput stays flat.
- Work stayed evenly spread: each client handled 400/N ± 1 jobs.
- No job was double-accepted at any concurrency, so `FOR UPDATE SKIP LOCKED` claiming held under contention.
- **Not measured:** which component (Relay, PostgreSQL or the clients) is the limit. That would need profiling, or running them on separate machines.

[Raw report](queue-benchmark.json)

## 2. Worker scaling (`scripts/benchmark.py`, unchanged)

**Method:** 120 fake jobs of 0.5 s each, submitted as a burst. The script then starts N fresh worker processes. Wall time includes worker startup and completion polling.

| Workers | Before: jobs/s | After: jobs/s | Ideal (N / 0.5 s) | After: queue wait p50 / p95 (s) |
|---:|---:|---:|---:|---|
| 1 | 1.09 | 1.94 | 2 | 30.76 / 57.99 |
| 2 | 2.18 | 3.84 | 4 | 15.53 / 28.96 |
| 4 | 4.32 | 7.47 | 8 | 7.95 / 14.73 |
| 8 | 8.35 | 13.67 | 16 | 4.43 / 7.75 |

**Bug the benchmark found:** before the fix, each worker managed 1 / (0.5 + 0.4 + ~0.02) ≈ 1.09 jobs/s. Workers slept their 0.4 s poll delay after *every* job, even with work queued, which cost about 44% of capacity on 0.5 s jobs. Workers now sleep only when a claim returns nothing or fails. The worker tests and 20 single-core drain-test runs still pass.

**What the "after" numbers show:**
- Throughput scales close to linearly with workers.
- At 8 workers the gap to ideal is mostly fixed overhead (process startup and the final poll) inside a run that only lasts 8.8 s. Longer runs would get closer.

Raw reports: `worker-scaling-{1,2,4,8}.json` (after) and `worker-scaling-before-{1,2,4,8}.json`.
