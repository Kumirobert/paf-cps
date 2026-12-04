#!/usr/bin/env bash
# Put the public demo back to its original state (deletes everything testers did), keeping .env.
set -euo pipefail
cd /opt/paf-cps
docker compose -f docker-compose.yml -f deploy/docker-compose.public.yml down -v
docker compose -f docker-compose.yml -f deploy/docker-compose.public.yml up -d --wait --wait-timeout 900
echo "Demo reset."
