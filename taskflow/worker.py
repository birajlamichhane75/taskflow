import argparse
import logging
import socket
import time
from uuid import uuid4

from psycopg import Error as DatabaseError
from redis.exceptions import RedisError

from .config import GROUP, LEASE_SECONDS
from .store import claim, dispatch, ensure_group, finish, initialize, redis, stream
from .workloads import run

log = logging.getLogger(__name__)


def heartbeat(scope, worker, job_id=""):
    key = f"taskflow:worker:{scope}:{worker}"
    with redis.pipeline() as batch:
        batch.hset(key, mapping={"id": worker, "job_id": job_id, "seen": time.time()})
        batch.expire(key, 7)
        batch.execute()


def worker_loop(scope, worker):
    initialize()
    queue = stream(scope)
    reclaim_at = 0
    cursor = "0-0"
    while True:
        try:
            heartbeat(scope, worker)
            messages = []
            if time.monotonic() >= reclaim_at:
                ensure_group(scope)
                cursor, messages, _ = redis.xautoclaim(
                    queue, GROUP, worker, LEASE_SECONDS * 1000, start_id=cursor, count=1)
                reclaim_at = time.monotonic() + 1
            if not messages:
                batches = redis.xreadgroup(GROUP, worker, {queue: ">"}, count=1, block=500)
                messages = batches[0][1] if batches else []
            for message_id, message in messages:
                job = claim(scope, message["id"], worker)
                if job:
                    heartbeat(scope, worker, message["id"])
                    try:
                        result = run(job["kind"], job["payload"], job["attempts"])
                    except Exception as error:
                        log.warning("Job %s failed: %s", job["id"], error)
                        finish(job, error=str(error))
                    else:
                        finish(job, result=result)
                with redis.pipeline() as batch:
                    batch.xack(queue, GROUP, message_id)
                    batch.xdel(queue, message_id)
                    batch.execute()
        except (RedisError, DatabaseError):
            log.exception("Worker dependency unavailable")
            time.sleep(1)


def scheduler_loop():
    from .demo import maintain

    initialize()
    while True:
        try:
            dispatch("main")
            maintain()
        except (RedisError, DatabaseError):
            log.exception("Scheduler dependency unavailable")
        time.sleep(0.25)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", default="main")
    parser.add_argument("--name", default=f"{socket.gethostname()}-{uuid4().hex[:6]}")
    parser.add_argument("--scheduler", action="store_true")
    args = parser.parse_args()
    if args.scheduler:
        scheduler_loop()
    else:
        worker_loop(args.scope, args.name)
