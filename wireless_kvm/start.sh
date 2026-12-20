#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec "${WK_PYTHON:-python3}" "$root/wireless_kvm/mcp.py" --url "${1:?HTTPS device origin required}" --token-file "$root/wireless.private/device-token" --ca-file "$root/wireless.private/device-cert.pem"
