#!/bin/bash
# Installs or updates Gujjar Bot on Ubuntu 24.04. Run it from the code folder:
#   sudo bash deploy/install.sh
# Running it again updates the code and keeps the token and all points.
# It also turns on automatic updates, which run this script for every new version on main.
set -euo pipefail

app=/opt/gujjarbot
data=/var/lib/gujjarbot
updates=/var/lib/gujjarbot-updates
source_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this with sudo: sudo bash deploy/install.sh" >&2
    exit 1
fi
if [ "$source_dir" = "$app" ]; then
    echo "Keep the downloaded code somewhere other than $app, then run this again." >&2
    exit 1
fi

# Wait if an automatic update is installing right now.
exec 9>/run/gujjarbot-install.lock
flock 9

echo "Installing system packages..."
# Pillow uses libfribidi0 to join Urdu letters. A new server may still be running its own updates, so wait for those.
apt-get -o DPkg::Lock::Timeout=300 update -qq
apt-get -o DPkg::Lock::Timeout=300 install -y -qq python3-venv sqlite3 cron libfribidi0 >/dev/null

id gujjarbot >/dev/null 2>&1 || useradd --system --home-dir "$data" --shell /usr/sbin/nologin gujjarbot
install -d "$app"
install -d -o gujjarbot -g gujjarbot -m 750 "$data"

if [ ! -f "$app/.env" ]; then
    token=
    while [ -z "$token" ]; do
        read -rsp "Paste the bot token (it stays hidden), then press Enter: " token
        echo
    done
    (umask 077 && printf 'DISCORD_TOKEN=%s\nDB_PATH=%s/credibility.db\n' "$token" "$data" >"$app/.env.new")
    unset token
    chown gujjarbot:gujjarbot "$app/.env.new"
    mv "$app/.env.new" "$app/.env"
fi

if [ -f "$data/credibility.db" ]; then
    echo "Backing up the points..."
    bash "$source_dir/deploy/backup.sh"
fi

echo "Installing the bot..."
[ -x "$app/.venv/bin/python" ] || python3 -m venv "$app/.venv"
"$app/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$source_dir/requirements.txt"
rm -rf "$app/gujjarbot"
cp -r "$source_dir/gujjarbot" "$app/gujjarbot"
chmod -R u=rwX,go=rX "$app/gujjarbot"

install -m 755 "$source_dir/deploy/backup.sh" /etc/cron.daily/gujjarbot-backup
install -m 644 "$source_dir/deploy/gujjarbot.service" /etc/systemd/system/gujjarbot.service
install -m 755 "$source_dir/deploy/auto-update.sh" /usr/local/sbin/gujjarbot-update
install -m 644 "$source_dir"/deploy/gujjarbot-update.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet gujjarbot
systemctl restart gujjarbot

sleep 5
if systemctl is-active --quiet gujjarbot; then
    install -d "$updates"
    git -C "$source_dir" rev-parse HEAD >"$updates/installed" || rm -f "$updates/installed"
    systemctl enable --quiet --now gujjarbot-update.timer
    echo "Gujjar Bot is running. See its log with: sudo journalctl -u gujjarbot -f"
else
    echo "Gujjar Bot did not start. See why with: sudo journalctl -u gujjarbot -n 50" >&2
    exit 1
fi
