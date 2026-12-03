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
| Version | `1.5.0` plus post-release local fixes |
| Test gate | **161 passed / 0 failed** in 240.45 s |
| CLI dependencies | none |
| Optional | `PySide6` for the GUI, `Pillow` for JPEG BLP pixels and PNG output |
| Publishing | local commits only in this working session |

![w3xmpq GUI — all files](docs/images/gui_all_files.png)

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

---

## GUI

```bash
w3xmpq gui map.w3x
```

The GUI opens each archive in its own tab and keeps scan, extraction, rebuild,
diff and batch work on background threads.

- **Inspector layout** — folder tree, file table and preview pane.
- **Tabs** — one archive per tab; `Ctrl+W` closes, `Ctrl+Tab` cycles.
- **Live filter** — `Ctrl+F` narrows 1000+ recovered blocks; chips filter by
  scripts, textures, models, sounds, unnamed, failed and encrypted files.
- **Advanced columns** — block, packed size, flags and source are available
  from the header menu; flag meanings appear in tooltips.
- **Recovery provenance** — the `Src` column shows how each name and key was
  recovered: `listfile`, `known`, `guess`, `crack`, `named` or `plain`.
- **Preview** — text and JASS highlighting, hex, decoded images and static 3D
  models.
- **Find in file** — `Ctrl+Shift+F` searches forward inside large scripts.
- **In-app diff** — pairs files by name and shows both sides at the first
  difference.
- **Dark theme** — `Ctrl+Shift+D`; layout and theme are remembered.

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
orbitable rest-pose mesh. Use left-drag to orbit, wheel to zoom, right-drag to
pan, plus wireframe, reset-view and **Export FBX** buttons. No temporary FBX is
created just to preview a model.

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

`1.5.0` was prepared locally as `6e037bb` with tag `v1.5.0`. The local branch
then gained four post-release tooling fixes, all committed locally and not
pushed by this session:

| Commit | Change |
|---|---|
| `a1e0e80` | bind the Qt GL context before model-preview buffer uploads |
| `343eabb` | detect concatenated `MDLX` packs and export the selected member |
| `1e044d7` | fix the black PySide6 preview viewport |
| `27e26e9` | fix JPEG BLP preview, add model loading page and cache hot paths |

Current focused suite: **161 passed / 0 failed**. The GUI regressions cover
pack navigation, deferred loading, decode-error visibility, preview-cache
reuse and PySide6-compatible GL calls. Changelog details live in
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
