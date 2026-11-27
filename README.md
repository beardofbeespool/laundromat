# Laundromat

Wash PII out of text, files and images. Dirty in, clean out. **Fully local**: no API, no keys, no network calls, no telemetry.

Uses the shared **pii-guard engine** (`~/.claude/pii-guard`), the same knowledge base as the `pii-cleanse` GUI and the Claude Code hooks: its salted-hash blacklist and allow-list are shared, so terms added here show up there and vice versa. `extra_rules.py` is a thin supplement for gaps the engine misses (SSN, phone, cards, `pw=` secrets, "Name: X", host names); upstream those into the engine when ready.

## Run
Open the AppImage (`dist/` after a build, or the latest Gitea release). Themes: kvm, navy, phosphor, amber (the `h` action).

## The window
Side-by-side DIRTY and CLEAN (live), synced scrolling (tick box), word wrap (tick box or alt+w; lines stay aligned), draggable divider, tmux-style windows, drag-and-drop files, console log, stats meters.
Actions (Alt+letter): blacklist selection (hashed, persistent) · add terms · allow (session) · redact selection as `<NAME>`/`<DOMAIN>`/your own label (session, memory only) · redact nothing (alt+t: this window is not washed, only your selections are) · copy / download clean · open files · wash an image · demo (fake data) · theme.
Images: metadata stripped, OCR redaction (normal/inverted/sparse), draw extra black boxes, per-image approval before download, full resolution kept. Faces, handwriting and logos are NOT detected.
If the engine suspects a leftover, the output is still shown (redacted) with a FLAGGED warning and red outlines on likely culprits; only a real engine error blocks. `wash --strict` withholds everything instead.

## CLI
The AppImage is also the CLI: `./Laundromat-X.Y.Z-x86_64.AppImage wash FILE` (or `strip`, `blacklist`, `check`) runs the command instead of opening the window.
Big files: texts over 1 MB are cut at safe record boundaries and washed in parallel (up to 16 cores; a 9 MB log takes ~2.5 s instead of ~15 s), with output
identical to a single pass. The window takes up to 64 MB; the CLI has no practical limit and prints progress for files over 1 MB.
From the repo, the same commands are `python3 -I laundromat.py ...`:
    some-command | python3 -I laundromat.py wash          # stdin -> stdout filter (exit 3 if withheld)
    python3 -I laundromat.py wash FILE... [-r] [-o DIR]   # writes NAME.clean.EXT, never in place, never overwrites without --force
    python3 -I laundromat.py check                        # engine / canary / OCR self-test
Image output from the CLI is auto-redaction only: review it.

## Image editor and faces
Images open in a shape editor: text found by OCR and faces found by an offline model (OpenCV YuNet, `models/`, pinned by SHA-256) become
editable shapes. Tools: select/move/pull corners (double-click an edge to add a corner, a corner to remove it), rectangle, ellipse,
polygon, pipette. Each shape is solid (color picker), blur or pixelate; blur/pixelate have enforced minimum strengths. The server renders
the final image and "check final output" is an optional preview of exactly what will be saved (download needs no approval step). Faces only: bodies, tattoos and backgrounds are not
detected. Browser mode needs `python-opencv` on the host for faces (the AppImage bundles its own); the `faces` indicator shows the state.

## Strip metadata only
For photos you just want clean (no redaction): drop photos or a whole FOLDER onto the window and choose "strip metadata only" (or Alt+S for files, Alt+P for a folder). A batch shows progress and a summary. In the app the results go into a new `<name>-cleaned` folder next to your originals (change it with a folder picker; no save windows); or choose one ZIP. A dropped `.zip` (e.g. a photo-library export) is opened, its photos are stripped and written to `<name>.clean.zip`; non-photo files are left out and listed (tick a box to copy them in unchanged). CLI:
`laundromat strip photo.jpg` or `laundromat strip folder/ -r -o clean/`, `laundromat strip export.zip` (default: everything), `--level privacy|location|custom --remove gps,date,...`, `--inspect` to list what a file contains.
JPEG/PNG pixels are copied untouched; orientation and color profile are kept unless you say otherwise; the output is re-inspected and reported.

## AppImage (native window, no server)
The app's own save/folder/pick dialogs are built from the page's design pieces (titled colored panels, red hotkeys, Alt+letter actions, drawn icons) and follow the theme you pick. `LAUNDROMAT_SYSTEM_PICKER=1` switches the pickers back to your system dialogs.
`app.py` is the same UI in a native PyQt6 WebEngine window: no HTTP server, no open port, all network requests blocked, work done in-process over a QWebChannel bridge . The engine is loaded from `~/.claude/pii-guard` (not bundled), so it stays in sync with the hooks.
Build (inside Docker; nothing is downloaded or executed on the host): `docker/build.sh [--rebuild-image] [--no-test]` -> `dist/Laundromat-x86_64.AppImage` (+ `dist/selftest.png`). Debian bookworm builder image `laundromat-builder`; the engine CODE is mounted read-only for the headless self-test, your hashed blacklist is not mounted. Bundles CPython 3.13, PyQt6 + WebEngine, Pillow, tesseract 5 and English data. Run the AppImage with `--appimage-extract-and-run` if FUSE isn't installed.
Startup timing: `LAUNDROMAT_TRACE=1 ./Laundromat-*.AppImage` prints a timeline (timings only). Headless check of the native window: `QT_QPA_PLATFORM=offscreen python3 app.py --selftest --shot out.png`.
The browser dev mode (`run.sh`, dev URL hashes) was retired in 0.4.1 and the web server (`laundromat.py serve`) in 0.4.3: the AppImage is the only window, and nothing listens on a port.

## Replaces pii-cleanse
`laundromat blacklist add-stdin|add|check|remove|count` replaces `pii-blacklist`; the GUI replaces `pii-cleanse`. The pii-guard ENGINE and the Claude Code hooks stay: Laundromat depends on them.

## Releasing (always: commit, version, tag, release)
1. Bump `VERSION` in `api.py`, add a section to `CHANGELOG.md`, commit, then `git tag -a vX.Y.Z -m "Laundromat X.Y.Z"` (semver).
2. `docker/build.sh` builds `dist/Laundromat-X.Y.Z-x86_64.AppImage` (+ `.sha256`) in Docker and self-tests it offline.
3. `./release.py` re-runs the offline self-test on that exact file, creates the private `laundromat` repo on your Gitea if needed,
   pushes `main` + the tag, and creates the release with the AppImage + sha256 attached; then does the same on GitHub (public
   `beardofbeespool/laundromat`, remote `github`). Credentials are never printed; `--force` replaces an existing release for the tag,
   `--no-github` skips GitHub, `--github-only` publishes only there.
4. Identity: commits and tags must use `beardofbeespool <16466705+beardofbeespool@users.noreply.github.com>` (set in this repo's
   git config). `release.py` refuses to publish if any commit or tag carries another identity.

## Design language
`docs/DESIGN.md` is the rulebook for every window (page, dialogs, Qt pickers and messages): btop-style titled panels, a border color per kind of panel, red hot letters, `[x]`/`(•)`
controls, footers that never scroll away, the image editor that fills the window. Read it before any UI work; `tests/test_design.py` enforces what a machine can check.
In the editor the wheel zooms about the cursor (space-drag or middle-drag pans, `+` `-` `0`). The Docker self-test saves a screenshot of every dialog to `dist/design-*.png` for visual review.

## Needs
Python 3, Pillow, tesseract + `tesseract-data-eng` (for images). No pip installs.

## Tests (fake data only)
    python3 -I -W ignore tests/test_laundromat.py
    python3 -I tests/test_design.py      # design-language lint (docs/DESIGN.md)

The earlier chat prototype is kept untouched (`run-chat.sh`, `server.py`, `index.html`, `README-chat.md`) and is not part of Laundromat.
