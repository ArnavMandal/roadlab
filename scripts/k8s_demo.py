#!/usr/bin/env python3
"""Kubernetes failure demonstration on the local kind cluster (scripts/k8s_up.sh first).

Every check is read from PostgreSQL (the source of truth), not from logs:
  1. hard kill: force-delete a worker pod mid-job -> lease expiry -> retry on another pod;
     the Deployment replaces the pod
  2. graceful delete: SIGTERM a worker pod mid-job -> it finishes that job (one attempt)
     and claims nothing new
  3. scaling: workers 2 -> 4 -> 1 while jobs run
  4. invariants over all jobs: every job succeeded, exactly one accepted attempt each,
     accepted token == job token

Writes docs/evidence/stage3-kubernetes.json. Stdlib only. Exit code 1 on failure.
Single-node kind: simulated infrastructure, not a production cluster.
"""

import json
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NS = "roadlab"
PORT = 18080
RELAY = f"http://localhost:{PORT}"


def kubectl(*args, check=True):
    r = subprocess.run(["kubectl", "-n", NS, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def sql(query):
    return kubectl("exec", "postgres-0", "--", "psql", "-U", "roadlab", "-d", "roadlab", "-tAc", query)


def http(path, body=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(RELAY + path, data=data, headers=headers), timeout=10) as r:
        return json.load(r)


def wait(what, seconds, predicate, interval=0.5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"timed out after {seconds}s: {what}")


def ready_workers():
    out = kubectl("get", "pods", "-l", "app=worker", "-o",
                  "jsonpath={range .items[*]}{.metadata.name}={.status.containerStatuses[0].ready}"
                  "/{.metadata.deletionTimestamp}{'\\n'}{end}")
    return [l.split("=")[0] for l in out.splitlines() if l.endswith("=true/")]


def submit(run, n, duration, tag):
    return [http("/jobs", {"task": "fake", "duration": duration}, key=f"k8s-{tag}-{run}-{i}")["id"] for i in range(n)]


def running_attempt(exclude_jobs=(), exclude_workers=()):
    rows = sql("SELECT job_id, worker FROM attempts WHERE state='running' ORDER BY started_at")
    for line in rows.splitlines():
        job, worker = line.split("|")
        if job not in exclude_jobs and worker not in exclude_workers:
            return job, worker
    return None


def attempts(job):
    return sql(f"SELECT string_agg(worker||':'||state, ',' ORDER BY number) FROM attempts WHERE job_id='{job}'")


def state(job):
    return sql(f"SELECT state FROM jobs WHERE id='{job}'")


def main():
    run = uuid.uuid4().hex[:8]
    evidence = {"run": run, "environment": "kind single-node cluster in a GitHub Codespace (4 vCPU/16 GB); simulated, not production"}
    pf = subprocess.Popen(["kubectl", "-n", NS, "port-forward", "svc/relay", f"{PORT}:8080"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok = True
    try:
        wait("port-forward", 20, lambda: http("/health").get("status") == "ok" if _try(lambda: http("/health")) else False)
        kubectl("scale", "deploy/worker", "--replicas=2")
        wait("2 ready workers", 120, lambda: len(ready_workers()) == 2)
        jobs = submit(run, 10, 6, "batch1")

        # 1. Hard kill (no grace period: same as a node/process crash for the worker).
        job1, pod1 = wait("a running attempt", 60, running_attempt)
        time.sleep(1.5)
        t0 = time.monotonic()
        kubectl("delete", "pod", pod1, "--grace-period=0", "--force")
        wait("killed job recovered", 120, lambda: state(job1) == "succeeded", interval=1)
        recovered_s = round(time.monotonic() - t0, 1)
        wait("replacement pod ready", 120, lambda: len(ready_workers()) == 2)
        replaced_s = round(time.monotonic() - t0, 1)
        hist1 = attempts(job1)
        assert hist1.startswith(f"{pod1}:expired") and hist1.endswith(":succeeded") and pod1 not in hist1.split(",")[-1], hist1
        evidence["hard_kill"] = {"pod": pod1, "job": job1, "attempts": hist1,
                                 "kill_to_job_succeeded_s": recovered_s, "kill_to_replacement_ready_s": replaced_s,
                                 "lease_seconds": 12, "passed": True}
        print("hard kill:", json.dumps(evidence["hard_kill"]), flush=True)

        # 2. Graceful delete (SIGTERM): the pod drains its in-flight job.
        more = submit(run, 4, 6, "batch2")
        jobs += more
        job2, pod2 = wait("a running attempt on a live pod", 60,
                          lambda: running_attempt(exclude_jobs=(job1,), exclude_workers=(pod1,)))
        t1 = time.monotonic()
        kubectl("delete", "pod", pod2, "--wait=false")
        wait("drained job succeeded", 90, lambda: state(job2) == "succeeded", interval=1)
        hist2 = attempts(job2)
        claimed_after = sql(f"""SELECT count(*) FROM attempts WHERE worker='{pod2}'
                               AND started_at > (SELECT started_at FROM attempts WHERE job_id='{job2}' AND worker='{pod2}')""")
        assert hist2 == f"{pod2}:succeeded", f"graceful pod should finish its own job in one attempt: {hist2}"
        assert claimed_after == "0", f"draining pod claimed {claimed_after} new jobs"
        evidence["graceful_delete"] = {"pod": pod2, "job": job2, "attempts": hist2,
                                       "new_claims_after_sigterm": 0,
                                       "delete_to_job_succeeded_s": round(time.monotonic() - t1, 1), "passed": True}
        print("graceful:", json.dumps(evidence["graceful_delete"]), flush=True)

        # 3. Independent worker scaling while work is queued.
        jobs += submit(run, 12, 3, "batch3")
        kubectl("scale", "deploy/worker", "--replicas=4")
        t2 = time.monotonic()
        wait("4 ready workers", 180, lambda: len(ready_workers()) == 4, interval=1)
        up_s = round(time.monotonic() - t2, 1)
        kubectl("scale", "deploy/worker", "--replicas=1")
        id_list = ",".join(f"'{j}'" for j in jobs)
        wait("all jobs terminal", 300, lambda: sql(
            f"SELECT count(*) FROM jobs WHERE id IN ({id_list}) AND state IN ('queued','running')") == "0", interval=2)
        distinct = int(sql(f"SELECT count(DISTINCT worker) FROM attempts WHERE job_id IN ({id_list})"))
        evidence["scaling"] = {"replicas": "2 -> 4 -> 1", "scale_up_to_ready_s": up_s,
                               "distinct_worker_pods_used": distinct, "passed": True}
        print("scaling:", json.dumps(evidence["scaling"]), flush=True)

        # 4. Invariants (this run's jobs).
        failed = sql(f"SELECT count(*) FROM jobs WHERE id IN ({id_list}) AND state<>'succeeded'")
        bad = sql(f"""SELECT count(*) FROM jobs j WHERE j.id IN ({id_list}) AND
                      (SELECT count(*) FROM attempts a WHERE a.job_id=j.id AND a.state='succeeded') <> 1""")
        mismatch = sql(f"""SELECT count(*) FROM jobs j JOIN attempts a ON a.job_id=j.id
                           WHERE j.id IN ({id_list}) AND a.state='succeeded' AND a.token<>j.token""")
        assert failed == "0" and bad == "0" and mismatch == "0", (failed, bad, mismatch)
        evidence["invariants"] = {"jobs": len(jobs), "all_succeeded": True,
                                  "exactly_one_accepted_attempt_each": True, "accepted_token_matches": True,
                                  "total_attempts": int(sql(f"SELECT count(*) FROM attempts WHERE job_id IN ({id_list})")),
                                  "passed": True}
        print("invariants:", json.dumps(evidence["invariants"]), flush=True)
    except Exception as e:
        ok = False
        evidence["error"] = f"{type(e).__name__}: {e}"
        print("FAILED:", evidence["error"], flush=True)
    finally:
        pf.terminate()
        kubectl("scale", "deploy/worker", "--replicas=2", check=False)
    out = ROOT / "docs" / "evidence" / "stage3-kubernetes.json"
    out.write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"wrote {out.relative_to(ROOT)}: {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


def _try(f):
    try:
        f()
        return True
    except OSError:
        return False


if __name__ == "__main__":
    main()
