#!/usr/bin/env bash
# Runs INSIDE a container. Two modes (see docker/build.sh):
#   build : download + assemble + pack the AppImage (network on, no PII tooling mounted)
#   test  : headless self-test of the built artifact (network OFF, engine + sanitizer code mounted read-only)
set -euo pipefail
mkdir -p "$HOME"
cd /src
case "${1:-build}" in
  build) packaging/build-appimage.sh ;;
  test)
    echo "== self-test of the built AppImage (headless offscreen, native bridge, no network)"
    QT_QPA_PLATFORM=offscreen LAUNDROMAT_ENGINE_DIR=/engine \
      dist/Laundromat-x86_64.AppImage --appimage-extract-and-run --selftest --shot /src/dist/selftest.png ;;
  *) echo "unknown mode" >&2; exit 2 ;;
esac
