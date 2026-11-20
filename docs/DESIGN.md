# Laundromat design language

**Read this before building or changing ANY window, dialog, control or message in Laundromat.** It is the rulebook: if the page, a dialog or a Qt window
disagrees with this file, the window is wrong (or this file needs a deliberate edit in the same commit). `tests/test_design.py` checks the machine-checkable
parts, `tests/test_qt_theme.py` keeps the Qt palettes equal to the page CSS, and the native self-test has a *design* stage that measures the real dialogs
(footer visible at 1280x720, editor fills the window at 2560x1300, image centered, wheel zoom, alt+letter).

The look is **a btop-style terminal**: monospace text, thin rounded borders with the title sitting *in* the border, a different border color per kind of
panel, red hot letters for keyboard shortcuts, a solid selection bar, `■` meters, braille spinners. Nothing in the app should look like a web form or a
desktop dialog.

---

## 1. Principles

1. **Everything is a titled panel.** The main screen, every dialog, every group inside a dialog: a 1px border with the title written *into* the border
   (`┤ title ├`). No `<h1>`-`<h6>` headings, no boxed groups with a heading line, no `<fieldset>`.
2. **Color has meaning.** A panel's border color says what is in it (section 4). Never pick a color because it "looks nice here".
3. **Only theme tokens.** Every color comes from a `--token` (section 2), so all four themes work. The only literals allowed are the fixed alarm reds,
   white-on-red, and the transparency checkerboard. The lint fails on anything else.
4. **Keyboard first, shown in red.** Every action has a hot letter shown in `.hk` red. Nothing needs the mouse.
5. **Nothing browser-default.** Checkboxes are `[x]`, radios are `(•)`, selects/sliders/scrollbars/buttons are restyled. A stock control is a bug.
6. **Fills the window, never dead space.** Layouts flex with the window. If content is bigger than the window, the body scrolls but the footer (the actions)
   never does. If the window is bigger than the content, the content centers or the flexible panel grows.
7. **Lowercase, terse, a little cheeky** (section 11).
8. **Local and honest.** The UI never implies something left the machine; warnings are shown, never hidden (flagged output is shown *redacted* with a banner,
   not withheld).

---

## 2. Themes and tokens

Themes are CSS variables on `html[data-theme="..."]`: **kvm** (default), **navy**, **phosphor**, **amber**. The page tells the native app when the theme
changes (`/native/theme`) so Qt windows follow. To add a theme: add a CSS block, add it to `THEMES` in the script, add a palette in `qt_theme.py`
(the test compares them one to one).

| token | meaning |
|---|---|
| `--bg` | window / panel background (also paints the gap behind a border title so it "cuts" the line) |
| `--fg` | normal text |
| `--dim` | secondary text: hints, labels, counts of nothing, `.dim`, `.note` |
| `--b0` | neutral border (dialog frame, buttons, inputs, the top banner) |
| `--b-dirty` | border of **source / input** panels (what you gave it) |
| `--b-clean` | border of **result / working-surface** panels (what it made; the image stage; save-as) |
| `--b-stats` | border of **numbers / categories** panels (stats, category lists, fill) |
| `--b-win` | border of **selection lists / names / warnings** (windows, shapes, archive notes, heads-up) |
| `--b-act` | border of **controls / actions** panels (actions, tools, options) |
| `--b-con` | border of **console / progress / log** panels |
| `--acc` | accent: panel title text, numbers (`.cnt`, `.row .v`), focus ring, primary action, slider thumb |
| `--hot` | the red hot letter (`.hk`), footer key names |
| `--sel-bg` / `--sel-fg` | the solid selection/hover bar and the text on it (always pair them; text-shadow is removed on the bar) |
| `--g1` `--g2` `--g3` `--g4` `--g5` | the meter gradient green > red. g1 = ok / done / checked `[x]`, g4 = warning (amber), g5 = error |
| `--ph-bg` / `--ph-fg` | placeholder chips (`<EMAIL>` style tags) |
| `--blk-bg` | session-blocked chips |
| `--r` | corner radius: 9px kvm, 11px navy, **0** phosphor and amber (square terminals) |
| `--scan` | scanline strength: 0 kvm/navy, .16 phosphor, .18 amber |
| `--glow` | text glow: none kvm/navy, an accent glow on phosphor/amber |

Fixed (not themed) on purpose: the alarm reds `#b02a37` (flag banner/chips), `#ff4d4d` (pulse), `#ff6b6b`, `#ff8a80`, white on red, and the checkerboard under
transparent images. Red means "possible PII remained" in every theme.

Per-theme panel colors: kvm uses six distinct hues (grey dirty, green clean, purple stats, salmon win, cyan act, grey con). navy uses one border color for
everything except the console. phosphor and amber use two greens/ambers (a brighter one for `clean`). The *mapping* is the same in every theme; only the
values change.

## 3. Type, spacing, shape

- Font: `"JetBrains Mono","Fira Code","Cascadia Code","DejaVu Sans Mono",ui-monospace,Menlo,monospace`, **13px / 1.45**. Small print (`.note`, footers) is 12px.
  Qt uses the same stack at 13px. One font, one size, no bold except hot letters, primary actions, names in option rows, and banners.
- Gap between panels: **14px**. Page padding `16px 12px 8px`. Panel body padding `12px 12px 8px`; inner dialog panels (`.pb`) `16px 12px 10px`.
- Corners: `var(--r)` on panels; `min(var(--r),6px)` on inputs and inline buttons (so square themes stay square and round themes do not get pills).
- Scrollbars: thin, `--dim` thumb at 70%, transparent track, 9px.
- Dashed rules (`hr`, the dialog footer top) are `1px dashed` of `--dim` at 60%.

## 4. Panels

```html
<section class="panel p-clean">
  <div class="t"><i>┤</i><sup>2</sup><span class="hk">c</span>lean <span class="dim">· 13 redactions</span><i>├</i></div>   <!-- title, left -->
  <div class="t r"><i>┤</i><label><input type="checkbox"> sync scroll</label><i>├</i></div>                              <!-- optional, right -->
  ...content...
</section>
```

- The title is `.panel > .t`, absolutely positioned at `top:-.78em; left:14px`, background `--bg`, the brackets `<i>┤</i>` `<i>├</i>` take the border color.
- Titles are **lowercase nouns** (`files`, `save as`, `heads up`). Extra info after a `·` in `.dim`. A superscript number (`<sup>3</sup>`) is the panel number on the main
  screen only. Hot letters in main-screen titles are decorative; real hotkeys live on action rows and labels.
- Title text must not clip: any scroll container that holds panels needs **at least 12px of top padding** (the title sits ~10px above the border).
- Border color classes, **by meaning**:

| class | holds | examples |
|---|---|---|
| `p-dirty` | the source, what the user gave | dirty pane, `dropped`, `files`, `blacklist` input |
| `p-clean` | the result / working surface | clean pane, `image` stage, `save as`, strip `results` |
| `p-stats` | numbers and categories | stats, `categories`, `fill`, `summary` |
| `p-win` | selections, names, warnings | windows list, `shapes`, `archive`, `heads up` |
| `p-act` | controls and actions | actions, `tools`, `how much to remove`, `keep`, `pick a cycle` |
| `p-con` | console, progress, log | console, strip `progress` |
| `p-b0` | neutral frame | the dialog itself, the top banner |

A panel without one of these classes is a bug (the lint checks inside dialogs).

## 5. Controls

| control | class / markup | looks like | rules |
|---|---|---|---|
| **action row** | `<button class="act"><span class="hk">y</span>copy clean text</button>` | `y copy clean text` | red letter + 0.7em, full-width row, hover = solid `--sel-bg` bar with `--sel-fg` text. The letter is repeated in the word on purpose (`b blacklist selection`). Commands use `.act`, always |
| primary action | `.act.pri` | accent color, bold | one per view; Enter runs it in dialogs marked `data-enter` |
| toggle row | `.act.on` | solid bar | tools in the editor |
| **list row** | `.item` / `.item.sel` | hover tint (35% of `--sel-bg`), selected = solid bar | windows list, shapes list |
| **option row** | `<label class="opt"><input type="radio">...<span class="note">...</span></label>` | `(•) everything` with a note under it | whole row is the target; checked radio row = solid bar (hot letter and note switch to `--sel-fg`); a `.note` inside `.opt` is a block indented 3.6ch |
| checkbox | `<input type="checkbox">` | `[ ]` / `[x]` (checked = `--g1`) | label sits right after; in-word hot letter `<span class="hk">o</span>rientation` |
| radio | `<input type="radio">` | `( )` / `(•)` | same |
| select | `<select>` | bordered, `--acc` caret | never the OS control |
| slider | `<input type="range">` | thin track, `--acc` block thumb | value shown right in `.cnt` |
| color | `<input type="color">` + `.sw` swatches | a bordered box + 20px chips | the OS color picker is the only OS UI allowed (it cannot be restyled) |
| inline button | `.btn` | bordered, compact | only for small controls *inside* a panel (`change…`); never for commands |
| title button | `.tb` | dim text, accent on hover | in a `.t.r` title (zoom `fit` / `z:100%`) |
| text area | `.dlg textarea` | thin dim border, accent border on focus | |
| numbers | `.cnt` or `.row .k/.v` | accent | label dim on the left, value accent on the right |
| meter | `meter(pct,width,flat)` | `■■■■■■□□□□` | gradient green>red means *a level where higher is worse* (dirt level); `flat` = single green for *progress* |
| sparkline | `▁▂▃▄▅▆▇█` | | the top banner |
| chips | `.ph` (placeholder), `.blk` (session block), `.held`, `.sus` (suspected leftover) | | `.held`/`.sus`/flag banner use the fixed alarm red |
| spinner | braille frames | | busy indicator in the console |

States: **hover** = solid selection bar (rows) or accent border (inline). **focus-visible** = `1px dashed --acc` outline. **disabled** = `--dim`, `not-allowed`, no hover bar.
**selected** = solid `--sel-bg` bar. **checked** = `--g1`. **on** = solid bar.

## 6. Layout (main screen)

`#app` is a grid: top banner / `#mid` / footer, `gap:14px`. `#mid` = left column (flagbar, split dirty|clean panes, console 138px) + the 300px side column
(stats, windows, actions). The side column scrolls (never overlaps) when the window is shorter than its content; the windows list shrinks first.
**Redact nothing** (`[ ] redact nothing` in the clean pane's title, alt+t, per window): the engine does not run for that window; only the user's selection
redactions apply. It is a caution the user chose, so it uses the amber `--g4`, never the alarm red: the flag bar turns amber (`#flagbar.manual`, text in `--sel-fg`),
the clean pane's border turns amber, its title says `✎ MANUAL`, and the window list marks the window with `✎`. Copy/download log a reminder.
**Redact selection as…** (alt+k) is the place to choose a mask: `<NAME>`, `<EMAIL>`, `<DOMAIN>`… or a custom label typed in (normalised to `<LIKE_THIS>`);
masks render as `.ph` chips, `<BLOCKED>` as a `.blk` chip. The same dialog lists the session's redactions with ✕ to remove one.
**Word wrap** (`[ ] wrap` in the dirty pane's title, alt+w, remembered) wraps both panes. Alignment still holds: the clean pane renders one `.ln` block per line,
padded to the height its dirty line wraps to (measured with a hidden mirror of the textarea), and sync scroll maps by line and fraction of line instead of by pixel.
A clean line can only end up taller than its dirty line if a placeholder is longer than the text it replaced; the scroll mapping keeps the top of the view in step anyway.
The two panes scroll in sync by default and **their lines must stay aligned** (the flagged banner sits *above* both panes for that reason; the
self-test measures 0.0px difference).

Under 900px wide the layout collapses to one column.

## 7. Dialog anatomy

Every dialog is built from the same pieces. Copy an existing one; do not invent a new shape.

```html
<dialog class="lm" id="mydlg" data-enter style="--dw:660px">        <!-- --dw = preferred width; capped at 100vw-48px -->
  <section class="dlg panel p-b0">
    <div class="t"><i>┤</i>what are we washing?<i>├</i></div>        <!-- the dialog's own title -->
    <div class="dlgwrap">                                             <!-- one per VIEW; a dialog may have several (strip: setup, progress) -->
      <div class="dlgbody">                                           <!-- scrolls; panels live here; .cols2 + .col for two columns -->
        <section class="panel pb p-dirty"> <div class="t">...</div> ... </section>
        <section class="panel pb p-act">   <div class="t">...</div> ... </section>
      </div>
      <div class="dlgfoot">                                           <!-- NEVER scrolls: actions left, hint right -->
        <button class="act pri" autofocus><span class="hk">s</span>strip &amp; save</button>
        <button class="act"><span class="hk">c</span>cancel</button>
        <span class="hint">originals are never modified · <b>enter</b> = strip · <b>esc</b> closes</span>
      </div>
    </div>
  </section>
</dialog>
```

Rules:
- **Footer is sacred.** Primary action first, `cancel` next, the hint last (right-aligned, `<b>` keys in hot red). It must be visible at 1280x720 for every dialog.
  The body scrolls instead. (The user once had the save/cancel buttons pushed off screen by a tall dialog; that must never come back.)
- **Size to content**, up to a sensible width (`--dw`: 620 terms, 660 choice, 1120 strip, 100vw editor). Do not set fixed heights except the editor. No dead space: if a panel
  can grow (a list), let it (`flex:1`); if the dialog is wider than its content needs, narrow `--dw`.
- Two columns (`.dlgbody.cols2`) collapse to one under 900px. Put the long list on the side that has room; the strip dialog keeps *files / save as / keep* on the left and
  *how much / categories* on the right so the normal case needs no scrolling at 1280x720.
- **One element per job.** Choices that run something are `.act` rows with a `.note` underneath; settings are `.opt` rows; counts are `.cnt`.
- **Hot letters:** inside an open dialog, alt+letter presses the button or label whose red `.hk` is that letter (`dlgKeys` in the script). Letters must be unique per view (the lint
  checks) and the main screen's actions never fire behind a dialog. Use the prefix style on `.act` rows (`s strip & save`) and the in-word style on labels and options
  (`<span class="hk">o</span>rientation`).
- **Enter** runs the primary `.act.pri` when the dialog has `data-enter` (Ctrl+Enter inside a textarea). **Esc** closes. A running batch ignores Esc (use stop).
- **Initial focus** goes to the primary action (or the working surface in the editor), via `autofocus`, so a checked radio far down the body never scrolls the dialog.
- Views inside one dialog (strip: setup > progress) toggle with the `hidden` attribute (`[hidden]` always wins), never `style.display`, and the title updates
  (`strip metadata` > `stripping metadata` > `strip metadata · done`).
- **Phosphor/amber** scanlines also cover dialogs (`.dlg::after`).
- Visual review: `docker/build.sh` saves a screenshot of every dialog (and the editor at each tested size) to `dist/design-*.png`; look at them after every UI change.

### 7.1 The image editor (the one dialog that fills the window)

- `.dlg.ed` is `calc(100vh - 48px)` tall and `100vw - 48px` wide. Left column: the **stage** (`p-clean`, `1fr`) over a `heads up` panel (`p-win`, only when there is something to
  say). Right column (`clamp(290px,22vw,380px)`): `tools` (`p-act`), `fill` (`p-stats`), `shapes` (`p-win`, **grows** to take the rest and scrolls its own list).
- The image lives in `#imgwrap` > `#imgpad` (`margin:auto; padding:20px`), so it is **centered with a 20px buffer** on both axes and scrolls cleanly when it is bigger than the
  stage. The stage background is a faint lift of `--bg`, the transparency checkerboard is on the canvas only, so there is no fake "dead" area.
- **Fit** scales to the stage in both directions, up to 200% (`FIT_MAX`), and re-fits on every window resize until the user zooms by hand (`ResizeObserver`).
  At 200%+ the canvas is drawn pixelated so zoomed pixels stay crisp.
- **Wheel zooms about the cursor** (the image point under the pointer stays put; verified < 2px drift). Pan with **space-drag**, **middle-drag** or the scrollbars.
  Keys: `+` `-` zoom, `0` or alt+f fit, alt+z 100%. The stage title shows the zoom and `fit` / `z:100%`.
- Tools are `.act.tool` toggles with plain-letter hotkeys (`v r e p i`); everything else (save `s`, skip `k`, check final output `c`, apply to all `a`) is alt+letter.
  Shape list keys are shown as the red prefix (`^a` select all, `esc` none, `del` delete, `^z` undo, `^y` redo).
- Handles, outlines and the pipette are drawn on the canvas in yellow `#ffd400` / red `#ff4d4d`: these are image annotations, not UI, and must stay readable on any photo.

## 8. Motion and effects

Blinking prompt cursor (`.cur`), flag pulse on the clean pane (`flagpulse`), braille spinner, scanlines (`body::after`, `.dlg::after`) and text glow on phosphor/amber.
`@media (prefers-reduced-motion: reduce)` turns off the cursor blink, the pulse and the scanlines. No other animation; no transitions on layout.

## 9. Glyphs

Borders `┤ ├` (+ box lines), bullets `●` (status dots: `.ok` g1, `.bad` g5, `.pend` g4), separators `·`, ellipsis `…`, arrows `→ ↪`, check marks `✓ ⚠ ✗` (results list: `.spok`
g1, `.spw` g4, `.spe` g5), multiplication `×` (counts: `gps ×3`), meters `■`, sparks `▁▂▃▄▅▆▇█`, caret `^` for ctrl (`^a`). No emoji, no icon fonts.

## 10. Wording

Lowercase, terse, a little cheeky, never cute at the user's expense. Titles and buttons are short nouns/verbs. Hints explain *why* in one clause.

- Voice: `dirty in, clean out`, `spin cycle`, `no quarters required`, `what are we washing?`, `pick a cycle`, `nothing leaves this machine`.
- Warnings say what is **not** handled, plainly: `handwriting, logos, bodies and non-text identifiers are NOT detected. check the image and add shapes.`
- Be honest about guarantees: `solid is the only irreversible fill`, `NOT cleaned: videos and sidecar files can contain GPS and dates`.
- Counts and sizes in numerals with units: `6 photos`, `5 KB → 5 KB`, `7 of 7`. Separators are ` · `.
- Errors: what failed, which file, what to do (`ZIP64 archives are not supported in the window yet; use: laundromat strip archive.zip`).
- Product and format names keep their case only inside data (`JPEG`, `GPS location`, filenames); chrome text (titles, buttons, hints) is lowercase.

## 11. Qt windows (native app)

Qt windows (file picker, folder picker, save, message boxes, prompts) are drawn by the **same rules**, in `qt_theme.py` + `qt_widgets.py`:

- `qt_theme.PALETTES` mirrors the CSS tokens one-to-one (bg fg dim b0 acc hot sel selfg r, per-panel border colors, meter gradient). `qss()` styles every stock widget; `set_theme()` is
  called when the page switches theme, and the next window uses it.
- Never use a stock `QFileDialog`/`QMessageBox`. Use `styled_filedialog()` (`LmFileDialog`: **places / files / actions / name** panels, each with its own border color and a title
  in the border, alt+letter on the action rows, a dark selected-icon variant so icons stay legible on the selection bar), `LmMessage`, `LmPrompt`.
- `Panel` draws the titled border; `ActButton` paints its own hover (solid selection bar, text switches to `--sel-fg`; a stock `QPushButton:hover` once blacked out the letters);
  `GlyphButton` for the small toolbar glyphs; `ThemedIcons` recolors icons for the theme.
- Window titles use `┤ text ├` (`qt_theme.title`). The title *bar* is the desktop's; do not try to restyle it.
- Always-on-top, non-native dialogs (a native save dialog once opened behind the app). Downloads are queued one at a time. Every bridge route replies, or the page spins forever.
- New Qt window = a function of the palette, tested in `tests/test_qt_widgets.py` (offscreen) and eyeballed with `tools/qt_dialog_shot.py THEME OUTDIR`.

## 12. Anti-patterns (each one has happened)

- A dialog with an `<h3>` heading and boxed `.grp` groups. (Use titled panels.)
- Browser checkboxes/radios/selects, a blue focus ring, white or grey backgrounds, system fonts, bold section labels.
- A dialog taller than the window with its buttons cut off; fixed-height image boxes bigger than the photo with the photo stuck top-left; scrolling when there is room to flex.
- Command buttons drawn as bordered `.btn` pills (commands are `.act` rows). Title-case or sentence-case text in chrome.
- Colors that are not theme tokens (a hard-coded grey, a blue link). Reds are fixed and mean "possible PII remained", never decoration.
- Hover that blacks out text (always pair `--sel-bg` with `--sel-fg`). Selection bars with the red hot letter left unreadable.
- A flex `gap` inside a label that splits a hot letter from its word. (Labels use `.opt`, not `.fld`.)
- A scroll container that clips the first panel's border title.
- Showing something different in the two panes (lines must align), or hiding a flagged result instead of showing it redacted with a warning.
- Native OS dialogs (file/message) from Qt; per-file save dialogs in a batch.
- Adding a second way to do the same thing instead of reusing a pattern here.

## 13. Checklist for any new or changed UI

1. Which kind of panel is each piece? Pick the `p-*` by meaning (section 4). Title is a lowercase noun inside `┤ ├`.
2. Commands are `.act` rows with a red hot letter, unique within the view; settings are `.opt` rows; counts are `.cnt`; small in-panel controls are `.btn`.
3. Dialog = the anatomy in section 7: `dlgwrap` > `dlgbody` + `dlgfoot`, primary action first with `autofocus`, hint right, `--dw` set, nothing fixed-height.
4. Only theme tokens; works in kvm, navy, phosphor (square, glow) and amber.
5. Build (`docker/build.sh`) and look at `dist/design-*.png` (**1280x720** dialogs, editor up to **2560x1300**), then the AppImage itself; the footer is visible, titles are not clipped, nothing is dead space or scrolls needlessly.
6. Qt side: palette keys added to `qt_theme.PALETTES` if you add a token; new Qt window built from `qt_widgets` pieces.
7. Wording is lowercase and honest about what is and is not protected.
8. `python3 -I tests/test_design.py` passes, `docker/build.sh` passes (self-test design stage), CHANGELOG and this file updated if a rule changed.
9. Screenshots reviewed (fake data only) before the release; the user reviews real-data screenshots themselves.

## 14. Where things live

- `laundromat.html` — all page CSS (tokens, panels, controls, dialog + editor rules) and script (`dlgKeys`, `zoomAt`, `meter`, `lbl`).
- `qt_theme.py` / `qt_widgets.py` — native palettes, stylesheet, file picker, message boxes, prompts.
- `tests/test_design.py`, `tests/test_qt_theme.py`, `tests/test_qt_widgets.py`, `tests/test_editor.js`; `app.py` `design_stage` (real-page measurements in the build gate).
- `docs/DESIGN.md` — this file.
