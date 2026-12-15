# w3xmpq

> Open any MPQ. Recover a protected Warcraft III map. Preview textures and
> models. Export bounded static geometry for engines and agents.

**w3xmpq** is a pure-Python MPQ/W3X inspector with a PySide6 GUI. It needs no
listfile and no encryption keys: file keys are recovered from the sector table
itself. It lists, extracts, reports, scans, diffs and batch-processes archives,
and can export static MDX geometry to ASCII FBX with a deterministic JSON
sidecar.

| Snapshot | State |
|---|---|
| Version | `1.6.0` — GUI rework, real BLP/model preview, layered resolve + source profiles |
| Test gate | **223 passed / 0 failed** in 419.62 s after layered resolve + profiles |
| CLI dependencies | none |
| Optional | `PySide6` for the GUI, `Pillow` for JPEG BLP pixels and PNG output |
| Publishing | tagged as `v1.6.0`; GitHub release carries standalone binaries |

![w3xmpq GUI — all files](docs/images/gui_all_files.png)

The screenshots below show the pre-rework inspector; the current GUI keeps the
same workflows but uses the compact action row, findings cards and preview
router described in the [GUI](#gui) section.

---

## Why w3xmpq

Most MPQ tools need a listfile and fail on encrypted files. w3xmpq derives the
key from known plaintext in the MPQ sector offset table, then verifies the
whole table before accepting a candidate. No listfile, no filenames, no brute
force.

| Real protected map | Files recovered | Key failures |
|---|---:|---:|
| DotA v6.83dAI PMV 1.42 EN | **1297 / 1297** | 0 |
| MooMoo v3.19b Generation X | **557 / 559** | 0 (2 unreadable-by-design blocks) |

Example report:

```text
$ w3xmpq report "DotA v6.83dAI PMV 1.42 EN.w3x"

Deprotection report — DotA v6.83dAI PMV 1.42 EN.w3x
files: 1297 recovered, 0 failed

[!] Script moved to fallback path (high)
    Scripts\war3map.j -> war3map_script.j (4,164,351 bytes)
[!] Authoring files missing (editor-hostile) (high)
    war3map.wtg, war3map.wct, war3map.imp, war3map.w3t, ...
[*] Decoy (listfile) (warning)
    The (listfile) is binary junk (43% printable).

Verdict: Script recovered, but World Editor would refuse this map.
The extracted war3map_script.j is a ready replacement for the canonical name.
```

Who uses it:

- **Map authors** — recover your own locked or lost source.
- **Players and archivists** — inspect models, textures, music and scripts.
- **Modders** — extract named files into typed folders.
- **Reviewers** — scan JASS patterns before hosting a map.
- **Asset-pipeline agents** — convert static MDX geometry to FBX with a
  machine-readable report.
- **Developers** — use a stable pure-Python MPQ engine from another program.

---

## Install

```bash
pip install .
```

Requires Python 3.9+. The CLI has zero dependencies. The GUI needs
`pip install PySide6`; decoding JPEG-flavour BLP pixels or writing PNG from the
CLI needs `pip install Pillow`. Prebuilt CLI and GUI binaries are listed on the
[releases page](https://github.com/kissanima/w3xmpq/releases).

For development:

```bash
pip install -e .
python -m pytest tests -q
```

The test suite builds synthetic encrypted MPQ fixtures from scratch; no
copyrighted game data is committed.

---

## Quickstart

```bash
w3xmpq open   map.w3x                    # archive information
w3xmpq resolve Scripts\common.j --source map.w3x --source War3.mpq
                                           # layered lookup with provenance
w3xmpq list   map.w3x                    # recovered file table
w3xmpq extract map.w3x -o out/           # extract everything
w3xmpq extract map.w3x -f "war3map"      # selective extraction
w3xmpq report map.w3x                    # deprotection report
w3xmpq scan   map.w3x                    # map safety scan
w3xmpq diff   old.w3x new.w3x            # version comparison
w3xmpq batch  ./maps/ -o out/            # bulk processing
w3xmpq rebuild map.w3x -o fixed.w3x      # WorldEdit-ready copy
w3xmpq blp    texture.blp -o out.png     # BLP with YMCK correction
w3xmpq objects war3map.w3a               # object-data overrides
w3xmpq mdx2fbx Footman.mdx -o Footman.fbx --json
```

All commands accept `--json` where applicable. Exit codes are `0` ok, `1`
partial and `2` fatal. The full command contract is in
[library-api.md](docs/library-api.md).

### Layered resolution

Warcraft III reads one logical path through a stack of sources: the map first,
then base MPQs and folders. `resolve` repeats that lookup for inspection:

```bash
w3xmpq resolve "Units\Human\Footman\Footman.mdx" \
  --source map.w3x --source War3.mpq --source War3x.mpq --json

# Show every hit and write the winning bytes to disk.
w3xmpq resolve Scripts\common.j --source map.w3x --source War3.mpq \
  --all -o common.j

# Reuse a stack from a JSON profile (relative paths are profile-relative).
w3xmpq resolve Scripts\common.j --profile sources.json
```

Each hit records `source_index`, `source`, `kind` (`archive` or `folder`),
`member`, `size` and `sha256`. The first hit wins unless `--all` is given.
Missing files return exit code `1` and an empty `hits` list rather than a
guessed result. This is a clean-room implementation of the layered-data-source
pattern studied in W3AndroidEngine and upstream Warsmash; no code from those
AGPL projects is used.

A profile is either a plain JSON list or
`{"schema": "w3xmpq-source-profile-v1", "sources": [...]}`. With `--profile`,
explicit `--source` values are appended after the profile stack, so the profile
keeps priority.

The Python API is:

```python
from w3xmpq.core.layered import load_profile, resolve_member

report = resolve_member("Scripts\\common.j", ["map.w3x", "War3.mpq"])
profile = load_profile("sources.json")
report = resolve_member("Scripts\\common.j", profile["sources"])
```

---

## GUI

```bash
w3xmpq gui map.w3x
```

The GUI opens each archive in its own tab and keeps scan, extraction, rebuild,
diff, batch and preview work on background threads.

- **Inspector layout** — one compact action row with Extract ▾, Analyze ▾ and
  a Findings badge; a toggleable, counted folder tree; a vertical splitter
  between the tree and the findings drawer. Flat maps hide the tree.
- **Tabs** — one archive per tab; `Ctrl+W` closes, `Ctrl+Tab` cycles. Open
  failures show an inline retry page instead of a modal dialog.
- **Quick open** — `Ctrl+P` fuzzy-searches the current archive and jumps to a
  file without leaving the keyboard.
- **Live filter** — `Ctrl+F` narrows 1000+ recovered blocks; chips filter by
  scripts, textures, models, sounds, unnamed, failed and encrypted files.
- **Advanced columns** — block, packed size, flags and source are available
  from the header menu; flag meanings appear in tooltips. The Name column
  paints type badges and a warning glyph on failed blocks, while Status stays
  blank for recovered rows.
- **Recovery provenance** — the `Src` column shows how each name and key was
  recovered: `listfile`, `known`, `guess`, `crack`, `named` or `plain`.
- **Preview** — a compact router over text/JASS, hex, decoded textures and an
  animated 3D model view. Multi-selection shows a bounded extract panel.
- **Findings drawer** — structured Report and Safety cards with severity
  chips, collapsible detail and clickable file/block references; completed
  jobs live in a TaskBar details popover.
- **Batch tab** — folder drop, live per-map rows, a progress bar, numeric
  sorting, Open output folder and Copy results as CSV.
- **Find in file** — `Ctrl+Shift+F` searches forward inside large scripts.
- **In-app diff** — pairs files by name and shows both sides at the first
  difference.
- **Themes** — `Ctrl+Shift+D` toggles light/dark; all colours come from theme
  tokens, including the 3D viewport. Layout state is v2 and still restores
  older v1 settings.

### Texture preview

`.blp` files render inline, including JPEG-flavour textures from Warcraft III
1.22+. JPEG BLPs are decoded through the same Y↔C-corrected RGBA path as PNG
export, with tolerant handling of shipped mipmaps that truncate the EOI
marker. A decode failure stays visible instead of being replaced by a hex
dump.

<details>
<summary>Texture preview screenshot</summary>

![w3xmpq GUI — texture preview](docs/images/gui_texture.png)

</details>

### Static model preview

A single click on an `MDLX`/`.mdx` row shows a loading page, then opens an
orbitable mesh. Use left-drag to orbit, wheel to zoom, right-drag to pan, with
wireframe, reset-view and **Export FBX** in a floating toolbar over the
viewport. No temporary FBX is created just to preview a model.

Named animation sequences appear in a strip below the viewport with
Play/Pause, a frame scrubber and a **Bones** overlay, so bone placement can be
checked before export. Work stays responsive: mesh building, texture decoding
and animation sampling run on background tasks with stale-result guards.

**Hide FX** is on by default. It suppresses geosets whose texture cannot be
decoded and small team-colour/blend quads that act as impact, trail, glow or
billboard effects in Warcraft III. The header reports `HIDDEN N`; uncheck Hide
FX to inspect the raw geometry. This affects only the preview — FBX export
still writes the raw geosets.

Some Warcraft III members named `A.mpq` … `Z.mpq` are not MPQ archives: they
are concatenated `MDLX` blobs. `T.mpq` in `War3.mpq` contains 239 models. The
GUI shows `1/N` with **◀ Model / Model ▶** navigation and exports only the
selected member.

<details>
<summary>GUI screenshots</summary>

Tree view and hex preview:

![w3xmpq GUI — folder tree](docs/images/gui_tree.png)

JASS highlighting:

![w3xmpq GUI — JASS highlighting](docs/images/gui_script.png)

Tabs:

![w3xmpq GUI — tabs](docs/images/gui_tabs.png)

In-app diff:

![w3xmpq GUI — archive diff](docs/images/gui_diff.png)

Dark theme:

![w3xmpq GUI — dark theme](docs/images/gui_dark.png)

</details>

---

## MDX → FBX for Unity and agents

`mdx2fbx` exports **rest-pose geometry only**: vertices, normals, the first UV
set, texture path references and per-geoset materials. It writes ASCII FBX 7.4,
which Unity's native importer accepts without extra packages. Array rows and
external texture references also parse in browser loaders such as three.js;
BLP/PNG pixels are not embedded. Every run writes a `<out>.fbx.json` sidecar
unless `--no-sidecar` is given.

```bash
# Loose file
w3xmpq mdx2fbx Footman.mdx -o Footman.fbx --json

# Directly from an archive; bare stems resolve to .mdx
w3xmpq mdx2fbx War3.mpq "Units\Human\Footman\Footman.mdx" -o Footman.fbx --json

# Remap BLP references to already-exported PNG files
w3xmpq mdx2fbx Footman.mdx -o Footman.fbx --texture-map textures.json --json
```

| Sidecar field | Meaning |
|---|---|
| `input` | `file` or `archive-member`, with the archive/member actually used |
| `source_sha256`, `output.fbx_sha256` | deterministic hashes for caching and verification |
| `model` | geoset, vertex and triangle counts, bounds, material and texture counts |
| `geosets` | per-geoset counts, material id, UV sets and texture slots |
| `texture_map` | normalized path mapping used for this run |
| `limits`, `truncated`, `unresolved` | exactly what was bounded or left out |

Defaults are deliberately bounded: 50,000 vertices, 150,000 indices and 128
geosets, all overridable. Exceeding a limit truncates and sets
`truncated: true`; it never guesses missing geometry. Animation, skin weights,
material/texture animation, shader semantics, emitters and texture pixels stay
in `unresolved[]`. Export BLPs with `w3xmpq blp` and use `--texture-map` when a
real material is needed. No screenshot parity with Warcraft III is claimed.

The CLI expects **one MDX model per input**. For concatenated packs, select a
member in the GUI or use the package API.

---

## Python API

```python
from w3xmpq import convert_mdx_to_fbx, Mdx2FbxError
from w3xmpq.core.blp import open_blp
from w3xmpq.core.mdx2fbx import model_spans, pack_member

blp = open_blp(data)
width, height, rgba = blp.rgba(0)   # classic or JPEG BLP, YMCK corrected
jpeg = blp.jpeg_bytes(0)            # dependency-free JPEG stream

spans = model_spans(pack_data)      # e.g. all 239 models in War3.mpq's T.mpq
blob, count, start, end = pack_member(pack_data, index=0)
```

The GUI adapter uses the same extractor:

```python
from w3xmpq.gui.model_preview_data import build_preview_mesh

mesh = build_preview_mesh(mdx_data, model_index=0)
```

Core parsing and classic BLP decoding are pure Python. Pillow is only used for
JPEG-flavour pixel decoding and PNG output. See
[library-api.md](docs/library-api.md) for the full surface.

---

## How the crack works

See [how-it-works.md](docs/how-it-works.md) for the full math. In short:

1. Every encrypted MPQ file starts with its sector offset table, whose first
   DWORD is always `4 * (sectors + 1)` — known plaintext.
2. The MPQ cipher's first output word is
   `ct0 ^ p0 = key + 0xEEEEEEEE + T[0x400 + (key & 0xFF)]`, so enumerating the
   256 table indexes yields self-consistent key candidates.
3. Each candidate is verified by decrypting the whole table and checking that
   it is monotonic, starts at `4 * (sectors + 1)` and ends at the archived
   size.

Recognized protection tricks are described in
[deprotection-patterns.md](docs/deprotection-patterns.md). The report explains
what each pattern means instead of returning only a pass/fail verdict.

---

## Development snapshot

`v1.6.0` is tagged from the current `main` branch and includes the work that
followed `v1.5.0`:

| Commit | Change |
|---|---|
| `a1e0e80` | bind the Qt GL context before model-preview buffer uploads |
| `343eabb` | detect concatenated `MDLX` packs and export the selected member |
| `1e044d7` | fix the black PySide6 preview viewport |
| `27e26e9` | fix JPEG BLP preview, add model loading page and cache hot paths |
| `b50d36f` | render real BLP pixels in the model preview |
| `3c483d5` | add bounded MDX animation preview with bone overlay |
| `7bb6375` | move animation controls below the model viewport |
| `b4e0c0c` | hide unresolved-texture geosets by default |
| `b451b1c` | hide small effect quads with resolved textures |
| `a582ce5` | GUI theme foundation |
| `a155a87` | findings drawer rework |
| `fe97d00` | split preview pane and background model loading |
| `bfb7bde` | archive view layout |
| `0e1c3a5` | batch tab rework |
| `69b088f` | main-window error page and Quick open |
| `7775459` | final gate tests for the GUI rework |
| `a7f6cbd` | refresh repo page and release notes |
| `9287978` | layered path resolution with provenance |
| `595f99f` | fix duplicated archive file names |
| `f77a24b` | reusable source profiles for layered resolve |

Full suite for this snapshot: **223 passed / 0 failed** in 419.62 s. The GUI
gates cover v1→v2 layout restore, 900×600 primary-action reachability, both
themes (including the 3D viewport background), no hardcoded colours outside
`theme.py`, and a preview header within 360 px. Changelog details live in
[CHANGELOG.md](CHANGELOG.md).

---

## Docs

- [release-notes.md](docs/release-notes.md) — version history and release scope
- [how-it-works.md](docs/how-it-works.md) — key-recovery math
- [deprotection-patterns.md](docs/deprotection-patterns.md) — protection patterns
- [blp-format.md](docs/blp-format.md) — BLP families and the split JPEG frame header
- [library-api.md](docs/library-api.md) — Python API and CLI contract

---

## Ethics

w3xmpq exists for recovering **your own** locked maps, format study, modding
and game preservation. Do not use it to steal other people's work. The safety
scan provides evidence for review, not a verdict.

## Credits

- [mpyq](https://github.com/alanstevens/mpyq) (MIT, © Aku Kotkavuo) — the MPQ
  reading core is vendored and adapted in `src/w3xmpq/core/mpq.py`.
- StormLib documentation — MPQ format constants.
- Ladik's MPQ Editor — inspiration, and the tool that *can't* do this.
- The WC3 modding community (Hive Workshop) — for keeping the format alive.

## License

MIT — see [LICENSE](LICENSE).
