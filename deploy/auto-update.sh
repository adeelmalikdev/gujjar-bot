#!/bin/bash
# Runs every minute from gujjarbot-update.timer. When GitHub's main branch has new
# code, it installs it, and puts the old version back if the bot doesn't stay up.
set -euo pipefail

repo=${REPO:-https://github.com/adeelmalikdev/gujjar-bot.git}
state=${STATE_DIRECTORY:-/var/lib/gujjarbot-updates}
settle=${SETTLE_SECONDS:-30}
code=$state/code

[ -d "$code/.git" ] || git clone --quiet "$repo" "$code"
git -C "$code" fetch --quiet origin main
new=$(git -C "$code" rev-parse origin/main)
old=$(cat "$state/installed" 2>/dev/null || true)

[ "$new" != "$old" ] || exit 0
# This version made the bot crash, so wait for a newer one.
[ "$new" != "$(cat "$state/failed" 2>/dev/null || true)" ] || exit 0
# The last install stopped early, perhaps on a network problem. Try again after an hour.
[ -z "$(find "$state" -maxdepth 1 -name retry-later -mmin -60)" ] ||
    [ "$new" != "$(cat "$state/retry-later")" ] || exit 0

known() { [ -n "$old" ] && git -C "$code" cat-file -e "$old^{commit}" 2>/dev/null; }
bot() { systemctl show gujjarbot --property="$1" --value; }
install_version() {
    git -C "$code" checkout --quiet --force --detach "$1" && bash "$code/deploy/install.sh" </dev/null
}
stays_up() {
    sleep "$settle"
    systemctl is-active --quiet gujjarbot && [ "$(bot NRestarts)" = 0 ]
}

# Don't restart the bot when only documents or tests changed.
if known && git -C "$code" diff --quiet "$old" "$new" -- gujjarbot deploy requirements.txt ':!*.md'; then
    echo "$new" >"$state/installed"
    exit 0
fi

echo "Updating from ${old:-an unknown version} to $new"
pid=$(bot MainPID)
if install_version "$new" && stays_up; then
    rm -f "$state/failed" "$state/retry-later"
    echo "Updated to $new"
    exit 0
fi

if [ "$pid" != 0 ] && [ "$(bot MainPID)" = "$pid" ]; then
    echo "$new" >"$state/retry-later"
    echo "Could not install $new. The old version is still running. Trying again in an hour." >&2
    exit 1
fi

echo "$new" >"$state/failed"
if ! known; then
    echo "$new did not stay up, and there is no earlier version to go back to." >&2
elif install_version "$old" && stays_up; then
    echo "$new did not stay up, so $old is running again." >&2
else
    echo "$new did not stay up, and going back to $old failed too." >&2
fi
exit 1
