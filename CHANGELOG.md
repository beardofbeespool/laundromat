# Changelog

Versioning: semver. Every release = a commit, an annotated `vX.Y.Z` tag, and an AppImage (+ sha256) attached to the Gitea release.

## 0.1.1
- Fix: image washing returned "No text detected" in the AppImage. The bundled tesseract lacked its `configs/` files, so it exited
  successfully with no output. Now: configs are bundled, TSV output is requested explicitly, and any "can't open"/empty-output
  failure raises instead of looking clean.
- New: OCR canary (render known text, read it back). The OCR indicator and image washing depend on it; fails closed.
- New: versioned AppImage names with a `.sha256`; container self-test also washes a real screenshot with the bundled OCR.
- New: `tools/inventory.py` (masked structural inventory used to plan retiring pii-sanitizer).

## 0.1.0
- First build: web UI, native AppImage window (no server/port), CLI, shared pii-guard engine, btop-style themes.
