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
      --archive-zip /src/tests/fixtures/archive.zip --archive-shot /src/dist/archive.png ${LAUNDROMAT_FACE_IMAGE:+--expect-faces 1}
    echo "== the AppImage runs CLI commands (wash/check) instead of opening the window"
    LAUNDROMAT_ENGINE_DIR=/engine "$APPIMG" --appimage-extract-and-run check
    printf 'mail jane.doe@example.com from 203.0.113.9\n' > "$HOME/cli.txt"
    LAUNDROMAT_ENGINE_DIR=/engine "$APPIMG" --appimage-extract-and-run wash "$HOME/cli.txt"
    if grep -q "example.com\|203.0.113" "$HOME/cli.clean.txt"; then echo "CLI wash: LEAK"; exit 1; fi
    echo "AppImage CLI wash: ok ($(cat "$HOME/cli.clean.txt"))" ;;
  *) echo "unknown mode" >&2; exit 2 ;;
esac
