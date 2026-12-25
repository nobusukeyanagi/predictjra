"""Wait for a compatible immutable Pages checkout; never weaken replay audits.

This belongs to publication orchestration, not the frozen research runtime.
It only refreshes the disposable Pages checkout and requests the existing
serialized reconstruction workflow. No canonical data is written.
"""
import json
import os
import re
import subprocess
import sys
import time

REPLAY_WORKFLOW = "production-replay.yml"
POLL_SECONDS = 20
DISPATCH_COOLDOWN = 120
TIMEOUT_SECONDS = 90 * 60
MAX_TRANSIENT_FAILURES = 5

def command(*args, timeout=60):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()

def replay_needed():
    answer = command(sys.executable, "scripts/production_replay.py", "--needed")
    if answer not in ("true", "false"):
        raise ValueError("Unexpected replay readiness response")
    return answer == "true"

def refresh_checkout():
    """Refresh only while waiting; after readiness, the build keeps this HEAD."""
    head = command("git", "rev-parse", "HEAD")
    remote = command("git", "ls-remote", "--exit-code", "origin", "refs/heads/main")
    sha, ref = remote.split()
    if ref != "refs/heads/main" or not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("Invalid main revision")
    if sha != head:
        command("git", "fetch", "--no-tags", "--depth=1", "origin", "refs/heads/main", timeout=300)
        command("git", "reset", "--hard", "FETCH_HEAD", timeout=300)

def replay_active():
    repo = os.environ["GITHUB_REPOSITORY"]
    result = json.loads(command("gh", "api",
        f"repos/{repo}/actions/workflows/{REPLAY_WORKFLOW}/runs?branch=main&per_page=30"))
    return any(r["status"] != "completed" for r in result["workflow_runs"])

def dispatch_replay():
    command("gh", "workflow", "run", REPLAY_WORKFLOW, "--ref", "main", timeout=30)

def wait_until_ready(needed=replay_needed, refresh=refresh_checkout,
                     active=replay_active, dispatch=dispatch_replay,
                     sleep=time.sleep, clock=time.monotonic,
                     timeout=TIMEOUT_SECONDS, emit=print):
    deadline = clock() + timeout
    last_dispatch = float("-inf")
    waiting = False
    transient_failures = 0
    while True:
        # A ready checkout is immutable for all subsequent build/audit steps.
        # Do not fetch again after this check, even if main advances.
        if not needed():
            emit("REPLAY READY: Pages will build the verified checkout")
            return
        if not waiting:
            emit("REPLAY WAIT: race data or adoption changed; wait before building Pages")
            waiting = True
        if clock() >= deadline:
            raise TimeoutError("Replay did not become ready before publication deadline; previous deployment retained")
        # A queued/running 03 already handles reconstruction. Request only if
        # no such run exists, with a cooldown for GitHub API visibility lag.
        try:
            if clock() - last_dispatch >= DISPATCH_COOLDOWN and not active():
                dispatch()
                last_dispatch = clock()
                emit("REPLAY REQUEST: reconstruction requested")
            transient_failures = 0
        except (OSError, subprocess.SubprocessError) as exc:
            transient_failures += 1
            if transient_failures >= MAX_TRANSIENT_FAILURES:
                raise RuntimeError("Cannot coordinate production replay") from exc
            emit(f"REPLAY WAIT: transient workflow request failure ({transient_failures}/{MAX_TRANSIENT_FAILURES})")
        sleep(min(POLL_SECONDS, max(0, deadline-clock())))
        # A failed fetch must not make the old checkout look newly verified.
        # Keep the current immutable HEAD, retry transient Git/network failures.
        try:
            refresh()
        except (OSError, subprocess.SubprocessError) as exc:
            emit(f"REPLAY WAIT: transient checkout refresh failure: {type(exc).__name__}")

if __name__ == "__main__":
    wait_until_ready(emit=lambda msg: print(msg, flush=True))
