#!/usr/bin/env python3
"""Measure Relay's queue capacity: claim + complete with no work in between.

Requires a running Relay (native or container) whose ARTIFACT_ROOT is this machine's
directory, an idle queue and no other workers. Each client is a separate process with a
persistent HTTP connection, so the Python client is not the bottleneck being measured.

For each concurrency level: submit N fake jobs, start the clients together, and each
client loops claim -> write result.json -> complete until the queue is empty. Then every
job is checked through the API: succeeded, exactly one attempt.

This measures scheduling overhead (HTTP + PostgreSQL transactions), not ML throughput.
Stdlib only. Writes docs/evidence/queue-benchmark.json.
"""

import argparse
import hashlib
import http.client
import json
import multiprocessing as mp
import os
from pathlib import Path
import platform
import time
import urllib.parse
import uuid

ROOT = Path(__file__).resolve().parents[1]


def percentiles(values):
    values = sorted(values)
    if not values:
        return {}
    pick = lambda p: values[min(len(values) - 1, round(p * (len(values) - 1)))]
    return {k: round(pick(p) * 1000, 2) for k, p in [("p50_ms", 0.5), ("p95_ms", 0.95), ("p99_ms", 0.99)]}


class Client:
    def __init__(self, url):
        u = urllib.parse.urlparse(url)
        self.conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)

    def call(self, method, path, body=None, key=None):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        self.conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = self.conn.getresponse()
        raw = r.read()
        if r.status == 204:
            return None
        if r.status != 200:
            raise RuntimeError(f"{method} {path}: {r.status} {raw[:200]!r}")
        return json.loads(raw)


def client_loop(url, artifact_root, name, start, out):
    c = Client(url)
    claims, completes, n = [], [], 0
    start.wait()
    while True:
        t0 = time.perf_counter()
        job = c.call("POST", "/claim", {"worker": name})
        t1 = time.perf_counter()
        if job is None:
            break
        claims.append(t1 - t0)
        d = Path(artifact_root) / job["id"] / job["token"]
        d.mkdir(parents=True, exist_ok=True)
        raw = json.dumps({"kind": "fake", "job_id": job["id"]}).encode()
        (d / "result.json").write_bytes(raw)
        t2 = time.perf_counter()
        c.call("POST", f"/jobs/{job['id']}/complete",
               {"token": job["token"], "sha256": hashlib.sha256(raw).hexdigest()})
        completes.append(time.perf_counter() - t2)
        n += 1
    out.put({"claims": claims, "completes": completes, "jobs": n, "end": time.perf_counter()})


def run_level(url, artifact_root, clients, jobs):
    api = Client(url)
    if any(j["state"] in ("queued", "running") for j in api.call("GET", "/jobs")):
        raise RuntimeError("queue must be idle (and no other workers running)")
    batch = uuid.uuid4().hex[:8]
    t = time.perf_counter()
    ids = [api.call("POST", "/jobs", {"task": "fake", "duration": 0, "max_attempts": 1},
                    key=f"qbench-{batch}-{i}")["id"] for i in range(jobs)]
    submit_s = time.perf_counter() - t

    start, out = mp.Event(), mp.Queue()
    procs = [mp.Process(target=client_loop, args=(url, artifact_root, f"qbench-{batch}-{i}", start, out))
             for i in range(clients)]
    for p in procs:
        p.start()
    time.sleep(0.5)  # let every process connect and block on the start event
    t0 = time.perf_counter()
    start.set()
    results = [out.get(timeout=600) for _ in procs]
    for p in procs:
        p.join()
    elapsed = max(r["end"] for r in results) - t0

    bad = []
    for jid in ids:
        j, attempts = api.call("GET", f"/jobs/{jid}"), api.call("GET", f"/jobs/{jid}/attempts")
        if j["state"] != "succeeded" or len(attempts) != 1 or attempts[0]["state"] != "succeeded":
            bad.append(jid)
    claims = [x for r in results for x in r["claims"]]
    completes = [x for r in results for x in r["completes"]]
    return {
        "clients": clients,
        "jobs": jobs,
        "jobs_per_client": sorted(r["jobs"] for r in results),
        "elapsed_s": round(elapsed, 3),
        "throughput_jobs_per_s": round(jobs / elapsed, 1),
        "claim_latency": percentiles(claims),
        "complete_latency": percentiles(completes),
        "submit_jobs_per_s_single_client": round(jobs / submit_s, 1),
        "invariants_ok": not bad and sum(r["jobs"] for r in results) == jobs,
        "bad_jobs": bad[:10],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=os.environ.get("RELAY_URL", "http://127.0.0.1:8080"))
    p.add_argument("--artifact-root", default=os.environ.get("ARTIFACT_ROOT", str(ROOT / "storage" / "artifacts")))
    p.add_argument("--jobs", type=int, default=400)
    p.add_argument("--levels", default="1,2,4,8,16")
    p.add_argument("--out", default=str(ROOT / "docs" / "evidence" / "queue-benchmark.json"))
    a = p.parse_args()
    levels = [int(x) for x in a.levels.split(",")]
    report = {
        "what": "Relay claim+complete with zero work per job (scheduling overhead only, no ML)",
        "machine": platform.platform(), "cpu_count": os.cpu_count(), "python": platform.python_version(),
        "relay_url": a.url,
        "levels": [],
        "limitations": "Single machine: clients, Relay and PostgreSQL share the same CPUs. "
                       "Each claim also runs the lease reaper. Not a multi-host scalability claim.",
    }
    for n in levels:
        r = run_level(a.url, a.artifact_root, n, a.jobs)
        report["levels"].append(r)
        print(json.dumps({k: r[k] for k in ("clients", "throughput_jobs_per_s", "claim_latency", "invariants_ok")}),
              flush=True)
    Path(a.out).write_text(json.dumps(report, indent=2) + "\n")
    print("wrote", a.out)
    if not all(r["invariants_ok"] for r in report["levels"]):
        raise SystemExit("invariant check failed")


if __name__ == "__main__":
    main()
