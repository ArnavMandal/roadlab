# Stage 5: CI (verified 2026-12-07)

Workflow: `.github/workflows/ci.yml` (GitHub Actions, `ubuntu-24.04`). It runs tests, builds images and runs a Compose smoke test. Nothing is published or deployed.

| Run | Result | Notes |
|---|---|---|
| [47913917942](https://github.com/ArnavMandal/roadlab/actions/runs/47913917942) | `test` timed out (25 min), `compose-smoke` passed | Python drain test hung silently |
| [47919063675](https://github.com/ArnavMandal/roadlab/actions/runs/47919063675) | both passed | added a watchdog and hang diagnostics; the race just didn't trigger this time |
| [47922341085](https://github.com/ArnavMandal/roadlab/actions/runs/47922341085) | both passed (`test` 97 s, `compose-smoke` 80 s) | after the worker SIGTERM fix |

## Bug found by CI

The worker's SIGTERM handler printed a log line before setting its stop flag. The main thread is usually inside `print()` writing progress when the signal arrives, so the nested print raised `reentrant call inside <_io.BufferedWriter name='<stdout>'>` inside the running job. As a result:

- the in-flight job was reported failed instead of finishing,
- the stop flag was never set, so the worker kept claiming new jobs.

This affects Kubernetes pod deletion (graceful drain), not just the test.

- **Before the fix:** pinned to one CPU core with `taskset -c 0`, the drain test failed in 10 of 10 runs.
- **After the fix:** the handler only assigns a flag. Results: 0/40 failures on one core and 0/20 on four cores.

The Kubernetes demo was rerun on a fresh kind cluster built from the fixed worker image and passed; the results are in `stage3-kubernetes.json`.
