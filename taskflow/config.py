import os

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://taskflow:taskflow@localhost:5432/taskflow")
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
DEMO_ENABLED = os.environ.get("DEMO_ENABLED", "true").lower() == "true"
GROUP = "workers"
LEASE_SECONDS = 10
MAX_OPEN_JOBS = 200
