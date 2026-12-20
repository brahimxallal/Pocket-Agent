#!/bin/sh
# Pocket Agent one-command setup for Linux and macOS: ./setup.sh [--dry-run] [--yes]
# The work is done by pocket_setup.py; this only finds a Python to start it.
set -u
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1

case "${PREFIX:-}" in
    */com.termux/*)
        echo "On Android, use the Termux installer instead: sh wireless_kvm/termux/install.sh (see docs/phone-controller.md)."
        exit 1 ;;
esac

for candidate in python3.14 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
        "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
        exec "$candidate" -B "$ROOT/pocket_setup.py" "$@"
    fi
done

echo "Setup stopped: no Python was found to start it. Install Python 3.14 (for example 'uv python install 3.14', or 'brew install python@3.14' on macOS) and run ./setup.sh again."
exit 1
