#!/bin/bash
# Run Sagit's private page or one scheduled look.   Usage: start.sh web | look
set -eu
cd "$(dirname "$0")"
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
  web) exec "$SAGIT_PYTHON" web.py "$WORKSPACE" 8080 ;;
  look) exec "$SAGIT_PYTHON" worker.py "$WORKSPACE" look ;;
esac
