#!/bin/sh
# ShapeIn3D setup (macOS and Linux). Needs no administrator rights.

# 1. Go to this script's folder.
cd "$(dirname "$0")" || { echo "Cannot open the folder of this script."; exit 1; }

# 2. Find Python 3.12 or later.
PYCMD=""
for candidate in python3.13 python3.12 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >/dev/null 2>&1; then
    PYCMD="$candidate"
    break
  fi
done
if [ -z "$PYCMD" ]; then
  echo "Python 3.12 or later is needed: get it from https://www.python.org/downloads/ and run this script again."
  exit 1
fi

# 3. Create .venv when it has no Python, otherwise reuse it.
if [ ! -x ".venv/bin/python" ]; then
  "$PYCMD" -m venv .venv || { echo "Could not create the .venv folder. Check that Python 3.12 or later is installed correctly."; exit 1; }
fi
mkdir -p .venv/_logs

# 4. Install the SDK. pip's output goes to .venv/_logs/setup.log.
if ! .venv/bin/python -m pip install -e "packages/shapein3d-sdk[geometry-mesh]" > .venv/_logs/setup.log 2>&1; then
  echo "The install failed. See .venv/_logs/setup.log for the reason."
  exit 1
fi

# 5. Check that the design engine works.
if ! .venv/bin/python my_apps/MoldAndMagic/main.py --check-engine; then
  echo "The design engine check failed. See .venv/_logs/setup.log and the line above."
  exit 1
fi

# 6. Check for uv (uvx, for the Fetch server) and Node.js (npx, for Context7 and thingfinder).
command -v uvx >/dev/null 2>&1 || echo "uv is missing (needed for the Fetch server): install it from https://docs.astral.sh/uv/getting-started/installation/"
command -v npx >/dev/null 2>&1 || echo "Node.js is missing (needed for Context7 and thingfinder): install it from https://nodejs.org/en/download"

# 7. Say what to do next.
echo "Setup is done. Next: open this folder in Kiro; Mold & Magic starts by itself. To start it by hand: .venv/bin/python my_apps/MoldAndMagic/main.py"
exit 0
