from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from redis import Redis
from redis.exceptions import ResponseError

from .config import DATABASE_URL, GROUP, LEASE_SECONDS, REDIS_URL

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False,
                      kwargs={"row_factory": dict_row})
redis = Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=3)


@contextmanager
def db():
    pool.open()
    with pool.connection() as connection:
        yield connection


def initialize():
    with db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(67101)")
        connection.execute(Path(__file__).with_name("schema.sql").read_text())


def stream(scope):
    return f"taskflow:stream:{scope}"


def ensure_group(scope):
    try:
        redis.xgroup_create(stream(scope), GROUP, id="0", mkstream=True)
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


def insert_jobs(connection, scope, specs):
    ids = [uuid4() for _ in specs]
    now = datetime.now(timezone.utc)
    with connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO jobs (id, scope, kind, payload, due_at, max_attempts)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            [(job_id, scope, spec.kind, Jsonb(spec.payload.model_dump()),
              spec.run_at or now, spec.max_attempts) for job_id, spec in zip(ids, specs)],
        )
    return ids


def claim(scope, job_id, worker):
    with db() as connection:
        return connection.execute(
            """UPDATE jobs SET status='processing', worker=%s, token=%s,
                   attempts=attempts+1, lease_until=now() + %s * interval '1 second'
               WHERE id=%s AND scope=%s AND status='pending' AND due_at <= now()
               RETURNING *""",
            (worker, uuid4(), LEASE_SECONDS, job_id, scope),
        ).fetchone()


def finish(job, result=None, error=None):
    from .workloads import retry_delay

    with db() as connection:
        if error and job["attempts"] < job["max_attempts"]:
            connection.execute(
                """UPDATE jobs SET status='pending', due_at=now() + %s * interval '1 second',
                       dispatched_at=NULL, token=NULL, worker=NULL, lease_until=NULL, error=%s
                   WHERE id=%s AND token=%s AND lease_until > now()""",
                (retry_delay(job["attempts"]), error, job["id"], job["token"]),
            )
            return
        connection.execute(
            """UPDATE jobs SET status=%s, result=%s, error=%s, finished_at=now(),
                   token=NULL, lease_until=NULL
               WHERE id=%s AND token=%s AND lease_until > now()""",
            ("failed" if error else "completed", Jsonb(result), error, job["id"], job["token"]),
        )


def dispatch(scope):
    with db() as connection:
        # Lease expirations consume an attempt, just like handler errors.
        connection.execute(
            """UPDATE jobs SET status=CASE WHEN attempts < max_attempts THEN 'pending' ELSE 'failed' END,
                   recoveries=recoveries+1, error='Worker lease expired', token=NULL,
                   worker=NULL, lease_until=NULL, dispatched_at=NULL,
                   finished_at=CASE WHEN attempts >= max_attempts THEN now() END
               WHERE scope=%s AND status='processing' AND lease_until <= now()""",
            (scope,),
        )
        rows = connection.execute(
            """SELECT id FROM jobs WHERE scope=%s AND status='pending' AND due_at <= now()
                 AND (dispatched_at IS NULL OR dispatched_at < now() - interval '30 seconds')
               ORDER BY due_at LIMIT 100 FOR UPDATE SKIP LOCKED""",
            (scope,),
        ).fetchall()
        if rows:
            with redis.pipeline(transaction=False) as batch:
                for row in rows:
                    batch.xadd(stream(scope), {"id": str(row["id"])})
                batch.execute()
            connection.execute("UPDATE jobs SET dispatched_at=now() WHERE id=ANY(%s)",
                               ([row["id"] for row in rows],))
