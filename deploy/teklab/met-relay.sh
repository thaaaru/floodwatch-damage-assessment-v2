#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Met Dept relay: meteo.gov.lk only answers Sri Lankan IP addresses, so the FloodWatch server
# (outside Sri Lanka) can't fetch it itself. Run this on any always-on machine in Sri Lanka,
# every 15 minutes:
#   */15 * * * * MET_RELAY_TOKEN_FILE=$HOME/.floodwatch-relay-token /path/to/met-relay.sh
# The token file holds the same value as MET_RELAY_TOKEN in the server's .env (mode 600).
# Since the Dec 2026 site redesign it relays the JSON API: the 24 station readings and the
# colour-coded warnings. If only the warnings call fails, the readings still go through.
set -euo pipefail
TOKEN=$(cat "${MET_RELAY_TOKEN_FILE:?set MET_RELAY_TOKEN_FILE}")
MET=https://meteo.gov.lk/api
OBS=$(curl -fsS -m 60 -H "Accept: application/json" "$MET/observations/three-hourly/latest?t=$(date +%s)")
WARN=$(curl -fsS -m 60 -H "Accept: application/json" "$MET/warnings/public?t=$(date +%s)") || WARN=null
printf '{"observations":%s,"warnings":%s}' "$OBS" "$WARN" |
  curl -fsS -m 60 -X POST -H "X-Relay-Token: $TOKEN" -H "Content-Type: application/json" \
    --data-binary @- "${FLOODWATCH_URL:-https://floodwatch.teklab.dev}/api/weather/met-stations/upload"
echo
