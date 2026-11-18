#!/usr/bin/env bash
# Build the Laundromat AppImage inside Docker (nothing is downloaded or executed on the host).
#   docker/build.sh [--rebuild-image] [--no-test] [--test-only]
# Output: dist/Laundromat-x86_64.AppImage (+ dist/selftest.png).
# Two containers: BUILD (network, mounts only the project) then TEST (--network none; the pii-guard engine folder, which now
# includes the former standalone sanitizer as base_sanitize.py, mounted read-only). Your hashed blacklist
# (~/.config/pii-guard) is never mounted.
# --shm-size: Chromium (Qt WebEngine) keeps its frame buffers in /dev/shm; Docker's default 64 MB hangs the renderer at 1920x1080+.
set -euo pipefail
D="$(dirname "$(readlink -f "$0")")"; R="$(dirname "$D")"; IMG=laundromat-builder
REBUILD=0; SKIP=0; TESTONLY=0
for a in "$@"; do case "$a" in --rebuild-image) REBUILD=1;; --no-test) SKIP=1;; --test-only) TESTONLY=1;; *) echo "unknown option: $a" >&2; exit 2;; esac; done
if [ "$REBUILD" = 1 ] || ! docker image inspect "$IMG" >/dev/null 2>&1; then
  docker build -t "$IMG" -f "$D/Dockerfile" "$D"
fi
mkdir -p "$R/dist"
RUN=(docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp/home)
if [ "$TESTONLY" = 0 ]; then
  "${RUN[@]}" -v "$R":/src "$IMG" build
fi
if [ "$SKIP" = 0 ] && [ -d "$R/packaging/build/AppDir" ]; then
  echo "== Qt window tests (the AppDir's Python, offscreen, no network)"
  "${RUN[@]}" --network none --shm-size=512m --tmpfs "/tmp/home:rw,mode=0755,uid=$(id -u),gid=$(id -g)" -e QT_QPA_PLATFORM=offscreen --entrypoint bash -v "$R":/src:ro "$IMG" -c '
    A=/src/packaging/build/AppDir; export LD_LIBRARY_PATH=$A/usr/lib QTWEBENGINE_DISABLE_SANDBOX=1
    cd /src && $A/usr/python/bin/python3 -I tests/test_qt_widgets.py 2>&1 | grep -v "WARN\|propagateSizeHints\|ontconfig\|does not support raise"; exit ${PIPESTATUS[0]}'
fi
if [ "$SKIP" = 0 ]; then
  ENGINE="$HOME/.claude/pii-guard"
  [ -d "$ENGINE" ] || { echo "pii-guard not found under ~/.claude (needed for the self-test; --no-test skips it)" >&2; exit 1; }
  # user-owned tmpfs home (Docker would otherwise create the mount points as root)
  "${RUN[@]}" --network none --shm-size=512m --tmpfs "/tmp/home:rw,mode=0755,uid=$(id -u),gid=$(id -g)" -v "$R":/src -v "$ENGINE":/engine:ro "$IMG" test
fi
