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
    APPIMG="$(ls -t dist/Laundromat-*-x86_64.AppImage | head -1)"
    QT_QPA_PLATFORM=offscreen LAUNDROMAT_ENGINE_DIR=/engine \
      "$APPIMG" --appimage-extract-and-run --selftest --shot /src/dist/selftest.png \
      --image /src/tests/fixtures/demo_screenshot.png --editor-image /src/tests/fixtures/demo_screenshot.png \
      --editor-shot /src/dist/editor.png \
      --strip-image /src/tests/fixtures/fake_photo_metadata.jpg --strip-shot /src/dist/strip.png \
      --batch-dir /src/tests/fixtures/batch --batch-shot /src/dist/batch.png \
      --archive-zip /src/tests/fixtures/archive.zip --archive-shot /src/dist/archive.png ${LAUNDROMAT_FACE_IMAGE:+--expect-faces 1} ;;
  *) echo "unknown mode" >&2; exit 2 ;;
esac
