# AWS EC2 deployment

TaskFlow runs on one EC2 host with several worker containers. PostgreSQL and
Redis stay on the private Compose network.

1. Launch an Ubuntu LTS EC2 instance after approving its AWS costs. A
   2-vCPU, 4-GiB host is a starting point. Size based on measured load. Allow
   inbound TCP 80/443 and restrict SSH to your admin IP, or use Session Manager.
   Point a DNS record at the instance.
2. Install Docker Engine and Docker Compose v2.24.4 or later from Docker's
   official Ubuntu repository. Enable Docker on boot.
3. Clone the published repository on the host, then create a private environment
   file. Use a hex password so it works directly in the database URL.

   ```sh
   umask 077
   printf 'POSTGRES_PASSWORD=%s\nDEMO_ENABLED=true\nTASKFLOW_DOMAIN=demo.example.com\n' \
     "$(openssl rand -hex 32)" > .env
   ```

   Replace `demo.example.com` with your DNS name. Set `DEMO_ENABLED=false` to
   disable experiments. Queue contents and outputs are visible to visitors.
   Use synthetic inputs only.
4. Verify the configuration without printing the environment and start the stack.

   ```sh
   docker compose -f compose.yaml -f deploy/compose.ec2.yaml config --quiet
   docker compose -f compose.yaml -f deploy/compose.ec2.yaml up -d --build --wait --scale worker=4
   curl --fail https://demo.example.com/api/health
   ```

   Caddy obtains a certificate when DNS resolves and the instance is reachable.
   The proxy makes application rate quotas shared by visitors. Direct Compose
   traffic has per-IP and aggregate quotas.
5. Update by fetching a reviewed revision and rerunning the start command.
   Inspect issues with `docker compose -f compose.yaml -f deploy/compose.ec2.yaml logs --tail=100`.
   Back up PostgreSQL with `pg_dump` and protect the persistent volumes.
   A normal `down` retains the data. Removing volumes erases it.

A host outage interrupts this single-instance deployment. PostgreSQL is the
durable source of truth. Restore it from backup after host loss. The scheduler
can rebuild pending delivery after Redis loss. For a private demo, enforce
access at the HTTPS edge.
