# TaskFlow — Distributed Task Processing Engine

TaskFlow runs scheduled background jobs across concurrent workers. A FastAPI
service accepts requests, PostgreSQL stores job state, and Redis Streams
delivers work through a consumer group. The React dashboard exposes job
history, live workers, throughput, and two isolated experiments.

## Run locally

Install Docker Engine with Docker Compose v2. From the project root, run:

```sh
docker compose up --build --wait --scale worker=4
```

Open [the dashboard](http://localhost:3000) or [the OpenAPI reference](http://localhost:3000/api/docs).
Use **Submit jobs** to run a simulation, generate a PNG thumbnail, or create a
CSV report. Submit up to 25 jobs together or schedule them up to 24 hours
ahead. The job detail dialog displays the thumbnail or downloads the CSV.
The Demo Lab starts bounded worker experiments and reports measured results.

Use `docker compose up -d --scale worker=1` to reduce the main pool and
`docker compose up -d --scale worker=4` to increase it. During scale-down,
an interrupted attempt is handled by lease recovery. Use
`docker compose down` to stop the stack while retaining its data.
The optional [environment example](.env.example) lists local defaults.

## Architecture

```mermaid
flowchart LR
    Dashboard["React dashboard"] --> Nginx
    Nginx --> API["FastAPI"]
    API --> PG[("PostgreSQL<br/>jobs, idempotency, trials")]
    API --> Redis[("Redis<br/>Streams, heartbeats, rate limits")]
    Scheduler --> PG
    Scheduler -->|"XADD due jobs"| Redis
    Redis -->|"consumer group"| Workers["Worker pool"]
    Workers -->|"claim and finish"| PG
    Workers -->|"acknowledge and heartbeat"| Redis
    Demo["Demo runner"] --> PG
    Demo -->|"isolated stream per trial"| Redis
```

```mermaid
stateDiagram-v2
    [*] --> Pending: Accepted or scheduled
    Pending --> Processing: Worker claims job with a lease
    Processing --> Completed: Result committed
    Processing --> Pending: Retry or abandoned attempt with budget remaining
    Processing --> Failed: Attempt budget exhausted
    Completed --> [*]
    Failed --> [*]
```

- **Scheduling and delivery.** The scheduler locks due rows with
  `FOR UPDATE SKIP LOCKED`, writes job IDs to Redis, and records the dispatch in
  PostgreSQL. If Redis loses an unclaimed message, the scheduler republishes
  the pending row after 30 seconds. An ambiguous write can create duplicate
  delivery. Claiming is a conditional database update.
- **Worker recovery.** Each attempt has a unique token and a 10-second lease.
  The scheduler requeues expired attempts, and workers reclaim idle Stream
  entries using `XAUTOCLAIM`. An expired attempt cannot commit a result. Workers
  acknowledge the stream after the database update. Heartbeats expire after
  seven seconds. The built-in handlers finish within the lease under normal
  conditions and do not renew it.
- **Retries and dead letters.** Handler errors retry after 1, 2, 4, then 8
  seconds, up to the configured attempt budget. A worker crash also uses an
  attempt. Exhausted jobs stay in PostgreSQL as durable dead letters for
  inspection. Replay by submitting a new job.
- **Idempotency.** A client key and request fingerprint are recorded in the
  same transaction as the jobs. Identical requests return the original IDs.
  A different request using the same key returns 409. A worker attempt may
  run again after a crash. Built-in handlers have no external side effects.
  Extensions that write outside TaskFlow should make those writes idempotent.
- **Isolation and retention.** The demo runner launches real subprocesses
  with unique scopes, consumes at most one trial at a time, and cleans up
  after each trial. Finished jobs, trial records, and idempotency keys have
  24-hour retention. The dashboard polls every two seconds.

## REST API

| Method and path | Purpose |
| --- | --- |
| `POST /api/jobs` | Accept one job and return its ID |
| `POST /api/jobs/batch` | Atomically accept 1–25 jobs |
| `GET /api/jobs` | List jobs with optional `status`, `limit`, and `offset` |
| `GET /api/jobs/{id}` | Inspect status, attempts, schedule, error, and output |
| `GET /api/dead-letter` | List exhausted jobs with optional pagination |
| `GET /api/workers` | List live heartbeats and current job IDs |
| `GET /api/metrics` | Read status counts, completion buckets, and recoveries |
| `GET /api/health` | Verify dependencies and read demo availability |
| `POST /api/demo/compare` | Compare one worker with a four-worker pool |
| `POST /api/demo/recovery` | Kill an isolated worker during a job |
| `GET /api/demo/runs/{id}` | Retrieve trial status and results |

```sh
curl -fsS http://localhost:3000/api/jobs \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: my-first-taskflow-job' \
  -d '{"kind":"simulate","payload":{"duration_ms":350,"fail_until":1},"max_attempts":3}'
```

The response is HTTP 202 with `ids` and `replayed`. Batch requests use
`{"jobs":[...]}`. Jobs accept an optional timezone-aware ISO 8601 `run_at`
and `max_attempts` between one and five. The workload kinds are `simulate`
(50–4,000 ms and optional initial failures), `image` (32–256 px thumbnail
from a generated image), and `report` (1–500 synthetic CSV rows).

The gateway limits request bodies to 32 KiB and applies per-client and
aggregate request throttling. The API allows 30 submissions and four demo
requests per client per minute, with aggregate ceilings at five times those
values. At most 200 jobs can be pending or processing in the main queue.
A full queue or exceeded rate returns HTTP 429. A second concurrent demo
returns HTTP 409. Treat requests and outputs in a public install as visible
to other visitors. The demo accepts bounded parameters and synthetic data.

## Tests and benchmarks

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-test.txt
pytest -q -m 'not integration'
TASKFLOW_TEST_URL=http://localhost:3000 pytest -q
python scripts/benchmark.py --url http://localhost:3000 --runs 3
```

GitHub Actions builds the frontend and backend in Docker, starts PostgreSQL,
Redis, four worker containers, and the gateway, then runs the unit and
integration suites. The integration suite checks batch results, idempotency,
scheduling, retries, dead letters, observability, and recovery after a real
worker process is killed.

The benchmark submits 24 simulated 220 ms jobs to each pool after workers
are healthy. Throughput uses elapsed time from job submission to the last
completion. Each recovery trial terminates a worker with a running 1.8-second
job and measures from termination through successful completion by a replacement.
These are results for this workload and environment. Throughput for CPU-heavy
tasks will depend on available CPU and job cost.

### Verified local results

Measured on December 5, 2026 in a Linux x86-64 environment with three visible
logical CPUs. Each row summarizes three runs. The PostgreSQL and Redis containers
ran separately. To fit the local Docker storage budget, the API, scheduler,
demo runner, and four main worker processes shared one backend container.
The dashboard used the production build through a local HTTP proxy.

| Measurement | Result |
| --- | --- |
| One worker median throughput | 4.44 jobs/s |
| Four workers median throughput | 17.62 jobs/s |
| Ratio of median throughputs | 3.97× |
| Abandoned jobs recovered | 3 of 3 |
| Median time from worker exit to completion | 11.803 seconds |

See [raw results](benchmarks/local.json) for per-run throughput and recovery times.

## Deploy

### Vercel browser demo

[Open the live browser demo](https://taskflow-demo-phi.vercel.app/).

Deploy the repository with `frontend` as the Vercel project root. Its
`vercel.json` selects the browser build. This edition runs the queue in the
visitor’s tab and supports job submission, scheduling, retries, PNG thumbnails,
and CSV reports. Reloading clears the session. The separate Docker deployment
runs the distributed engine, durable storage, and worker-failure experiments.

### Distributed deployment

The [EC2 deployment guide](deploy/README.md) includes the single-host
Compose configuration, Caddy HTTPS setup, network access, and updates.
To publish from the initialized repository, create an empty GitHub repository,
add its URL as `origin`, and push `main`. Review and choose a license before
publication if you want to grant downstream reuse rights.
