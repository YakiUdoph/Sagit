#!/bin/bash
# Install Sagit on your own Sprite, or update it. Safe to run again: it keeps your settings, approved videos and checks.
set -euo pipefail
cd "$(dirname "$0")"
HERE=$PWD
if ! command -v sprite-env >/dev/null; then echo "Run this on a Fly.io Sprite, not on your own computer. SETUP.md shows how."; exit 1; fi
if [ -e "$HOME/demo.env" ]; then echo "This Sprite runs the public demo, so nothing was changed."; exit 1; fi
sprite-env keep-awake --for 20m >/dev/null 2>&1 || true
trap 'sprite-env keep-awake --release >/dev/null 2>&1 || true' EXIT

echo "1 of 3  Installing Kdenlive and the tools Sagit needs. The first time this takes a few minutes."
bash setup_sprite.sh > "$HOME/install.log" 2>&1 || { tail -5 "$HOME/install.log"; echo "This step failed. Run the same command again."; exit 1; }

echo "2 of 3  Starting your private page"
if sprite-env services get sagit >/dev/null 2>&1; then sprite-env services restart sagit >/dev/null
else sprite-env services create sagit --restart always -- /bin/bash "$HERE/start.sh" web >/dev/null; fi
for i in $(seq 30); do curl -fs -o /dev/null http://127.0.0.1:8080/api/state && break; sleep 1; done
curl -fs -o /dev/null http://127.0.0.1:8080/api/state || { echo "The page did not start. Run the same command again."; exit 1; }

echo "3 of 3  Adding the hourly look. It stays off until you turn on watching on your page."
sprite-env automation get sagit-look >/dev/null 2>&1 ||
  sprite-env automation create sagit-look --cron "17 * * * *" --exec --timeout 1200 --after sleep_if_woken --paused -- /bin/bash "$HERE/start.sh" look >/dev/null

echo
connected() { sprite-env connectors list | python3 -c 'import json, sys; sys.exit(not any(c["provider"] == sys.argv[1] for c in json.load(sys.stdin)["connections"]))' "$1"; }
answers() { for i in 1 2 3 4; do curl -fs --max-time 60 "http://127.0.0.1:8080/api/box?folder=0" >/dev/null && return; sleep 15; done; return 1; }          # Fly.io sometimes needs a moment to renew its hourly Box login
if ! connected box; then echo "Box:     not connected yet. Add the Box connection (SETUP.md, part 3), then run the same command again."
elif answers; then echo "Box:     connected. Sagit can read your folder list."
else echo "Box:     connected, but it did not answer. Wait a minute, then run the same command again."; fi
if connected gemini; then echo "Gemini:  connected"; else echo "Gemini:  not connected. That is fine, Sagit works without it."; fi
echo "Sagit is installed."
