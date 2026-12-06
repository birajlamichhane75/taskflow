"""Check HTTPS, submission, and worker execution on a deployed TaskFlow instance."""
import argparse
import json
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


def read_json(base, path, payload=None, key=None):
    headers = {"Idempotency-Key": key, "Content-Type": "application/json"} if key else {}
    data = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(base + path, data=data, headers=headers), timeout=10) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Public HTTPS dashboard origin")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.path not in ("", "/"):
        parser.error("Provide an HTTPS dashboard origin")
    base = f"https://{url.netloc}"
    with urlopen(f"http://{url.netloc}/", timeout=10) as response:
        if not response.url.startswith(base + "/") or b"TaskFlow" not in response.read():
            raise RuntimeError("HTTP did not redirect to the TaskFlow HTTPS dashboard")
    if read_json(base, "/api/health")["status"] != "ok":
        raise RuntimeError("TaskFlow dependencies are unhealthy")
    workers = read_json(base, "/api/workers")
    if not workers:
        raise RuntimeError("No live workers")

    key = str(uuid4())
    spec = {"kind": "simulate", "payload": {"duration_ms": 50}}
    submitted = read_json(base, "/api/jobs", spec, key)
    replayed = read_json(base, "/api/jobs", spec, key)
    if not replayed["replayed"] or submitted["ids"] != replayed["ids"]:
        raise RuntimeError("Idempotent submission failed")

    job_id = submitted["ids"][0]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        job = read_json(base, f"/api/jobs/{job_id}")
        if job["status"] == "completed":
            print(f"HTTPS, dependencies, {len(workers)} active workers, and job {job_id} verified.")
            return
        if job["status"] == "failed":
            raise RuntimeError(f"Smoke job failed: {job['error']}")
        time.sleep(0.5)
    raise TimeoutError(f"Job {job_id} did not complete")


if __name__ == "__main__":
    main()
