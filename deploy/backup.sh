#!/bin/bash
# Runs daily from /etc/cron.daily. Keeps the newest 7 copies of the database.
set -euo pipefail

data=/var/lib/gujjarbot
[ -f "$data/credibility.db" ] || exit 0

runuser -u gujjarbot -- bash -euo pipefail -s "$data" <<'EOF'
cd "$1"
umask 077
mkdir -p backups
copy="backups/credibility-$(date +%F).db"
sqlite3 -cmd '.timeout 10000' credibility.db ".backup '$copy.part'"
mv "$copy.part" "$copy"
ls -1 backups/credibility-*.db | sort | head -n -7 | xargs -r rm --
EOF
