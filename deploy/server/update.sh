#!/usr/bin/env bash
# Run as root after the site's files are in /opt/tcgappraiser/app: sudo bash update.sh
# Installs the Python packages, then installs and restarts the service and the web server.
set -euo pipefail
APP=/opt/tcgappraiser
DOMAIN=${DOMAIN:-tcgappraiser.com}

[ -f "$APP/.env" ] || { echo "Missing $APP/.env. See the README, 'Hosting on AWS'."; exit 1; }
chmod 600 "$APP/.env"
chown tcg:tcg "$APP/.env"

[ -d "$APP/venv" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/app/requirements.txt"

install -m 644 "$APP/app/deploy/server/tcgappraiser.service" /etc/systemd/system/tcgappraiser.service
sed "s/__DOMAIN__/$DOMAIN/g" "$APP/app/deploy/server/Caddyfile" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable tcgappraiser >/dev/null
systemctl restart tcgappraiser
systemctl reload caddy || systemctl restart caddy
sleep 2
systemctl is-active tcgappraiser
curl -fs http://127.0.0.1:8000/health && echo
