"""Run isolated demo trials through the actual HTTP API and print raw results."""
import argparse
import json
import os
import platform
from datetime import datetime, timezone
from statistics import median
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(url, method="GET"):
    while True:
        try:
            with urlopen(Request(url, method=method), timeout=10) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code != 429:
                raise
            time.sleep(int(error.headers.get("Retry-After", 1)) + 1)


def trial(base, mode):
    started = request(f"{base}/api/demo/{mode}", "POST")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        current = request(f"{base}/api/demo/runs/{started['id']}")
        if current["status"] == "completed":
            return current["result"]
        if current["status"] == "failed":
            raise RuntimeError(current["result"]["error"])
        time.sleep(0.5)
    raise TimeoutError(mode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    comparisons = [trial(args.url, "compare") for _ in range(args.runs)]
    recoveries = [trial(args.url, "recovery")["recovery"] for _ in range(args.runs)]
    one = median(row["one"]["jobs_per_second"] for row in comparisons)
    four = median(row["four"]["jobs_per_second"] for row in comparisons)
    print(json.dumps({
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "client_platform": platform.platform(),
        "visible_logical_cpus": os.cpu_count(),
        "comparisons": comparisons,
        "recoveries": recoveries,
        "summary": {
            "median_one_worker_jobs_per_second": one,
            "median_four_worker_jobs_per_second": four,
            "median_throughput_ratio": round(four / one, 2),
            "recovered_jobs": sum(row["recovered"] for row in recoveries),
            "abandoned_jobs": len(recoveries),
            "median_seconds_after_kill": median(row["seconds_after_kill"] for row in recoveries),
        },
    }, indent=2))


if __name__ == "__main__":
    main()
