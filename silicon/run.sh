#!/bin/sh
# Run the board replay on Linux or macOS: installs pyserial for this user if
# it is missing, runs replay.py (arguments are passed on), prints the results.
cd "$(dirname "$0")" || exit 2
PY=$(command -v python3 || command -v python) || {
  echo "Python 3.9 or later is needed: install it from your package manager or https://www.python.org/downloads/"
  exit 2
}
"$PY" -c "import serial" 2>/dev/null || "$PY" -m pip install --user pyserial || exit 2
"$PY" replay.py "$@"
rc=$?
latest=$(ls -t results/*.txt 2>/dev/null | head -n 1)
[ -n "$latest" ] && echo "Open $latest to read the results."
exit $rc
