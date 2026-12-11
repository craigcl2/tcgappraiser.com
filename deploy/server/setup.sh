#!/usr/bin/env bash
# Run once, as root, on a fresh Ubuntu 24.04 server: sudo bash setup.sh
# Installs PostgreSQL 18 (reachable from this machine only), the web server Caddy, a firewall and a
# swap file, and creates the account the site runs as. Safe to run again.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get -y upgrade
apt-get install -y ufw unattended-upgrades curl ca-certificates openssl python3-venv python3-pip git caddy postgresql-common
dpkg-reconfigure -f noninteractive unattended-upgrades

# PostgreSQL 18 from the PostgreSQL project's own repository
/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
apt-get install -y postgresql-18

# The admin password is for you, through an SSH tunnel, when setting up and copying prices.
if [ ! -f /root/pg-admin-password ]; then
    # In a subshell, so the strict umask doesn't leak into folders created later.
    (umask 077; openssl rand -base64 24 | tr -d '=+/' > /root/pg-admin-password)
    sudo -u postgres psql -qc "alter user postgres password '$(cat /root/pg-admin-password)'"
fi

# Keep the system log, which holds request lines with visitors' IP addresses, for 30 days.
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nMaxRetentionSec=30day\n' > /etc/systemd/journald.conf.d/retention.conf
systemctl restart systemd-journald

# Only SSH, HTTP and HTTPS are reachable. PostgreSQL listens on 127.0.0.1 only.
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# A little swap, in case a large upload needs more memory than the server has.
if ! swapon --show | grep -q /swapfile; then
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id tcg >/dev/null 2>&1 || useradd --system --home /opt/tcgappraiser --shell /usr/sbin/nologin tcg
mkdir -p /opt/tcgappraiser/app /opt/tcgappraiser/logs /var/backups/tcgappraiser
chown tcg:tcg /opt/tcgappraiser/logs
chmod 700 /var/backups/tcgappraiser

# A daily copy of the visitors' saved cards, one file per weekday.
cat > /etc/cron.daily/tcgappraiser-backup <<'CRON'
#!/bin/sh
sudo -u postgres pg_dump -Fc -n app tcg_site > /var/backups/tcgappraiser/app-$(date +%a).dump 2>/dev/null || true
CRON
chmod 755 /etc/cron.daily/tcgappraiser-backup

echo
echo "Server is ready. The database admin password is in /root/pg-admin-password."
