#!/usr/bin/env bash
# Pull the latest code from GitHub and rebuild, keeping the data testers created.
set -euo pipefail
cd /opt/paf-cps
git pull --ff-only
docker compose -f docker-compose.yml -f deploy/docker-compose.public.yml up -d --build --wait --wait-timeout 900
echo "Updated to $(git log --oneline -1)."
