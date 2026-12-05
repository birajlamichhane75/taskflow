"""Run bounded, isolated trials using real worker subprocesses."""
import logging
import subprocess
import sys
import time

from psycopg.types.json import Jsonb

from .config import DEMO_ENABLED
from .store import db, dispatch, initialize, insert_jobs, redis, stream
from .workloads import JobSpec

JOB_COUNT = 24
DURATION_MS = 220
log = logging.getLogger(__name__)


def maintain():
    with db() as connection:
        connection.execute("DELETE FROM submissions WHERE created_at < now() - interval '24 hours'")
        connection.execute("DELETE FROM jobs WHERE finished_at < now() - interval '24 hours'")
        connection.execute("DELETE FROM trials WHERE created_at < now() - interval '24 hours'")
        connection.execute(
            """UPDATE trials SET status='failed', result='{"error":"Demo runner timed out"}'
               WHERE status='running' AND started_at < now() - interval '3 minutes'"""
        )


def launch(scope, name):
    return subprocess.Popen([sys.executable, "-m", "taskflow.worker",
                             "--scope", scope, "--name", name])


def snapshot(scope):
    with db() as connection:
        return connection.execute(
            """SELECT count(*) FILTER (WHERE status='completed') AS completed,
                      count(*) FILTER (WHERE status='processing') AS processing,
                      coalesce(sum(recoveries),0) AS recoveries,
                      extract(epoch FROM max(finished_at)-min(created_at))::float AS elapsed
               FROM jobs WHERE scope=%s""",
            (scope,),
        ).fetchone()


def wait_for(scope, predicate, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        dispatch(scope)
        state = snapshot(scope)
        if predicate(state):
            return state
        time.sleep(0.05)
    raise TimeoutError("Trial did not finish in time")


def measure(scope, worker_count, crash=False):
    workers = []
    count = 1 if crash else JOB_COUNT
    payload = {"duration_ms": 1800 if crash else DURATION_MS}
    try:
        initial = 1 if crash else worker_count
        workers.extend(launch(scope, f"worker-{index + 1}") for index in range(initial))
        deadline = time.monotonic() + 10
        while redis.exists(*(f"taskflow:worker:{scope}:worker-{i + 1}" for i in range(initial))) != initial:
            if time.monotonic() >= deadline:
                raise TimeoutError("Demo workers did not become healthy")
            time.sleep(0.05)

        with db() as connection:
            insert_jobs(connection, scope, [JobSpec(kind="simulate", payload=payload)] * count)
        killed_at = None
        if crash:
            wait_for(scope, lambda state: state["processing"] == 1)
            workers[0].kill()
            workers[0].wait(timeout=5)
            killed_at = time.monotonic()
            workers.append(launch(scope, "replacement"))
        state = wait_for(scope, lambda current: current["completed"] == count)
        result = {"workers": worker_count, "jobs": count, "duration_ms": payload["duration_ms"],
                  "elapsed_seconds": round(state["elapsed"], 3),
                  "jobs_per_second": round(count / state["elapsed"], 2),
                  "recovered": state["recoveries"]}
        if killed_at is not None:
            result["seconds_after_kill"] = round(time.monotonic() - killed_at, 3)
        return result
    finally:
        for process in workers:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
        keys = list(redis.scan_iter(f"taskflow:worker:{scope}:*"))
        redis.delete(stream(scope), *keys)
        with db() as connection:
            connection.execute("DELETE FROM jobs WHERE scope=%s", (scope,))


def run_trial():
    with db() as connection:
        trial = connection.execute(
            """UPDATE trials SET status='running', started_at=now() WHERE id=(
                   SELECT id FROM trials WHERE status='pending' ORDER BY created_at
                   LIMIT 1 FOR UPDATE SKIP LOCKED
               ) RETURNING id, mode"""
        ).fetchone()
    if not trial:
        return False
    scope = f"demo-{trial['id']}"
    try:
        if trial["mode"] == "recovery":
            result = {"recovery": measure(scope, 1, crash=True)}
        else:
            result = {"one": measure(f"{scope}-one", 1), "four": measure(f"{scope}-four", 4)}
        status = "completed"
    except Exception:
        log.exception("Demo trial failed")
        result, status = {"error": "Demo did not finish. See the demo service logs."}, "failed"
    with db() as connection:
        connection.execute("UPDATE trials SET status=%s,result=%s WHERE id=%s",
                           (status, Jsonb(result), trial["id"]))
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if DEMO_ENABLED:
        initialize()
        while True:
            try:
                if not run_trial():
                    time.sleep(0.5)
            except Exception:
                log.exception("Demo dependency unavailable")
                time.sleep(2)
    else:
        log.info("Demo is disabled")
