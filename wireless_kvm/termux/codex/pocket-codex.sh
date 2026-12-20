#!/data/data/com.termux/files/usr/bin/sh
set -eu
exec codex --profile pocket --no-alt-screen --cd "$HOME/pocket-codex" "$@"
