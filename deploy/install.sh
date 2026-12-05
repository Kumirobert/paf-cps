#!/usr/bin/env bash
# One-time setup of a public PAF-CPS demo on a fresh Ubuntu 24.04 server (2 GB RAM or more).
# Run as root:  curl -fsSL https://raw.githubusercontent.com/Kumirobert/paf-cps/main/deploy/install.sh | bash
set -euo pipefail

REPO=https://github.com/Kumirobert/paf-cps.git
DIR=/opt/paf-cps

echo "==> Installing Docker and Git"
if ! command -v docker >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl git
  curl -fsSL https://get.docker.com | sh
fi
command -v git >/dev/null || apt-get install -y -qq git

echo "==> Getting the code"
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else git clone "$REPO" "$DIR"; fi
cd "$DIR"

if [ ! -f .env ]; then
  IP=$(curl -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
  DEFAULT_DOMAIN="${IP//./-}.sslip.io"
  echo
  read -r -p "Web address for the demo [$DEFAULT_DOMAIN]: " DOMAIN </dev/tty
  DOMAIN=${DOMAIN:-$DEFAULT_DOMAIN}
  while true; do
    read -r -s -p "Password to give testers (6+ characters): " PW </dev/tty; echo
    [ ${#PW} -ge 6 ] && break
    echo "Too short, try again."
  done
  while true; do
    read -r -s -p "Password for your own administrator account, robert (different from the testers'): " OPW </dev/tty; echo
    [ ${#OPW} -ge 6 ] && [ "$OPW" != "$PW" ] && break
    echo "Use 6+ characters, different from the testers' password."
  done
  if [ ${#OPW} -lt 12 ]; then
    echo "Note: a short administrator password is easier to guess. Sign-in locks for 15 minutes after 5 wrong tries,"
    echo "      and you can change it later in /opt/paf-cps/.env (see docs/hosting.md)."
  fi
  rnd() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
  cat > .env <<ENV
PAFCPS_ENV=demo
PAFCPS_DOMAIN=$DOMAIN
PAFCPS_DEMO_PASSWORD=$PW
PAFCPS_OWNER_PASSWORD=$OPW
PAFCPS_SECRET_KEY=$(rnd 48)
PAFCPS_DB_PASSWORD=$(rnd 32)
PAFCPS_FEDERATION_TOKEN=$(rnd 32)
ENV
  chmod 600 .env
fi

echo "==> Opening the firewall for SSH and the web"
if command -v ufw >/dev/null; then
  ufw allow OpenSSH >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable >/dev/null
fi

echo "==> Building and starting (5 to 10 minutes the first time)"
docker compose -f docker-compose.yml -f deploy/docker-compose.public.yml up -d --build --wait --wait-timeout 900

DOMAIN=$(grep '^PAFCPS_DOMAIN=' .env | cut -d= -f2)
echo
echo "PAF-CPS is live at https://$DOMAIN"
echo "Testers sign in with username: tester  and the testers' password."
echo "You sign in with username: robert  and your own password."
echo "To change that password later, see docs/hosting.md."
