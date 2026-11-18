#!/usr/bin/env bash
# The earlier chat prototype (kept, unused by Laundromat). Port 8765 too, so stop Laundromat first.
exec python3 -I "$(dirname "$(readlink -f "$0")")/server.py"
