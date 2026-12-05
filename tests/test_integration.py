import os
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def client():
    base = os.getenv("TASKFLOW_TEST_URL")
    if not base:
        pytest.skip("Set TASKFLOW_TEST_URL to run against a Compose stack")
    with httpx.Client(base_url=base, timeout=5) as session:
        assert session.get("/api/health").json()["status"] == "ok"
        yield session


def wait_for(client, path, status, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(path)
        response.raise_for_status()
        job = response.json()
        if job["status"] == status:
            return job
        time.sleep(0.4)
    pytest.fail(f"{path} did not reach {status}: {job}")


def submit(client, spec):
    response = client.post("/api/jobs", json=spec)
    assert response.status_code == 202, response.text
    return "/api/jobs/" + response.json()["ids"][0]


def test_batch_and_idempotency(client):
    payload = {"jobs": [{"kind": "image"}, {"kind": "report", "payload": {"rows": 3}}]}
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post("/api/jobs/batch", json=payload, headers=key)
    second = client.post("/api/jobs/batch", json=payload, headers=key)
    assert first.status_code == second.status_code == 202
    assert first.json()["ids"] == second.json()["ids"]
    assert second.json()["replayed"]
    assert client.post("/api/jobs", json={"kind": "simulate"}, headers=key).status_code == 409
    image_id, report_id = first.json()["ids"]
    assert wait_for(client, f"/api/jobs/{image_id}", "completed")["result"]["width"] == 128
    report = wait_for(client, f"/api/jobs/{report_id}", "completed")
    assert report["result"]["csv"].splitlines()[-1] == "3,9"


def test_schedule_and_retry(client):
    due = datetime.now(timezone.utc) + timedelta(seconds=3)
    path = submit(client, {"kind": "simulate", "run_at": due.isoformat(),
                           "payload": {"fail_until": 1, "duration_ms": 50}})
    assert client.get(path).json()["status"] == "pending"
    job = wait_for(client, path, "completed")
    assert job["attempts"] == 2
    assert datetime.fromisoformat(job["finished_at"]) >= due + timedelta(seconds=1)
    assert job["error"] is None


def test_dead_letter(client):
    path = submit(client, {"kind": "simulate", "max_attempts": 1,
                           "payload": {"fail_until": 1, "duration_ms": 50}})
    failed = wait_for(client, path, "failed")
    assert failed["error"] == "Simulated handler failure"
    assert failed["id"] in {row["id"] for row in client.get("/api/dead-letter").json()}


def test_observability(client):
    assert client.get("/api/workers").json()
    metrics = client.get("/api/metrics").json()
    assert len(metrics["series"]) == 12
    assert metrics["counts"]["completed"] >= 1
    response = client.post("/api/jobs/batch", json={"jobs": [{"kind": "report"}] * 26})
    assert response.status_code == 422


def test_actual_process_failure_is_isolated_and_recovered(client):
    main_workers = {row["id"] for row in client.get("/api/workers").json()}
    response = client.post("/api/demo/recovery")
    assert response.status_code == 202, response.text
    run_path = f"/api/demo/runs/{response.json()['id']}"
    assert client.post("/api/demo/compare").status_code == 409
    result = wait_for(client, run_path, "completed")["result"]["recovery"]
    assert result["recovered"] == result["jobs"] == 1
    assert 0 < result["seconds_after_kill"] < 25
    assert {row["id"] for row in client.get("/api/workers").json()} == main_workers
