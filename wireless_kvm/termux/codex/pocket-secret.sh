#!/data/data/com.termux/files/usr/bin/sh
set -eu
CDPATH=
cd -- "$HOME/pocket-agent"
exec python -B -m wireless_kvm.phone_secrets "$@"
