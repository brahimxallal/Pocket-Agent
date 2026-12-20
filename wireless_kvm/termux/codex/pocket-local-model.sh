#!/data/data/com.termux/files/usr/bin/sh
set -eu
CDPATH=
if ! cd -- "$HOME/pocket-agent" 2>/dev/null; then
    printf '%s\n' '{"ok":false,"code":"bundle_unavailable"}'
    exit 2
fi
exec python -B -m wireless_kvm.offline_runtime "$@"
