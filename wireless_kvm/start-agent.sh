#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
device_url=${1:?HTTPS device origin required}
layout=${2:?Target keyboard layout required: us or fr}
shift 2
exec "${WK_PYTHON:-python3}" "$root/agent_kit/mcp_server.py" \
  --backend wireless --url "$device_url" \
  --token-file "$root/wireless.private/device-token" \
  --ca-file "$root/wireless.private/device-cert.pem" \
  --keyboard-layout "$layout" "$@"
