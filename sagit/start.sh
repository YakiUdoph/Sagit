#!/bin/bash
# Run Sagit's private page, one scheduled look, or the public demo.   Usage: start.sh web | look | demo | keep web | keep demo
set -eu
cd "$(dirname "$0")"
# Once in 28 cold starts in our tests, the Sprite came back without its page service. The schedule was still there, so it puts the page back.
keep() { sprite-env services get sagit >/dev/null 2>&1 || { echo "$(date -u +%FT%TZ) the page service was missing and is added again"; sprite-env services create sagit --restart always -- /bin/bash "$PWD/start.sh" "$1" >/dev/null; }; }
if [ "$1" = keep ]; then keep "$2"; exit; fi
. /opt/sagit/env.sh
# The connectors hold the Box login and the Gemini key. Sagit only learns their local addresses.
eval "$(sprite-env connectors list | python3 -c '
import json, re, sys
for c in json.load(sys.stdin)["connections"]:
    name, url = c["provider"].upper(), c["gateway_base_url"]
    if re.fullmatch(r"[A-Z_]+", name) and re.fullmatch(r"http://sprite\.internal/[A-Za-z0-9/_-]+", url):
        print(f"export SAGIT_{name}_URL={url}")')"
WORKSPACE="${SAGIT_WORKSPACE:-$HOME/workspace}"
case "$1" in
  web) exec "$SAGIT_PYTHON" web.py "$WORKSPACE" "${SAGIT_PORT:-8080}" ;;
  look) keep web || true; exec "$SAGIT_PYTHON" worker.py "$WORKSPACE" look ;;
  demo)
    . "$HOME/demo.env"      # SAGIT_BOX_FOLDER: the folder with the sample, in the Box account that holds nothing else
    export SAGIT_BOX_FOLDER SAGIT_SAMPLE="$PWD/../demo/files.json" SAGIT_MODEL_PER_DAY=150 SAGIT_MODEL_PER_MINUTE=6
    exec "$SAGIT_PYTHON" demo.py "${DEMO_FOLDER:-$HOME/demo}" 8080 ;;
esac
