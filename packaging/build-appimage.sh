#!/usr/bin/env bash
# Build Laundromat-x86_64.AppImage (native window, no server).
# Normally run INSIDE the Docker builder via docker/build.sh (needs tesseract + tessdata-eng + network at build time only).
# Output: ../dist/Laundromat-<version>-x86_64.AppImage (+ .sha256); version comes from api.py        Re-run any time; ./cache is reused.
#
# What it downloads (nothing is downloaded when you RUN the app):
#   - CPython 3.13 standalone build from github.com/astral-sh/python-build-standalone (sha256 verified against the release's SHA256SUMS)
#   - PyQt6, PyQt6-WebEngine, Pillow, opencv-python-headless, numpy from PyPI (pip, installed into the AppDir only, never your system)
#   - appimagetool from github.com/AppImage/appimagetool (no upstream checksum; fetch.py prints its sha256)
set -euo pipefail
P="$(dirname "$(readlink -f "$0")")"; R="$(dirname "$P")"; B="$P/build"; A="$B/AppDir"
VER="$(python3 -I -c "import re;print(re.search(r'VERSION = \"([^\"]+)\"', open('$R/api.py').read()).group(1))")"
OUT="$R/dist/Laundromat-$VER-x86_64.AppImage"
rm -rf "$A"; mkdir -p "$A/usr/bin" "$A/usr/lib" "$A/usr/share/laundromat" "$A/usr/share/tessdata" "$R/dist"

echo "== python (checksum-verified standalone build)"
PYTGZ="$(python3 -I "$P/fetch.py" python | tail -1)"
tar -xzf "$PYTGZ" -C "$A/usr"                                   # -> usr/python
PY="$A/usr/python/bin/python3"

echo "== python packages (into the AppDir only)"
"$PY" -m pip install --no-cache-dir --disable-pip-version-check PyQt6 PyQt6-WebEngine Pillow opencv-python-headless numpy
"$PY" -m pip list --disable-pip-version-check 2>/dev/null | grep -iE "pyqt6|pillow|opencv|numpy" | sed 's/^/   /'

echo "== app files"
for f in core.py api.py strip.py outdir.py qt_theme.py qt_widgets.py extra_rules.py app.py laundromat.py laundromat.html; do cp "$R/$f" "$A/usr/share/laundromat/"; done
mkdir -p "$A/usr/share/laundromat/models" && cp "$R"/models/* "$A/usr/share/laundromat/models/"   # YuNet face model + pinned SHA256SUMS

echo "== tesseract + english data (copied from this machine)"
TESS="$(command -v tesseract)"; cp "$TESS" "$A/usr/bin/tesseract"
ldd "$TESS" | awk '/=>/ {print $3}' | grep -vE '/(libc|libm|libpthread|libdl|librt|libresolv|libutil|libgcc_s|libstdc\+\+)\.so|ld-linux' | while read -r lib; do
  [ -f "$lib" ] && cp -L "$lib" "$A/usr/lib/"
done
TD="$(tesseract --list-langs 2>&1 | sed -n 's/.*in "\(.*\)\/".*/\1/p' | head -1)"   # distro-specific tessdata dir
cp "$TD/eng.traineddata" "$A/usr/share/tessdata/"
cp -r "$TD/configs" "$TD/tessconfigs" "$A/usr/share/tessdata/" 2>/dev/null || true   # output-format configs (tsv etc.)

echo "== launcher, desktop entry, icon"
cp "$P/AppRun" "$A/AppRun"; chmod +x "$A/AppRun"
cp "$P/laundromat.desktop" "$A/laundromat.desktop"
cp "$P/laundromat.svg" "$A/laundromat.svg"; ln -sf laundromat.svg "$A/.DirIcon"

echo "== prune"
find "$A/usr/python" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$A/usr/python/lib" -type d \( -name test -o -name tests -o -name idlelib -o -name turtledemo \) -prune -exec rm -rf {} + 2>/dev/null || true
TR="$A/usr/python/lib/python3.13/site-packages/PyQt6/Qt6/translations"
if [ -d "$TR" ]; then   # drop Qt's UI translations but KEEP QtWebEngine's locale data (Chromium needs en-US.pak)
  find "$TR" -mindepth 1 -maxdepth 1 ! -name qtwebengine_locales -exec rm -rf {} +
  find "$TR/qtwebengine_locales" -type f ! -name 'en-US.pak' -delete 2>/dev/null || true
fi
[ -f "$TR/qtwebengine_locales/en-US.pak" ] || { echo "FATAL: QtWebEngine locale en-US.pak missing from the AppDir" >&2; exit 1; }

echo "== appimagetool"
TOOL="$(python3 -I "$P/fetch.py" appimagetool | tail -1)"
rm -f "$R"/dist/Laundromat-*-x86_64.AppImage "$R"/dist/*.sha256
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$A" "$OUT"
(cd "$R/dist" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
ls -lh "$OUT"
echo "BUILD OK"
