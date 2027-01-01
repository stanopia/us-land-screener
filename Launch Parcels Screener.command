#!/bin/zsh
# Double-click to open the raw-land screener dashboard (macOS).
#
# The first time, it offers to install uv, the free tool that sets up Python and
# everything else. After that it runs `parcels ui`, which starts a local Streamlit
# server and opens the dashboard in your browser. KEEP THIS WINDOW OPEN while you
# use the app -- it IS the server. Close the window (or press Ctrl-C) to quit.
#
# Finder launches this with a minimal PATH, so add the usual install locations.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

done_with() {
  echo
  read -k 1 -s "?Press any key to close this window."
  exit "$1"
}

if ! command -v uv >/dev/null 2>&1; then
  echo "First-time setup"
  echo
  echo "This app needs uv, a free tool from astral.sh that sets up Python for it."
  echo "Setup downloads about 600 MB in total and takes a few minutes."
  echo
  if ! read -q "?Install uv now? Press y for yes, or any other key to stop. "; then
    echo
    echo "Nothing was installed."
    done_with 0
  fi
  echo
  installer="$(mktemp)"
  if ! curl -LsSf https://astral.sh/uv/install.sh -o "$installer" || ! sh "$installer"; then
    rm -f "$installer"
    echo "uv could not be installed. Check your internet connection and try again,"
    echo "or follow docs/setup.md."
    done_with 1
  fi
  rm -f "$installer"
  if ! command -v uv >/dev/null 2>&1; then
    echo "uv is installed. Close this window and double-click the file again."
    done_with 0
  fi
fi

echo "Starting. The first start takes a few minutes. Keep this window open."
uv run parcels ui          # `uv run` also syncs the venv from uv.lock on first launch
done_with $?
