import hashlib
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from .config import DEMO_ENABLED, MAX_OPEN_JOBS
from .store import db, initialize, pool, redis
from .workloads import JobSpec

Status = Literal["pending", "processing", "completed", "failed"]
JOB_FIELDS = """id, kind, status, created_at, due_at, finished_at,
                worker, attempts, max_attempts, recoveries, error"""


class Batch(BaseModel):
    jobs: list[JobSpec] = Field(min_length=1, max_length=25)


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield
    pool.close()


app = FastAPI(title="TaskFlow", version="1.0.0", lifespan=lifespan,
              docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")


@app.exception_handler(RedisError)
@app.exception_handler(OperationalError)
async def unavailable(request, error):
    return JSONResponse({"detail": "A TaskFlow dependency is unavailable"}, status_code=503)


def rate_limit(request, bucket, per_minute):
    # Nginx rewrites the forwarded address using the socket peer.
    address = request.client.host if request.client else "unknown"
    minute = int(time.time() // 60)
    limits = [(f"taskflow:limit:{bucket}:{address}:{minute}", per_minute),
              (f"taskflow:limit:{bucket}:all:{minute}", per_minute * 5)]
    with redis.pipeline() as batch:
        for key, _ in limits:
            batch.incr(key)
            batch.expire(key, 65, nx=True)
        counts = batch.execute()[::2]
    if any(count > limit for count, (_, limit) in zip(counts, limits)):
        raise HTTPException(429, "Rate limit reached", headers={"Retry-After": str(60 - int(time.time() % 60))})


def submit(specs, key):
    from .store import insert_jobs

    canonical = Batch(jobs=specs).model_dump_json()
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    with db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(67102)")
        if key:
            existing = connection.execute("SELECT fingerprint, ids FROM submissions WHERE key=%s",
                                          (key,)).fetchone()
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise HTTPException(409, "Idempotency key was used for a different request")
                return {"ids": existing["ids"], "replayed": True}
        current = connection.execute(
            """SELECT count(*) FROM jobs WHERE scope='main' AND status IN ('pending','processing')"""
        ).fetchone()["count"]
        if current + len(specs) > MAX_OPEN_JOBS:
            raise HTTPException(429, "The queue is full", headers={"Retry-After": "10"})
        ids = insert_jobs(connection, "main", specs)
        if key:
            connection.execute("INSERT INTO submissions (key,fingerprint,ids) VALUES (%s,%s,%s)",
                               (key, fingerprint, ids))
        return {"ids": ids, "replayed": False}


IdempotencyKey = Annotated[str | None, Header(max_length=128, min_length=1)]


@app.post("/api/jobs", status_code=202)
def create_job(request: Request, spec: JobSpec, idempotency_key: IdempotencyKey = None):
    rate_limit(request, "write", 30)
    return submit([spec], idempotency_key)


@app.post("/api/jobs/batch", status_code=202)
def create_batch(request: Request, batch: Batch, idempotency_key: IdempotencyKey = None):
    rate_limit(request, "write", 30)
    return submit(batch.jobs, idempotency_key)


@app.get("/api/jobs")
def list_jobs(status: Status | None = None, limit: int = Query(50, ge=1, le=100),
              offset: int = Query(0, ge=0, le=10000)):
    with db() as connection:
        if status:
            rows = connection.execute(
                f"""SELECT {JOB_FIELDS} FROM jobs WHERE scope='main' AND status=%s
                    ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""", (status, limit, offset))
        else:
            rows = connection.execute(
                f"""SELECT {JOB_FIELDS} FROM jobs WHERE scope='main'
                    ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""", (limit, offset))
        return rows.fetchall()


@app.get("/api/dead-letter")
def dead_letter(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
    return list_jobs("failed", limit, offset)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: UUID):
    with db() as connection:
        row = connection.execute(
            f"SELECT {JOB_FIELDS},payload,result FROM jobs WHERE scope='main' AND id=%s",
            (job_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Job not found")
    return row


@app.get("/api/workers")
def workers():
    keys = list(redis.scan_iter("taskflow:worker:main:*"))
    with redis.pipeline() as batch:
        for key in keys:
            batch.hgetall(key)
        workers = batch.execute()
    return sorted((worker for worker in workers if worker), key=lambda worker: worker["id"])


@app.get("/api/metrics")
def metrics():
    with db() as connection:
        counts = connection.execute(
            """SELECT status,count(*) FROM jobs WHERE scope='main' GROUP BY status"""
        ).fetchall()
        series = connection.execute(
            """SELECT extract(epoch FROM bucket)::bigint AS at, count(jobs.id) AS completed
               FROM generate_series(
                   date_bin('5 seconds',now(), '2000-01-01'::timestamptz)-interval '55 seconds',
                   date_bin('5 seconds',now(), '2000-01-01'::timestamptz), interval '5 seconds'
               ) AS bucket LEFT JOIN jobs ON scope='main' AND status='completed'
                  AND finished_at >= bucket AND finished_at < bucket + interval '5 seconds'
               GROUP BY bucket ORDER BY bucket"""
        ).fetchall()
        totals = connection.execute(
            """SELECT coalesce(sum(recoveries),0) AS recoveries,
                      count(*) FILTER (WHERE status='completed' AND finished_at > now()-interval '60 seconds')
                          AS completed_last_minute
               FROM jobs WHERE scope='main'"""
        ).fetchone()
    return {"counts": {row["status"]: row["count"] for row in counts}, "series": series, **totals}


@app.get("/api/health")
def health():
    with db() as connection:
        connection.execute("SELECT 1")
    redis.ping()
    return {"status": "ok", "demo_enabled": DEMO_ENABLED}


@app.post("/api/demo/{mode}", status_code=202)
def start_demo(request: Request, mode: Literal["compare", "recovery"]):
    if not DEMO_ENABLED:
        raise HTTPException(404, "Demo is disabled")
    rate_limit(request, "demo", 4)
    with db() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(67103)")
        if connection.execute("SELECT 1 FROM trials WHERE status IN ('pending','running') LIMIT 1").fetchone():
            raise HTTPException(409, "A demo is already running")
        trial_id = uuid4()
        connection.execute("INSERT INTO trials (id,mode) VALUES (%s,%s)", (trial_id, mode))
    return {"id": trial_id, "status": "pending", "mode": mode}


@app.get("/api/demo/runs/{trial_id}")
def get_demo(trial_id: UUID):
    with db() as connection:
        row = connection.execute("SELECT id,mode,status,result FROM trials WHERE id=%s",
                                 (trial_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Trial not found")
    return row
