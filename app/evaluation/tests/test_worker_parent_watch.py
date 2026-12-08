import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from app.apis.worker import PARENT_PID_ENV, wait_for_process_exit

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def test_wait_returns_when_the_process_exits():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    started = time.time()
    wait_for_process_exit(process.pid, poll_seconds=0.1)
    assert time.time() - started < 15
    process.wait(5)


def test_wait_returns_at_once_for_a_missing_process():
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(10)
    started = time.time()
    wait_for_process_exit(process.pid, poll_seconds=0.1)
    assert time.time() - started < 5


def test_watcher_does_not_block_heavy_imports_and_stops_with_parent():
    child = textwrap.dedent(f"""
        import os, sys, threading, time
        sys.path.insert(0, {str(PROJECT_ROOT)!r})
        from app.apis.worker import wait_for_process_exit
        gone = threading.Event()
        threading.Thread(target=lambda: (wait_for_process_exit(int(os.environ[{PARENT_PID_ENV!r}]), 0.2), gone.set()),
                         daemon=True).start()
        time.sleep(0.3)
        import numpy, pandas          # hung forever with the old stdin watcher on Windows
        print("IMPORTED", flush=True)
        print("PARENT_GONE" if gone.wait(30) else "PARENT_NOT_NOTICED", flush=True)
    """)
    parent = textwrap.dedent(f"""
        import os, subprocess, sys, time
        env = dict(os.environ, {PARENT_PID_ENV}=str(os.getpid()))
        subprocess.Popen([sys.executable, "-c", {child!r}], env=env, stdin=subprocess.DEVNULL)
        time.sleep(float(sys.argv[1]))
        os._exit(0)
    """)
    out = subprocess.run([sys.executable, "-c", parent, "20"], capture_output=True, text=True, timeout=120)
    assert "IMPORTED" in out.stdout, f"child hung importing numpy/pandas: {out.stdout!r} {out.stderr!r}"
    assert "PARENT_GONE" in out.stdout, f"child did not notice its parent exit: {out.stdout!r}"


def test_supervisor_passes_its_pid_and_no_stdin_pipe(monkeypatch):
    from app.apis import worker

    seen = {}

    class FakePopen:
        pid = 4242

        def __init__(self, args, env=None, stdin=None, **kwargs):
            seen["env"], seen["stdin"] = env, stdin

        def poll(self):
            return None

    monkeypatch.setattr(worker.subprocess, "Popen", FakePopen)
    worker.WorkerProcesses(1)._spawn({"name": "worker-1"})
    assert seen["env"][PARENT_PID_ENV] == str(os.getpid())
    assert seen["stdin"] is subprocess.DEVNULL
