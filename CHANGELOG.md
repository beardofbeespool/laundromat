# Changelog

Versioning: semver. Every release = a commit, an annotated `vX.Y.Z` tag, and an AppImage (+ sha256) attached to the release on Gitea and GitHub.

## 0.4.6
- **Redact nothing** (`[ ] redact nothing` in the clean pane's title, alt+t, per window): pull text in and the engine does NOT wash it; only what you redact by
  selection applies. Shown as a caution in amber (banner above the panes, amber clean-pane border, `✎ MANUAL` in the title, `✎` in the window list); copy and
  download log a reminder. Other windows keep washing automatically.
- **Redact selection as…** (alt+k, replaces "block (session)"): pick the mask — `<NAME>`, `<USER>`, `<EMAIL>`, `<PHONE>`, `<ADDRESS>`, `<DOMAIN>`, `<HOST>`,
  `<IP>`, `<ORG>`, `<ID>`, `<SECRET>`, `<BLOCKED>` — or type your own (`street name` -> `<STREET_NAME>`). Every occurrence (whole word, any case), every window,
  until you reset the session lists; memory only. The last mask is remembered (alt+k, Enter). The dialog lists your redactions with ✕ to remove one. Selections
  work in the dirty pane or the clean pane, and in normal windows too (on top of the engine).
- Self-test: redact nothing + `<NAME>` through the real window; the new dialog in the design checks. Unit tests for labels, removal, reset, manual mode
  (never runs the engine, even for big texts) and labels reaching the parallel workers.

## 0.4.5 (speed)
- **Big texts are washed in parallel**: over 1 MB, the text is cut at safe record boundaries (never inside a PEM key, a Docker `Binds` list, a k8s `hostPath`, an
  indented/continued block or after a line that opens one) and washed by worker processes (`laundromat.py _chunk`, same engine, same session allow/block lists).
  The engine's leftover check then runs once more over the whole joined output. Output is byte-for-byte identical to a single pass (tested with 165 cuts through
  multi-line secrets). Fake 9 MB log: 11.5 s -> 2.4 s; 13 MB: 16.5 s -> 3.5 s (window and CLI). Chunks stay under 4 MB, far from the base sanitizer's 60 s timeout.
- **Shared engine: faster blacklist matcher** (`~/.claude/pii-guard/engine.py`, backup `engine.py.bak-20261119`): same result, computed with a one-shot C HMAC,
  incrementally built phrases, precomputed line numbers and a bounded per-phrase cache. 2.4x faster cold, 3.7x warm; parity-tested against the old algorithm with fake
  terms (the hooks get the speed-up too).
- **Window**: a window's wash is reused while its text and the lists are unchanged (switching windows / toggling wrap no longer re-washes); loading a file no longer
  washes it twice; big washes log how long they took; time estimates account for the cores.
- Tests: safe-split properties, parallel == single pass with many cuts, blacklist matcher == reference algorithm.

## 0.4.4
- **Save dialogs open where the original file is.** `notes.clean.log` starts in the folder `notes.log` came from (also inside dropped folders); otherwise the folder of
  the last dropped/picked item, then the last folder used, then Downloads.
- **Big files**: the window's limit goes from 8 MB to 64 MB. Big texts are washed one at a time with a console spinner and an estimate (about 1.5 s per MB), wait longer after
  typing before re-washing, and copy/download refuse to hand out output older than the text. CLI file limit lifted (2 GB) with a progress line for files over 1 MB.
- **The AppImage is the CLI too**: `Laundromat.AppImage wash FILE` (strip, blacklist, check, --help) runs the command instead of opening the window.
- Self-test: 2.5 MB / 20k-line file through the window, copy refused while washing, save-folder lookup, and the AppImage's `check` + `wash` in the build gate.

## 0.4.3
- **Removed the web server** (`laundromat.py serve`, its HTTP handler, password/token/Host checks, and the page's HTTP fallback). Laundromat now never listens on a port:
  the AppImage window (QWebChannel bridge) is the only UI, and the CLI (`wash`, `strip`, `blacklist`, `check`) stays.
- Tests: the server tests are replaced by a check that no `serve` command exists.

## 0.4.2
- **Word wrap**: `[ ] wrap` in the dirty pane's title (alt+w, remembered). Both panes wrap; every clean line still starts level with its dirty line (the clean pane pads each
  line to the height its dirty line wraps to) and sync scroll follows by line. Works with sync scroll on or off; the divider and window resizes re-measure.
- Fix: with sync scroll off, the clean pane used to wrap while the dirty pane did not; wrapping is now one explicit setting for both.
- Self-test: word-wrap alignment check (max line offset, mirror vs textarea height, sync scroll).

## 0.4.1
- Retired the browser dev/testing mode: `run.sh`, the dev URL hashes (`#dlg=`, `#shot=`, `#demo`, theme hashes) and the dev-only `/_wait` endpoint are gone. Test with the AppImage.
  `laundromat.py serve` stays only for LAN self-hosting (password required off loopback) and a possible later Docker image.
- The Docker self-test now saves a screenshot of every design check (`dist/design-*.png`: each dialog at 1280x720, the editor at 1280x720 .. 2560x1300) for visual review.

## 0.4.0
- **Design language document: `docs/DESIGN.md`.** The exact rules the app follows (themes and every token, panel anatomy and the meaning of each border color, controls, states,
  layout, dialog anatomy, the image editor, motion, glyphs, wording and tone, Qt windows, anti-patterns, a checklist). It is the reference for every future window.
  `tests/test_design.py` (74 checks, in the build gate) enforces the machine-checkable parts and keeps the document in sync with the theme tokens.
- **Every dialog rebuilt in that language**: the drop chooser ("what are we washing?"), add terms, strip metadata (setup + progress) and the image editor are now titled
  colored panels with a dashed footer of red-hot-letter action rows, instead of plain `<h3>` boxes with browser controls. Checkboxes are `[x]`, radios `(•)`, selects and
  sliders are restyled, option rows highlight as a solid bar, progress is the `■` meter. Alt+letter works inside a dialog (and never fires an action behind it), Enter runs the
  primary action, focus starts on the primary action.
- **Fix: the strip dialog no longer runs off the window.** Its footer (strip & save / cancel) is always visible; the body scrolls. At 1280x720 the normal case needs no scrolling at all.
- **Image editor fills the window at any size.** It is as tall and wide as the window, the sidebar's shapes list takes the free height, the warnings sit in their own panel, and the
  image is centered in its stage with a 20px buffer (no more window bigger than the photo, no forced scroll). Fit now fits both directions (up to 200%) and re-fits when you resize.
- **Zoom with the scroll wheel** (about the cursor, 5%-3200%, the point under the pointer stays put), pan with space-drag / middle-drag / scrollbars, `+` `-` `0` keys, zoom % in the stage title.
- Main screen: the side column scrolls instead of overlapping when the window is short.
- Dev: `#dlg=terms|choice|strip|archive|progress|editor|zoom` opens a dialog with fake data; `#shot=SECONDS`; `/_wait?s=N` (dev server) for headless screenshots.
- Native self-test gained a design stage: footer visible and titles unclipped at 1280x720 for every dialog, the editor fills 1280x720 up to 2560x1300 with the image centered, wheel
  zoom drift under 2px, alt+letter handled by the open dialog only.

## 0.3.5
- Redesign: the file/folder picker is rebuilt from the main screen's own pieces instead of a skinned Qt dialog. Separate PANELS with their own border colours
  and the title set into the border (`┤ 2files ├`, red hotkey letter) exactly like the page: places (gray), files (olive), actions (teal), name (salmon), top
  path panel; in the default theme that is five different outline colours. An "actions" list with red hotkeys and Alt+letter shortcuts (s/o accept, n new
  folder, u up, m home, h hidden files, c cancel). Hover is a solid selection-colour bar with dark text, PAINTED BY US, so letters can never vanish (the old
  stylesheet hover swapped only the text colour, which turned it black when the background did not paint).
- Icons: Qt's tiny dark toolbar icons are replaced by bordered text glyphs (<- -> up +), and file/folder/image/archive/drive icons are drawn as clear outlines in the
  theme's colours, with a dark variant on the selection bar. Message boxes (and the page's confirm/alert) use the same panels.
- Fix: "show hidden files" was always on (QDir.NoFilter is -1, every flag); dotfiles are hidden by default now.
- Tests (tests/test_qt_widgets.py, part of the build gate): panel border colours sampled from rendered pixels for all four themes and four distinct outline colours
  in kvm; hover fill + dark text pixels; icon stroke visibility and the selected variant; filters, hidden files, multi-select returns files only, folder
  create/enter, ../ names cannot escape, overwrite confirmation. Contrast ratios (hover text on the bar, body, titles, hotkeys) are checked for every theme.

## 0.3.4
- New: the app's own Qt windows now look like the page. The save dialog, the output-folder picker and message boxes use the same btop-style themes (kvm, navy,
  phosphor, amber): same colours, monospace font, rounded or square borders per theme, dashed header, themed buttons and selection bar, "┤ title ├" window
  titles. The page tells the app when you switch theme, so dialogs opened afterwards match immediately. (The title bar and close buttons are drawn by the
  desktop and keep your system look.)
- Change: "pick photos", "pick a folder" and "open files" use the same themed Qt dialogs instead of your system pickers; they remember the last folder.
  Escape hatch: `LAUNDROMAT_SYSTEM_PICKER=1` restores the system pickers.
- Tests: Qt palettes are checked against the page's CSS variables for all four themes; the native self-test switches the page theme and checks the Qt
  stylesheet followed. `tools/qt_dialog_shot.py THEME OUTDIR` renders the dialogs offscreen for a visual check.

## 0.3.3
- Fix: stripping several photos in the app opened a "Save cleaned file" window for EVERY photo. All the saves arrived while the first dialog was open (its nested
  event loop delivered them) and each opened its own dialog. Downloads are now strictly serialized, and batches no longer use save dialogs at all.
- New: batch results go into a FOLDER. In the app the default is "<name>-cleaned" next to your originals (a dropped folder `Photos` -> `Photos-cleaned`,
  `export.zip` -> `export-cleaned`, loose files from `trip/` -> `trip-cleaned`), created for you; the files are written straight into it with folder
  structure kept and an existing file never overwritten (" (1)"). The dialog shows the folder with a "change..." button (Qt folder picker with a
  new-folder button), and the finished screen has "open folder". The folder option is the default; "one ZIP" is still there. The app now remembers the REAL
  paths of what you drop or pick (the page cannot see them) by watching drop events without consuming them and by wrapping the file picker.
- Safety: writes are confined to the chosen folder (no ../, no absolute names, no symlink escapes); tested in tests/test_outdir.py.
- Tests: the native container stage now checks the default "-cleaned" folder, the change button, that files land on disk verified clean, and that no save
  dialog was used for a folder batch.

## 0.3.2
- New: **ZIP archives** (e.g. a photo-library export). Drop a .zip on the window: it is opened in place, the photos inside are stripped (folder structure
  kept) and written to `<name>.clean.zip`; your original is never touched. Stored and deflated entries, UTF-8 names. Everything that is not a photo
  (videos, .json/.xmp sidecars, HEIC and other unsupported photo formats) is LEFT OUT of the output by default and listed in the dialog and the summary
  ("NOT in the output (not cleaned)"), because those files can carry GPS and dates; a tickbox copies them in UNCHANGED if you really want that.
  macOS/Windows bookkeeping files (__MACOSX, ._*, .DS_Store, Thumbs.db) are ignored. CLI: `laundromat strip archive.zip [--include-other]`
  (zip-slip names are neutralised, size cap per entry, corrupt zips rejected).
- Fix: dropping a .zip printed "too big for the browser view; use `laundromat wash`" (the app treated it as a text file). Other oversized binaries now say
  "not a photo or a text file (unsupported type)".
- Release script: resumes an interrupted release (release exists but assets missing) instead of refusing.
- Tests: CLI archive suite (zip-slip, collisions, sidecars, include-other, corrupt), the page's ZIP reader checked against Python-made archives under Node,
  and a container stage that drops a fake photo-library .zip on the real window and inspects the .clean.zip on disk.

## 0.3.1
- New: **batch metadata stripping** from the main interface. Action "p: strip a whole folder of photos..." (folder picker), you can also DRAG a folder
  (or many photos) onto the window (folders are expanded recursively, relative paths kept), and "s: strip metadata (pick photos)..." takes many files.
  The strip dialog now has "save as": **one ZIP** (a single save, folder structure kept; own ZIP writer, verified against Python's zipfile) or
  **individual files** (in the app: choose a folder once, the rest save there automatically). A progress bar, a live per-photo result list (checkmark /
  warning / error, categories removed, size before -> after), a **stop** button, and a summary (how many verified clean, total size change, what was found
  in how many photos). Esc cannot abandon a running batch (use stop).
- Test: the container self-test drops a folder of 6 fake-metadata photos through the real page and checks both outputs on disk (ZIP: CRCs, folder
  structure, every photo re-inspects clean; individual files: one prompt, all clean). Fixtures in tests/fixtures/batch.

## 0.3.0
- New: **strip metadata only** for JPEG/PNG (and WebP/TIFF/BMP/GIF re-encoded), no OCR/faces needed. Default = remove EVERYTHING (GPS, dates, camera,
  serial numbers, owner/copyright/description, software, maker note, exposure, XMP, IPTC, comments, embedded thumbnails and anything appended after the
  image). Levels: everything (default) / privacy (keeps exposure settings) / location only (GPS + XMP) / custom (tick categories). A report lists what
  was found, removed and kept, and the output is re-inspected and marked "verified clean". JPEG and PNG are rewritten at segment/chunk level so the
  picture data is copied byte for byte (pixels identical, tested). Orientation and the colour profile are kept by default (each can be unticked; dropping
  orientation bakes the rotation in, re-encoding JPEG).
- New: dropping or opening images now asks "edit & redact" or "strip metadata only" (remember-for-session tickbox); new action "strip metadata only…" (Alt+S);
  dialog shows what each file contains before you decide; settings are remembered. CLI: `laundromat strip FILE... [--level ...] [--inspect]`.
- Fix: "Image expired. Wash it again." when saving. The image was consumed by the first save, so repeat clicks failed; saving is now repeatable and the
  editor releases the image when it closes. The save button disables with a "saving..." status while working.
- Fix: saving a big photo was very slow (PNG optimize ~10 s). Saving now follows the source (JPEG in -> JPEG q95 out, with a JPEG/PNG selector); large
  photos preview as JPEG in the editor; the saved file is still rendered from the original pixels. The colour profile is kept on save.
- Fix: the native save dialog could open BEHIND the app window. It is now Qt's own always-on-top dialog; multi-file saves ask for a folder once.
- Build: strip.py is bundled; the container self-test checks the stripper in the bundled Python.

## 0.2.8
- Fix: the flagged banner pushed the clean pane's text down, so lines no longer lined up with the dirty pane. The banner now sits in a strip
  above BOTH panes (explicit grid rows, no gap when hidden), so line N is at the same height in both panes whether or not it is showing.
  The container self-test now measures both panes' text tops/heights with the banner showing and fails if they differ.

## 0.2.7
- UI: a flagged result can no longer be missed. Solid red banner across the clean pane (what was flagged, how many likely spots are outlined),
  pulsing red border on the pane (static under prefers-reduced-motion), a red warning mark next to each flagged file in the windows list
  (every dropped/opened file is checked in the background), a "N flagged" badge in the header, and a FLAGGED row in the stats panel.
  The pane title just says FLAGGED now (the old long text collided with the stats panel).
- Housekeeping: the project folder is now `laundromat` (was `safe-chat`) to match the repo.

## 0.2.6
- Change: when the engine suspects something remained ("possible PII remained (email)") the app no longer replaces the whole output with a
  "withheld" marker. It shows the REDACTED text with a warning (FLAGGED in the header, stats and console), outlines likely leftovers in red
  in the clean pane, and copy/download work (with a warning logged). New engine option `cleanse_text(text, best_effort=True)`: the default is
  unchanged, so the Claude Code hooks still get the withheld marker. A true "withheld" (engine error) still blocks, since there is no text.
- Strict mode kept where it protects someone else: `laundromat wash --strict` (what tools/wash uses) still withholds everything on any
  suspected leftover. CLI exit codes: 3 withheld, 4 flagged (redacted, review it). Files are written with a FLAGGED warning.
- Fix: the AppImage build deleted QtWebEngine's `en-US.pak`, so Chromium printed pages of locale warnings; it is kept now (build fails if
  missing) and QTWEBENGINE_LOCALES_PATH is set explicitly.
- Diagnostics: more startup trace points. Finding: the 4-5 s first launch is cold-start cost (squashfs + Chromium first run); later launches are instant.

## 0.2.5
- Perf: faster, whiter-flash-free startup. The window is shown first (dark background from the first frame) and the self-test, OCR canary
  and face model run in the background. OpenCV and numpy are imported on first use, not at startup. Status never blocks: the `ocr` and
  `faces` indicators show amber while checking. Washing still FAILS CLOSED: every API call waits for the startup self-test and is refused
  if it failed (tests cover both). A failed self-test now shows an error dialog after the window appears.
- New: `LAUNDROMAT_TRACE=1 ./Laundromat-*.AppImage` prints a startup timeline to stderr (timings only, no user data).

## 0.2.4
- New: multi-select in the shapes section. "select all" / "none" buttons, Ctrl+A, Ctrl-click to add/remove, Shift-click for a range (list
  and image). Color, fill type and strength changes apply to every selected shape; Delete (key or button) removes every selected shape;
  dragging any selected shape moves the whole group (clamped to the image). There is no separate "delete all" button: select all + Delete.
- Fix (tests): the node test file ended with process.exit() before later tests could run; they now run (13 editor-logic checks).

## 0.2.3
- New: host-name redaction (supplement rule). Names with 3+ labels ending in a real TLD (e.g. reverse-DNS names like `x-f14.1e100.net`,
  URL hosts) and any name under a private TLD (`nas.local`, `printer.lan`, `.home`, `.internal`, `.corp`) become `<HOST>`. Two-label public
  domains (`google.com`), file names (`report.final.csv`) and versions are deliberately left alone. Session "allow" overrides it. OCR picks it
  up automatically, so the host name next to a redacted IP now gets boxed too.

## 0.2.2
- Change: OCR redacts only what needs redacting. It used to box a whole text line whenever anything on it changed; it now aligns the
  original words against the washed text and boxes only the changed words (the IP, not "64 bytes from ... icmp_seq ... time="). Boxes are
  also padded more tightly so they don't bleed into neighbouring lines. Fail-safe: a withheld/dropped line, or a change that can't be
  attributed to words, still boxes the whole line.
- New: color row is clearer (bordered picker with a hint), 7 swatches (black, white, gray, red, yellow, blue, green), and a "recent"
  row remembers colors you picked or sampled with the pipette.
- New: "delete all (N)" in the shapes panel (undo restores them).

## 0.2.1
- Fix: ellipses are now true ellipses (8 resize handles; corners scale evenly, edges stretch one side, Shift on a corner stretches freely)
  instead of a 28-point polygon whose single corners could be pulled into spikes. Polygons and rectangles keep corner pulling.
- Fix (safety): the saved image and the editor preview now agree. The server filled self-intersecting shapes by the even-odd rule and left
  holes (e.g. a star's center) while the editor showed them covered; it now uses the same nonzero-winding rule, proven against a brute-force
  winding test. The preview is also cumulative like the server (a blur over a black box stays black) and averages pixelate blocks properly.
- Change: removed the mandatory "check final output" + approval step; Download is always available. "check final output" remains as an
  optional preview of exactly what will be saved.

## 0.2.0
- New: face detection (OpenCV YuNet, offline, 232 KB model bundled and pinned by SHA-256). Faces become editable shapes, pixelated by default.
  Faces only; bodies are not detected. `faces` indicator in the header; if unavailable the editor says so loudly.
- New: image editor. Rectangle / ellipse / polygon tools, drag corners for uneven sides, double-click an edge to add a corner or a corner to
  remove it, move shapes, per-shape solid color (color picker, swatches, pipette), blur or pixelate with enforced minimum strengths, apply to
  all, undo/redo, zoom, shape list. The server renders the final image; "check final output" must be viewed (and re-viewed after edits)
  before the approval box unlocks.
- Change: OCR boxes from the three passes are merged (45 -> ~7 shapes on a typical screenshot).
- Fix: image dialog no longer clips the image; malformed shapes raise instead of being skipped (fail closed).
- Perf: OCR washes all lines/words of an image in one engine call (was one call per item, ~50 ms each): 15.7 s -> ~1.6 s on a photo
  screenshot. A test proves batched results equal one-by-one results.
- Fix: the supplement "Name:" rule was case-insensitive over its whole pattern and could cross newlines, so it swallowed words from the
  next line. Now one line only, case-insensitive on the keyword only (regression test).
- Fix: face coordinates were numpy floats and broke JSON encoding, which hung the native window's spinner forever. Face values are plain
  floats, `api.dumps` handles numpy numbers, and the native bridge always replies (even on an encoding error).
- Note: browser mode (`./run.sh`) shows `faces` red unless OpenCV is installed on the host (`python-opencv`); the AppImage bundles its own.

## 0.1.1
- Fix: image washing returned "No text detected" in the AppImage. The bundled tesseract lacked its `configs/` files, so it exited
  successfully with no output. Now: configs are bundled, TSV output is requested explicitly, and any "can't open"/empty-output
  failure raises instead of looking clean.
- New: OCR canary (render known text, read it back). The OCR indicator and image washing depend on it; fails closed.
- New: versioned AppImage names with a `.sha256`; container self-test also washes a real screenshot with the bundled OCR.
- New: `tools/inventory.py` (masked structural inventory used to plan retiring pii-sanitizer).

## 0.1.0
- First build: web UI, native AppImage window (no server/port), CLI, shared pii-guard engine, btop-style themes.
