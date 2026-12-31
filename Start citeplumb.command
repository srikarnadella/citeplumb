#!/bin/bash
# Double-click me (macOS). Opens citeplumb in your browser. Close this window to quit.
cd "$(dirname "$0")" || exit 1

# Finder starts scripts with a very short PATH, so add the usual install places.
export PATH="$PATH:$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.claude/local:$HOME/.npm-global/bin:/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin"
for dir in "$HOME"/.nvm/versions/node/*/bin; do [ -d "$dir" ] && PATH="$PATH:$dir"; done

stop() {
  echo
  echo "$1"
  echo
  read -r -p "Press Return to close this window. "
  exit 1
}

if command -v uv >/dev/null 2>&1; then
  uv run --no-dev citeplumb || stop "citeplumb stopped with an error (see above). The first start needs an internet connection."
  exit 0
fi

for py in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  command -v "$py" >/dev/null 2>&1 || continue
  "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null || continue
  if ! .venv/bin/python -c 'import pypdf' >/dev/null 2>&1; then
    echo "First start: setting up (about a minute, needs internet)..."
    "$py" -m venv --clear .venv && .venv/bin/python -m pip install --quiet "pypdf>=4" ||
      stop "Setup failed (see above). Check your internet connection and try again."
  fi
  .venv/bin/python -m citeplumb || stop "citeplumb stopped with an error (see above)."
  exit 0
done

stop "citeplumb needs uv or Python 3.10 or newer, and neither was found.
Easiest fix: open Terminal, paste this line, press Return, then double-click this file again:

  curl -LsSf https://astral.sh/uv/install.sh | sh

Or install Python from https://www.python.org/downloads/"
