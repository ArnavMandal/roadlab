"""SIGTERM drains: the in-flight job completes and no further job is claimed."""

import http.server
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StubRelay(http.server.BaseHTTPRequestHandler):
    calls = []
    lock = threading.Lock()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        with self.lock:
            self.calls.append(self.path)
            claims = self.calls.count("/claim")
        if self.path == "/claim":
            if claims > 1:  # anything after the first claim would be a drain violation
                self.send_response(204)
                self.end_headers()
                return
            job = {"id": "drainjob", "token": "draintoken", "attempt": 1,
                   "spec": {"task": "fake", "label": "fake queue workload", "duration": 2}}
            out = json.dumps(job).encode()
        else:
            out = json.dumps({"id": "drainjob", "state": "succeeded", "token": body.get("token")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


class DrainTests(unittest.TestCase):
    def test_sigterm_finishes_current_job_then_exits(self):
        StubRelay.calls = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubRelay)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            # PYTHONFAULTHANDLER: SIGABRT makes the worker print every thread's stack before dying.
            env = {**os.environ, "RELAY_URL": f"http://127.0.0.1:{server.server_port}",
                   "STORAGE_ROOT": tmp, "ARTIFACT_ROOT": tmp, "PYTHONFAULTHANDLER": "1"}
            proc = subprocess.Popen([sys.executable, "-m", "worker.run", "--name", "drain-test"],
                                    cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
            # Watchdog: never hang the suite. If the worker stalls, dump its stacks and end it.
            watchdog = threading.Timer(60, proc.send_signal, args=(signal.SIGABRT,))
            watchdog.start()
            self.addCleanup(watchdog.cancel)
            self.addCleanup(lambda: proc.poll() is None and proc.kill())
            events = []
            for line in proc.stdout:
                events.append(json.loads(line)["event"])
                if events[-1] == "started":
                    proc.send_signal(signal.SIGTERM)  # mid-job
                if events[-1] == "drained":
                    break
            self.assertEqual(proc.wait(timeout=15), 0, f"worker events: {events}, calls: {StubRelay.calls}")
        self.assertEqual(events[-1], "drained")
        self.assertIn("accepted", events, "in-flight job must complete after SIGTERM")
        self.assertEqual(StubRelay.calls.count("/claim"), 1, "no new claims after SIGTERM")
        self.assertIn("/jobs/drainjob/complete", StubRelay.calls)


if __name__ == "__main__":
    unittest.main()
