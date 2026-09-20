#!/bin/zsh
# Double-click to open the Texas raw-land screener dashboard (macOS).
#
# This runs `parcels ui`, which starts a local Streamlit server and opens the
# dashboard in your browser. KEEP THIS TERMINAL WINDOW OPEN while you use the
# app -- it IS the server. Close the window (or press Ctrl-C) to quit.
#
# Finder launches this with a minimal PATH, so add the usual install locations.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

if command -v uv >/dev/null 2>&1; then
  uv run parcels ui          # `uv run` also syncs the venv from uv.lock on first launch
elif [ -x .venv/bin/parcels ]; then
  .venv/bin/parcels ui
else
  echo "uv is not installed (https://docs.astral.sh/uv/). Install it, then run: uv sync"
fi

echo
read -k 1 -s "?Press any key to close this window."
