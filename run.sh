#!/usr/bin/env bash
# Laundromat: (re)start the local web UI. Safe to run again: it stops the previous instance on that port first.
#   ./run.sh                  -> http://127.0.0.1:8765/
#   ./run.sh --port 9000
# Edits to laundromat.html apply on browser reload. Python changes need ./run.sh again.
D="$(dirname "$(readlink -f "$0")")"
PORT="${LAUNDROMAT_PORT:-8765}"; prev=""
for a in "$@"; do [ "$prev" = "--port" ] && PORT="$a"; prev="$a"; done
PF="$D/.laundromat-$PORT.pid"
if [ -f "$PF" ]; then
  old="$(cat "$PF" 2>/dev/null)"
  if [ -n "$old" ] && grep -q laundromat.py "/proc/$old/cmdline" 2>/dev/null; then
    kill "$old" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$old" 2>/dev/null || break; sleep 0.3; done
  fi
fi
exec python3 -I "$D/laundromat.py" serve "$@"
