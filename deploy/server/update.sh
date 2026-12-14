#!/usr/bin/env bash
# Run as root after the site's files are in /opt/tcgappraiser/app: sudo bash update.sh
# Installs the Python packages and database changes, then installs and restarts the service and the web server.
set -euo pipefail
APP=/opt/tcgappraiser
DOMAIN=${DOMAIN:-tcgappraiser.com}

[ -f "$APP/.env" ] || { echo "Missing $APP/.env. See the README, 'Hosting on AWS'."; exit 1; }
chmod 600 "$APP/.env"
chown tcg:tcg "$APP/.env"

[ -d "$APP/venv" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/app/requirements.txt"

# The agent's version number doesn't change between commits, so pip would keep an old copy.
# Always reinstall it, then check that the installed commit is the pinned one.
AGENT=$(tr -d '\r' < "$APP/app/requirements.txt" | grep '^collection-agent @ ')
"$APP/venv/bin/pip" install -q --no-deps --force-reinstall "$AGENT"
PINNED=${AGENT##*@}
INSTALLED=$("$APP/venv/bin/python" -c 'import json
from importlib.metadata import distribution
print(json.loads(distribution("collection-agent").read_text("direct_url.json"))["vcs_info"]["commit_id"])')
[[ "$INSTALLED" == "$PINNED"* ]] || { echo "Wrong agent installed: have $INSTALLED, want $PINNED. The site was not restarted."; exit 1; }
echo "Agent $PINNED installed"

# Bring the database's tables and rules up to date. Safe to repeat; all or nothing.
sudo -u postgres psql -q -1 -v ON_ERROR_STOP=1 -d tcg_site -f - < "$APP/app/sql/site_writer.sql" 2> >(grep -v NOTICE >&2)
echo "Database rules up to date"

install -m 644 "$APP/app/deploy/server/tcgappraiser.service" /etc/systemd/system/tcgappraiser.service
sed "s/__DOMAIN__/$DOMAIN/g" "$APP/app/deploy/server/Caddyfile" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable tcgappraiser >/dev/null
systemctl restart tcgappraiser
systemctl reload caddy || systemctl restart caddy
sleep 2
systemctl is-active tcgappraiser
curl -fs http://127.0.0.1:8000/health && echo
