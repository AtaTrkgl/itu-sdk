#!/usr/bin/env sh
# Installs itu-sdk for the current user and puts the `itu` command on PATH.
#
#   ./install.sh                    # from PyPI
#   ./install.sh /path/to/itu-sdk   # from a local clone (editable)
#   ./install.sh "" --skills        # also install the agent skill for Claude, Codex and Gemini
set -e

SOURCE="${1:-itu-sdk}"
PYTHON="$(command -v python3 || command -v python || true)"
[ -n "$PYTHON" ] || { echo "Python 3.10+ not found." >&2; exit 1; }

if [ -d "$SOURCE" ]; then TARGET="-e $SOURCE"; else TARGET="$SOURCE"; fi
echo "Installing itu-sdk with $PYTHON ..."
# --break-system-packages: Debian/Ubuntu/Homebrew Pythons refuse --user installs without it (PEP 668).
"$PYTHON" -m pip install --user --upgrade $TARGET 2>/dev/null \
  || "$PYTHON" -m pip install --user --upgrade --break-system-packages $TARGET

"$PYTHON" -m itu_sdk setup

if [ "$2" = "--skills" ]; then "$PYTHON" -m itu_sdk skills install; fi

echo
echo "Done. Open a new terminal, then run 'itu login'. Restart AI agent apps so they find 'itu'."
