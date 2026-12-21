#!/bin/bash
# Entrypoint of the mullvad container: runs the official daemon, applies the
# settings (lockdown first), logs in once and connects.
# Environment:
#   MULLVAD_ACCOUNT_FILE  file holding the account number, only read for the
#                         first login (default: /run/secrets/mullvad_account)
#   MULLVAD_LOCATION      relay location, e.g. "jp" or "jp tyo" (default: jp)
#   MULLVAD_LAN_ROUTES    subnets reached through the Docker gateway, e.g. the
#                         hotspot "192.168.50.0/24" (space-separated, optional)
set -euo pipefail

MULLVAD_LOCATION=${MULLVAD_LOCATION:-jp}
MULLVAD_LAN_ROUTES=${MULLVAD_LAN_ROUTES:-}

log() { echo "entrypoint: $*"; }

# Hotspot clients reach the web UI through Docker's DNAT, so the replies must go
# back through the Docker gateway. Once connected, Mullvad sends into
# wg0-mullvad everything that has no specific route in the main table.
gateway=$(ip -4 route show default | awk '{print $3; exit}')
for net in $MULLVAD_LAN_ROUTES; do
    ip route replace "$net" via "$gateway"
    log "route $net via $gateway"
done

mullvad-daemon -v --disable-stdout-timestamps --disable-log-to-file &
daemon=$!
trap 'kill -TERM "$daemon" 2>/dev/null || true' TERM INT

for _ in $(seq 60); do
    mullvad status >/dev/null 2>&1 && break
    kill -0 "$daemon" 2>/dev/null || { log "the daemon exited"; exit 1; }
    sleep 1
done

# Kill switch before anything else (it persists in the settings afterwards).
mullvad lockdown-mode set on
mullvad lan set allow

# No "| grep -q" here: with pipefail, grep closing the pipe early fails the test.
account=$(mullvad account get 2>&1 || true)
if [[ $account == *"Mullvad account:"* ]]; then
    log "already logged in: $(sed -n 's/^Device name: *//p' <<<"$account")"
else
    file=${MULLVAD_ACCOUNT_FILE:-/run/secrets/mullvad_account}
    number=$(tr -d '[:space:]' <"$file" 2>/dev/null || true)
    [[ -n $number ]] || { log "not logged in and no account number in $file"; exit 1; }
    # Through stdin (builtin printf): never in the process list.
    if ! printf '%s\n' "$number" | mullvad account login >/dev/null; then
        # E.g. too many devices on the account. Do not hammer the API through
        # the restart policy: wait (still in lockdown), then let Docker retry.
        log "login failed (reason in the daemon log above): retrying in 10 minutes"
        sleep 600 &
        wait $! || true
        exit 1
    fi
    unset number
    log "logged in: $(mullvad account get | sed -n 's/^Device name: *//p')"
fi

mullvad anti-censorship set mode shadowsocks
read -ra location <<<"$MULLVAD_LOCATION"
mullvad relay set location "${location[@]}"
mullvad tunnel set ipv6 off
mullvad auto-connect set on
mullvad connect

# The first wait returns early when the trap fires; the second one waits for
# the daemon to exit and returns its status.
wait "$daemon" || true
wait "$daemon"
