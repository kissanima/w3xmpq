# Changelog

## v1.6.0 — 2026-12-15

### Changed — release version
- Package metadata, the source-checkout version fallback, README, release
  notes and this changelog now identify the snapshot as `1.6.0`. The tag is
  `v1.6.0`; the GitHub release carries standalone CLI/GUI binaries.

### Fixed — duplicated file names in the archive table
- The Name column's type-badge delegate cleared `opt.text` and then called
  `QStyledItemDelegate.paint()`, which re-ran `initStyleOption()` and restored
  the text. Qt painted the name once and the delegate painted it again, so long
  names looked doubled/overlapping.
- The delegate now paints the style background directly with
  `QStyle.CE_ItemViewItem` and draws the name once itself. `test_archive_layout.py`
  guards against reintroducing the `super().paint()` call in the Name path.

### New — layered path resolution
- Added `w3xmpq resolve MEMBER --source PATH [--source PATH ...]`. It reads one
  logical WC3 path through an ordered stack of MPQ archives and folders, with
  first-match-wins by default and `--all` to report every hit.
- Each hit records source index, source path, source kind, member, size and
  SHA-256. `--out` writes only the winning bytes; `--json` is machine-safe and
  never embeds byte arrays. A missing file is a clean partial result.
- Added reusable source profiles: `w3xmpq.core.layered.load_profile()` reads
  a JSON list or `w3xmpq-source-profile-v1` object with profile-relative paths.
  `resolve --profile FILE` appends explicit `--source` entries after the
  profile stack.
- Added `w3xmpq.core.layered.resolve_member()` and `tests/test_layered.py`
  (13 guards). The pattern is a clean-room take on layered data sources from
  W3AndroidEngine and upstream Warsmash; no AGPL code was copied.

### Verified — GUI rework gate
- Full separate `w3xmpq` suite after layered resolution and source profiles:
  **223 passed / 0 failed** in 419.62 s.
- Added `tests/test_gui_rework_gate.py` for the final acceptance checks: an
  old v1 saved-layout JSON restores and re-saves as v2, 900×600 keeps every
  primary action reachable, both themes repaint the archive/model/texture/
  drawer widgets (including the 3D viewport background), no widget hard-codes
  a hex colour, and the preview header stays within 360 px.

### Changed — main window (in progress)
- Open failures now render an inline `OpenErrorPage` inside the archive tab,
  with Retry and Close tab buttons; the modal critical message box is gone.
  `open_failed` still fires for existing callers/tests.
- File drops are handled by `DropArea` (welcome/body) and a new `DropTabs`
  subclass (tab bar) instead of duplicate `MainWindow` handlers. Dropping a
  second archive on an archive tab still opens a comparison; paths are
  normalised to the platform form.
- Added Quick open (Ctrl+P), a non-modal fuzzy palette over the current
  archive's file names that reuses `ArchiveView.jump_to`. Existing shortcuts
  and menus are unchanged.
- New `tests/test_main_window_rework.py` adds 5 focused guards. Full-suite
  verification for this phase is still pending.

### Changed — batch tab
- The heading is now a `headline`-role label, and the source field accepts a
  folder dropped from the file manager. Source and output paths are still
  remembered in settings.
- A progress bar and live per-map rows appear during the run. `BatchWorker`
  uses the core archive finder to announce each map through a queued
  `map_started` signal; rows start as `running`, become `finished` on map
  progress and are replaced by the real status/counts when the run completes.
- The #, Recovered and Failed columns now sort numerically through a
  `QTableWidgetItem` subclass backed by an integer UserRole. Double-click a
  row to open its output folder; **Open output folder** and **Copy results as
  CSV** are explicit buttons. New `tests/test_batch_view.py` adds 5 guards.

### Changed — archive view layout
- `SummaryStrip` is now one compact row: recovery headline/detail/progress,
  **Extract ▾** (all or selection), **Analyze ▾** (rebuild, export table, open
  folder) and a **Findings (n)** badge. The old Rebuild/Safety/Report buttons
  remain as hidden compatibility widgets.
- The folder tree is toggleable and shows file counts per folder; flat maps
  hide it and disable the toggle. It now sits in a vertical splitter with the
  analysis drawer, so drawer height and folder visibility can be remembered.
  Right-click gained **Copy block number** and **Reveal in folder tree**.
- The Name column paints a token-coloured type badge and a warning glyph for
  failed blocks with a `QStyledItemDelegate`; the Status column is blank for
  recovered rows and only reports actual failures. Folder tree colours now
  follow theme changes too.
- Selecting several rows shows a bounded multi-file panel with total size and
  an **Extract N files** button instead of previewing one arbitrary row.
- Saved layout state is now schema v2 (`vertical`, `folders_visible`,
  `preview_mode`, `find`); older v1 dictionaries still restore without error.
  New `tests/test_archive_layout.py` covers the folder toggle, multi-select
  panel, v1 migration, delegate painting and status text.

### Changed — preview pane split
- `PreviewPane` is now a thin router with a compact one-row header. Text/Hex
  and find logic moved to `text_preview.py`, texture display to
  `image_preview.py`, and all MDX state to `model_panel.py`; older public names
  remain as compatibility properties.
- The header now shows an elided name, a type-only chip, a segmented mode
  control with only valid modes, Save and an overflow menu for Find/Copy/Export
  FBX. Model controls moved to a floating toolbar over the viewport, with the
  animation strip still below it. Texture pages gained Fit/100% and a
  token-coloured transparency checkerboard.
- Mesh building, texture decoding and animation sampling run through the
  shared TaskManager with stale-token guards and cancellation on selection
  change. A loading page stays visible while work is queued, so selecting a
  model never blocks the UI.

### Changed — findings drawer rework
- The bottom drawer is now **Findings** with Report and Safety tabs only; the
  duplicated Tasks tab is gone. Completed and active jobs remain available in
  a new details popover on the status-bar TaskBar, with cancel actions.
- Report and Safety findings render through one structured row/card engine.
  Each finding has a severity chip, title, one-line summary and a collapsed
  detail that expands on click; file and block references stay clickable.
- The verdict and script name are no longer double-escaped: raw text is stored
  in structured rows and HTML-escaped once at render time. Unnamed blocks show
  the first 20 with a **Show all (N)** button, and each tab has **Copy as text**.
- Tab shutdown now disconnects drawer callbacks and clears job callbacks so
  closing a tab mid-scan no longer delivers results into deleted widgets.

### Changed — GUI theme foundation
- Both palettes now define `accent_hover` plus `info_soft`, `warn_soft` and
  `danger_soft`, with shared `SP_1`/`SP_2`/`SP_3`/`RADIUS` layout constants.
  Accent buttons hover to the new accent variant instead of the soft chip
  background, and have explicit pressed and focus states.
- Token-driven QSS now covers fields, combo boxes, slim scroll bars, sliders,
  check boxes, chip hover and a visible accent focus ring. Syntax highlighting
  and monospace text views use theme tokens and the platform fixed font, so no
  widget hard-codes a hex colour or Windows-only `Consolas`.
- The 3D viewport accepts a themed clear colour through `set_background()`;
  switching themes repaints it with the active `surface` token. This is the
  first phase of the GUI rework and does not change any layout or archive
  behaviour.

### Changed — unresolved texture geosets hidden by default
- Model previews now hide geosets whose texture reference cannot be decoded,
  plus small team-colour/blend geosets that are effect quads even when their
  base texture resolves. Warcraft III models such as
  `Abilities\Weapons\Bolt\BoltImpact.mdx` and `Units\Undead\Skeleton\Skeleton.mdx`
  use textured quads for impacts, trails, glows and billboards; the preview no
  longer draws them as solid planes by default.
- The model header shows `HIDDEN N` and the status bar reports how many
  unresolved-texture geosets are filtered. **Hide FX** in the model controls
  is checked by default and can be unchecked to inspect the raw geometry.
- Geosets without a texture path are kept: they may be team-colour or solid
  geometry. Animation, bone overlay and frame scrubbing continue to work on
  the filtered mesh. This affects only the preview, not FBX export, replay or
  simulation state.

### New — animation preview with bone overlay
- Selecting a model now lists its named MDX sequences and adds **sequence**,
  **Play/Pause**, a frame scrubber and a **Bones** toggle in a dedicated strip
  below the model viewport (the file header stays uncluttered). Playback swaps
  in bounded pre-sampled posed vertices; scrubbing is instant after the first
  sample of a sequence.
- A new package-only `core.mdx_animation` sampler decodes `SEQS`, `PIVT`,
  `BONE` / `HELP` node tracks and geoset skinning groups, then applies the
  measured WC3 rule (model-space vertices, no inverse bind, equal group
  weights). The bone overlay draws each node's joint head to its parent, with
  a short root stub. This is presentation evidence, not gameplay state.
- Caps keep the preview responsive: 48 samples, 96 nodes, 20 000 vertices,
  60 000 indices and 64 geosets per sampled frame. Sampled posed vertices for
  the real Kobold `Walk` sequence match the already-proven
  `Tools/mdx_animation.py` plan exactly at every compared frame.
- No material/visibility/attachment tracks, effects or screenshot parity are
  claimed; generated pose data remains read-only and does not touch FBX,
  replay hashes or the C#/Python simulation.

### New — textured model preview
- Selecting a model now resolves its non-team-colour BLP references from the
  current archive (plus local `War3.mpq` / `War3x.mpq`), decodes the pixels
  with the existing BLP reader and samples them through the model's first UV
  set in the OpenGL preview.
- Unresolved textures keep the previous deterministic hashed-colour fallback;
  wire mode stays untextured. The model header now shows `TEX resolved/total`.
  Verified on the real Kobold model: both `Kobold.blp` and `Textures\gutz.blp`
  decode for 7 geosets / 394 triangles.

### Fixed — BLP1 JPEG unit textures
- Real archived unit textures such as
  `units\Creeps\KoboldGeomancer\KoboldGeomancer.blp` split their JPEG across
  three regions: a shared SOI/DQT header, a Huffman-table gap ending in EOI,
  and a mip payload that begins at its own SOF after padding. The earlier
  stitch fed a standard decoder the first, blank CMYK image, so unit skins
  appeared white and the viewport looked like flat blue/green fallback.
- The decoder now truncates the header at the second SOI, uses the gap tables
  up to their first EOI, and skips the mip prefix before SOF. Older UI
  loading-screen BLPs (mip begins directly with the SOF body, all-zero gap)
  keep the original stitch. The measured YMCK→CMYK correction is unchanged;
  Kobold Geomancer now decodes as a purple/gold/pink unit texture.

### Fixed — textured preview GL upload
- `QOpenGLTexture.setData(QImage)` did not reliably allocate storage under
  PySide6, and name-based integer uniform writes left `uTextured` at 0. The
  preview now declares RGBA8 storage explicitly and sets `uTexture` /
  `uTextured` by location with `glUniform1i`. Kobold Geomancer now renders
  its real purple/gold texture instead of the hashed fallback palette.

### New — concatenated MDX model packs
- Some `War3.mpq` members (for example `T.mpq`) are concatenated `MDLX`
  blobs, not MPQ archives or single models. The preview now detects each
  member span and shows `1/N` with **◀ Model / Model ▶** navigation instead
  of treating the next `MDLX` tag as an oversized chunk.
- **Export FBX** converts only the selected pack member, names the output
  with the member number, and records that member in the JSON sidecar.
- Package API adds `model_spans()`, `pack_member()` and
  `extract_pack_member()`; invalid gaps, oversized chunks and out-of-range
  indices still raise `Mdx2FbxError` rather than guessing a boundary.

### Fixed
- `mdx2fbx` ASCII arrays now use FBX continuation lines (`a:` once, then
  unindented comma-terminated rows). Browser loaders such as three.js had
  kept only the final row and produced a tiny mesh; the full vertex/index
  arrays are now preserved.
- Texture/Video nodes now emit `FileName`, `Filename` and `RelativeFilename`
  external-reference fields and no fake `Content` payload. three.js no longer
  throws in `parseImage`; referenced BLP/PNG files stay external.
- Real-display single-click model preview could segfault because Qt GL
  buffers were uploaded without a current OpenGL context. Uploads now bind
  and release the context around the buffer work.
- The preview viewport could stay black even when `initializeGL()` ran.
  PySide6's `QOpenGLFunctions` wrapper exposes `gl*` methods but no `GL_*`
  constants, and its `glDrawElements` binding rejects portable pointer
  arguments, so shader setup/drawing aborted before any triangle was sent.
  The renderer now uses standard local GL constants, declares ES fragment
  precision, expands bounded indices into vertex arrays and draws with
  `glDrawArrays`. Verified visually with a real Footman and a MooMoo
  `model_022.mdx` selection.

### Fixed — JPEG BLP preview
- Clicking a JPEG-flavour BLP in an MPQ/map now shows the texture instead of
  a hex dump. `Blp.rgba()` decodes JPEG BLPs through Pillow with the measured
  Y↔C swap and tolerant reading for shipped mipmaps with a truncated EOI
  marker; the global Pillow truncated-image setting is restored afterwards.
- Texture decode failures now keep their `Could not render …` message visible
  instead of being overwritten by the Text/Hex renderer.

### Changed — preview loading and GUI performance
- Selecting a model paints a `Loading <name>…` page, then builds the bounded
  mesh on the next event tick. Stale selections are ignored by a load token.
- Immutable file-type detection, display names and categories are cached on
  each entry; Text/Hex buffers are built only when those pages are opened;
  decoded pixmaps and mesh buffers use small LRU caches keyed by data hash.

### Changed — README
- The GitHub landing page is now organised around status, install, quickstart,
  GUI workflow, the `mdx2fbx` contract and the Python API. Recent local fixes
  and their commit hashes are collected in one development snapshot table.

### Verified
- 174 tests pass, including both BLP JPEG layouts, textured model preview,
  default-hidden unresolved-texture geosets,
  bounded animation sampling and posed-buffer swapping, concatenated-pack
  extraction, preview-member selection, GUI navigation/export guards, a
  source guard pinning the PySide6-compatible GL calls, JPEG-BLP RGBA
  decoding, the loading page, decode-error visibility and preview-cache reuse.
- The shared `Tools/blp_texture.py` gate also passes: 5 tests.

### New — GUI redesign (inspector-first)
- **The verdict is the headline.** A summary strip shows `X / Y blocks
  recovered` with a progress bar, map metadata, the safety badge and the
  accent **Rebuild for WorldEdit** button. The seven-button toolbar is now
  just Open / Recent / Theme.
- **Filter chips with counts** (All, Scripts, Textures, Models, Sounds,
  Unnamed, Failed, Encrypted) replace the "show" combo. Types are detected
  from magic bytes, so protected maps with stripped names still classify;
  nameless entries display as `‹texture› block_0123.blp` and are
  selectable/extractable **by MPQ block number**.
- **Model-backed table.** `QTableView` + `QAbstractTableModel` +
  `QSortFilterProxyModel` replace the `QTableWidget` hide/show loop.
  Block/Packed/Flags/Src move to hidden-by-default Advanced columns with
  header-menu toggles and flag tooltips.
- **Preview header** with detected type, visible Find, Text/Hex switch,
  Copy and Save as. Find searches forward while typing.
- **Report and Safety are a bottom drawer**, not modal text dumps:
  sections, severity icons, click-to-jump-to-file. Both run automatically
  after a scan and reuse the in-memory entries, so a map is decrypted once.
- **Non-modal tasks.** A shared `TaskManager` runs scan, extract, rebuild,
  diff, batch and analysis concurrently; the status bar shows one progress
  row per job with cancel. Nothing disables the whole window.
- **Real diff.** Inline `SequenceMatcher` highlights, ▲/▼ change
  navigation, BLP sides rendered as images, colour-coded change summary.
  **Batch** is a persistent tab with a per-map results table.
- **Empty state** with a large drop zone, recent maps and a keyboard map;
  per-archive layout (splitter, chip, Advanced columns, drawer, preview
  mode, Find) is remembered via `QSettings`.
- `archive_view.py` split into `summary_strip`, `file_model`, `chips`,
  `preview_pane`, `folder_tree`, `analysis_drawer`; theme colours are now
  semantic tokens (`accent`, `success`, `warn`, `danger`, `muted`, …).
- `MainWindow` takes an injectable `settings`, so tests use throw-away
  INI files instead of touching the user's real preferences.

### New — object data
- **`w3xmpq objects`** decodes the map's object-data files — `war3map.w3u`
  (units), `.w3t` (items), `.w3a` (abilities), `.w3b` (destructables),
  `.w3d` (doodads), `.w3q` (upgrades), `.w3h` (buffs) — into readable
  records instead of opaque bytes.
- Field ids are translated to English using the game's own metadata:
  pass `--metadata <dir>` with `Units/` + `Doodads/` extracted from
  `War3x.mpq` and `aran` becomes *Cast Range*, `Ocl1` becomes *Damage per
  Target*. All 183 fields used by DotA 6.83d resolve.
- `--verify` reports object counts and whether the file parsed **completely**;
  `--id` selects one object, `--json` emits machine output.
- Correct handling of the format's main trap: the `level`/`column` pair is
  present for doodads, abilities and upgrades but **absent** for units,
  items, destructables and buffs. Assuming one layout desynchronises the
  stream without raising an error.
- New `core/slk.py` reads the SYLK-style `.slk` tables and
  `UI/WorldEditStrings.txt`, so field metadata and display strings are
  available to any other feature.

## 1.4.0 — 2026-10-26

**Many maps at once, a real diff, and a dark side.**

### New — tabs
- **Every archive opens in its own tab.** Compare a map with the one you
  are editing without losing your place, or drop five maps and get five
  tabs.
- `Ctrl+W` closes a tab, `Ctrl+Tab` / `Ctrl+Shift+Tab` cycle, and a
  middle-click closes — like a browser.
- Opening a path that is already open **focuses its tab** instead of
  scanning it twice.
- Each tab keeps its own entries, folder filter, search and preview;
  closing one tab never disturbs the others.
- Dropping several files on the window opens them all.
- An empty window now shows a welcome page instead of a dead toolbar.

### New — in-app diff
- Comparing two archives opens a **tab**, not a text dialog: a change
  table (status · name · both sizes · delta · both hashes), a name filter,
  a group selector (*differences only* / *changed* / *only in A* /
  *only in B* / *identical*) and the two versions of the selected file
  **side by side**.
- The panes **scroll to the first difference** and the header reports
  `+N −M lines`, so a 4 MB script opens on the line that changed.
- **Files are now paired by name.** An edited script is reported as
  *changed*, with both versions, instead of "one file added, one file
  removed". Unnamed blocks still match by content (SHA-256 multiset).
- `Tools → Compare current with…` starts from the archive you have open.

### New — dark theme
- `View → Dark theme` (`Ctrl+Shift+D`), remembered between sessions. The
  GUI runs on the Fusion style so the palette actually applies on Windows,
  with a hand-tuned dark palette, dark JASS colours, and table colours
  that follow the theme.
- Switching theme keeps the selected file and its preview.

### Changed
- `w3xmpq diff` prints the same grouping the GUI shows: identical ·
  changed · only in A · only in B.
- `core.diff.diff_archives()` gained `changed`, `only_a`, `only_b`,
  `same_named` and a `with_data` option. `added` / `removed` / `common`
  keep their content-based meaning, so existing callers are unaffected.

### Fixed
- The old diff dialog's "Changed" section was always empty — the core
  never produced changed pairs, only added/removed content.
- Switching theme rebuilt the file table, which fired a selection change
  and threw the preview back to the first file.

### Verified
- 95 tests (was 76): tab independence, closing a tab mid-scan, theme
  round-trip, diff grouping, filter, side-by-side panes and
  scroll-to-difference, plus the name-aware core diff.

## 1.3.0 — 2026-10-26

**Textures, decoded. Scripts, coloured.**

### New — BLP texture decoding
- **`.blp` files are now decoded and rendered inline in the GUI** — click a texture and see the picture, not a hex dump.
- New `w3xmpq.core.blp` module: a pure-Python reader for all three Warcraft III texture families —
  - **BLP1 classic** (uncompressed BGRA and 8-bit palettised, bottom-up rows)
  - **BLP2 classic** (uncompressed and **DXT1 / DXT3 / DXT5**, including explicit and interpolated alpha)
  - **BLP1 with a JPEG inside** — the format every texture since WC3 1.22 uses
- **The split JPEG frame header is reassembled.** Blizzard stores the `FF C0` marker at the end of the shared header block and the frame length/body at the start of every mipmap, so no standard decoder can read the file as-is. `w3xmpq` stitches the halves back together and hands out a valid JPEG stream.
- New CLI command: `w3xmpq blp texture.blp -o out.png` (or `-o out.jpg`, which needs no extra dependency; `--level N` picks a mipmap level).
- New `docs/blp-format.md` — the full format write-up, including why these files are CMYK JPEGs that most libraries reject.

### New — script preview
- **JASS syntax highlighting** in the preview pane: keywords, native functions, numbers, strings, comments and `#preprocessor` lines.

### Changed
- The scanner now recognises `BLP1`/`BLP2` magic bytes and names unnamed texture blocks `texture_NNN.blp`, so textures stay identifiable in maps whose file names were destroyed.
- The preview pane is now a stacked view: text/hex on one page, image on the other.

### Stability
- 76 tests (was 57): BLP decoding for every format family, the JPEG reassembly, DXT colour and alpha tables, the CLI conversion, the image preview and the JASS classifier.

## 1.2.0 — 2026-10-25

**Preview power and a session that remembers you.**

### New
- **Find in file** (Ctrl+Shift+F) — search inside the previewed file, with
  match feedback and < > navigation; Escape closes the bar.
- **"Show" filter** next to the filter box: all files / named only /
  unnamed only / failed only / encrypted only.
- **Save preview as…** (Ctrl+S) — save the selected file without
  extracting the whole archive.
- **Export file table…** — write the recovered table to CSV or JSON
  (includes the SHA-256 and the recovery source per file).
- **Open containing folder** — jump to the map in Explorer/Finder.
- **Open recent** — the last 10 archives, remembered between sessions.
- **Session memory** — window geometry, splitter layout and the filter
  mode are restored on the next start; the last used extract folder is
  offered as the default.

### Fixed
- **Crash on closing windows** — the scan worker (a QThread) was released
  from inside its own result handler, destroying the thread while
  `run()` was still on the stack. Workers are now released only after the
  thread has really finished.
- Keyboard shortcuts are kept alive explicitly instead of relying on
  garbage collection, which could tear down a live shortcut.

### Verified
- 57 tests; the GUI suite now runs three times in a row without a crash.

## 1.1.0 — 2026-10-25

**Browsing core: the table behaves like a real file manager.**

### New
- **Multi-select** — ctrl/shift-click to pick several files, so
  "Extract selected…" can now save a whole group at once.
- **Live filter box** (Ctrl+F) above the file table: type to narrow
  1297 blocks down to the ones you care about. Combines with the folder
  tree.
- **Sortable columns** — click any header (size, name, block, flags…).
  Rows stay bound to their data while sorting, so selection and
  extraction never drift.
- **"Src" column** — shows *how* each file was recovered:
  `listfile` (name from the archive's own listfile), `known` (built-in
  WC3 name list), `external` (your `--listfile`), `guess` (content magic),
  `unknown` — plus the key method: `crack` (recovered from the sector
  offset table), `named` (named-key fallback), `plain` (not encrypted).
  The same data is now in `w3xmpq list --json` and the CLI table.
- **Scan progress + Cancel** — a progress bar counts blocks while a big
  map is being cracked, and the scan can be aborted.

### Fixed
- Row filters now follow the sort order (previously the folder filter
  compared the wrong rows once the table was sorted).

### Verified
- Real maps unchanged: DotA 1297/1297, MooMoo 557/559, campaign 17/17.
  Source breakdown on DotA: 1285 files recovered by cracking the key,
  11 named from the built-in list.
- 53 tests.

## 1.0.3 — 2026-10-25

**Screenshots on the repo page + a tighter window.**

- README now shows the GUI (all-files view and folder-tree view) so the
  repo page shows what the tool actually looks like.
- The map banner is capped at two lines, giving the file table and
  preview pane the remaining height.
- New `tools/screenshot_gui.py` renders the screenshots offscreen
  (registering a system font explicitly, since the offscreen platform
  does not load fonts by default).

## 1.0.2 — 2026-10-25

**Folder tree view + real names from the archive's own listfile.**

### New
- **Folder tree pane** in the GUI (7-zip layout): folders recovered from
  file paths are shown on the left; selecting one filters the file table
  to that folder (and its subfolders). Top-level `(all files)` shows
  everything.
- **Internal `(listfile)` is now used** when present: the scanner reads
  the archive's own listfile and probes those names, so files that
  neither the built-in name list nor content guessing can identify are
  shown under their real names instead of `block_NNN`. Applies to the
  CLI too (`extract`, `list`, `diff`).

### Fixed
- **Crash on non-ASCII names** — the MPQ hash now uses the low byte of
  each character (as Storm does) instead of indexing past the encryption
  table. DotA's listfile contains such names, so listing its files
  previously raised `KeyError`.

### Verified
- No regression on the real maps: DotA v6.83dAI PMV 1297/1297 blocks,
  MooMoo v3.19b Generation X 557/559 (2 are ENCRYPTED+FIX_KEY traps by
  design), campaign maps 17/17 with real names.
- 50 tests.

## 1.0.1 — 2026-10-25

**Zip-style browsing in the GUI.**

- **Right-click menu** on the file table: Preview · Extract selected… · Copy name.
- **Extract selected…** (Ctrl+Shift+E, also on the toolbar) — save just the
  files you highlighted, like pulling single files out of a zip.
- The **first recovered file is auto-selected** after opening, so the
  preview pane shows content immediately.
- Double-clicking a row focuses the preview and reports its type (text/hex).
- Friendlier empty state explaining the browse-like-a-zip workflow.
- Core: extraction manifests now mark written entries (`extracted: true`),
  so selective extractions report accurate counts.

## 1.0.0 — 2026-10-25

**The GUI release.** w3xmpq now has a professional windowed interface and
is production-stable.

### New — GUI (`w3xmpq-gui`)
- PySide6/Qt window: drag & drop archives, file table (name / size /
  packed / flags / status), preview pane (text for scripts, hex dump for
  binary), map banner (name, author, tileset, recovery count).
- All tools available in dialogs: deprotection report, safety scan,
  WorldEdit-ready `rebuild`, two-archive diff, folder batch extraction.
- Everything heavy runs on background threads — the UI never freezes.
- Ships as standalone binaries (`w3xmpq-gui.exe` / `-linux` / `-macos`)
  alongside the CLI ones, smoke-tested headless in CI.
- CLI: `w3xmpq gui [archive]` launches the same interface (needs
  `pip install PySide6`).

### Changed
- Release workflow builds and smoke-tests **six** binaries per tag
  (CLI + GUI × Windows/Linux/macOS).
- `w3xmpq.__version__` single-sourced from package metadata.

### Stability
- 48 tests (was 46), including offscreen GUI smoke tests (open → scan →
  table/preview, background extraction).

## 0.3.0 — 2026-10-25

**Round-trip release: w3xmpq can now write archives, not just read them.**

- **`rebuild` command (beta)** — turns a protected map back into a
  standard, WorldEdit-openable archive: strips decoys, resolves the real
  script (prefers `Scripts\war3map.j` over the anti-tamper stub),
  injects minimal `wtg/wct/imp` stubs and a true `(listfile)`.
  One-way and read-only on the original.
- **`--listfile` import** — supply candidate file names (list or text
  file) when an archive has no internal `(listfile)`.
- **PKWARE DCL "explode" codec (beta)** — first step toward full legacy
  compression support (Diablo/StarCraft archives); validated on synthetic
  streams and length-guarded. Real-archive fuzzing on the roadmap.
- **`build_mpq()` library API** — create standard MPQ v0 archives
  programmatically (powers the synthetic test fixtures and `rebuild`).
- Version single-sourced from package metadata (`w3xmpq.__version__`).
- New docs: `docs/library-api.md`.
- 46 tests (was 41).

## 0.2.0 — 2026-10-25

**Analysis layer release.**

- **`report` command** — deprotection report: script-relocation detection,
  anti-tamper stub detection, missing authoring files, decoy listfiles,
  plain-English verdict + unknown-block analyzer (entropy + magic sniffing).
- **`scan` command** — map safety scan: JASS statistics and severity-ranked
  suspicious patterns (Preload file I/O, mass ExecuteFunc, player probing).
  Evidence for review — deliberately no numeric risk score.
- **`.w3x` header parsing** — map name, author, description, tileset and
  size shown as a banner on `extract`.
- Fixed a P0-era bug: the decoy `(listfile)` in protected maps was silently
  truncated by one byte (mask-byte misinterpretation on IMPLODE-flagged
  blocks); sector decoding is now flag-aware with expected-length checks.
- SECTOR_CRC no longer decoded as a data sector; SPARSE compression
  supported; named-key fallback for encrypted single-unit files.
- Archive file handles closed after extraction.

## 0.1.3 — 2026-10-25

- Friendly no-arguments screen: double-clicking `w3xmpq.exe` now shows a
  usage guide and waits for Enter instead of flashing away.

## 0.1.2 — 2026-10-25

- **Working standalone binaries** (first release with functioning .exe).
- Fixed PyInstaller packaging: relative-import crash in the frozen exe.
- Release workflow now smoke-tests built binaries before publishing.

## 0.1.1 — 2026-10-25

- Attempted binary fix (superseded by 0.1.2).

## 0.1.0 — 2026-10-25

- Initial release: MPQ/WC3 map engine, key-recovery crack, CLI
  (`open`/`list`/`extract`/`diff`/`batch`), 41 tests. Standalone binaries
  in this release were broken — use 0.1.2+.
