# Release notes

## v1.6.0 — 2026-12-15

This release builds on `v1.5.0` with a reworked GUI, real model textures and
animation preview, and layered source resolution with reusable profiles.
Standalone binaries are attached to the GitHub release; source installs
continue to work with `pip install .`.

- Model preview now renders real BLP pixels, lists named MDX sequences with
  Play/Pause, a frame scrubber and a bone overlay, and hides effect quads by
  default through **Hide FX**. Animation sampling is bounded and preview-only;
  FBX export still writes raw geosets.
- The GUI was reworked in seven steps: theme tokens and QSS, structured
  findings cards, a split preview router with background loading, a compact
  archive action row and multi-select panel, a live batch tab, inline open
  errors plus Quick open (`Ctrl+P`), and a final acceptance gate.
- Compatibility is preserved: older preview/summary widget names still work,
  `layout_state()` writes schema v2 but restores v1 settings, and existing
  shortcuts and menus are unchanged.
- `w3xmpq resolve MEMBER --source PATH ...` reads one logical WC3 path through
  an ordered stack of MPQ archives and folders. It reports source/size/SHA-256
  provenance, supports `--all`, `--out` and `--json`, and returns a clean
  partial result when the member is absent.
- Reusable source profiles were added: `sources.json` can be a plain JSON list
  or a `w3xmpq-source-profile-v1` object, paths are profile-relative, and
  explicit `--source` entries are appended after the profile stack.

Validation: full separate `w3xmpq` suite **223 passed / 0 failed** in 419.62 s.
The layered resolver/profile layer adds 13 focused guards. Nested commits run
from `b50d36f` onward; phase details are in [CHANGELOG.md](../CHANGELOG.md).
No screenshot parity with Warcraft III is claimed.

## v1.5.0 — 2026-11-27

### Added

- `w3xmpq mdx2fbx SOURCE [MEMBER] -o OUT.fbx --json` exports bounded static
  Warcraft III MDX geometry as ASCII FBX 7.4. It accepts a loose `.mdx` file
  or a hash-probed MPQ member, resolves bare model stems to `.mdx`, supports
  texture-path remapping and writes a deterministic JSON sidecar with counts,
  hashes, limits and explicit `unresolved[]` data.
- Package API: `w3xmpq.convert_mdx_to_fbx` and `w3xmpq.Mdx2FbxError`.
- GUI: a single click on an `MDLX`/`.mdx` row opens a rest-pose 3D preview.
  The viewport supports left-drag orbit, wheel zoom, right-drag pan,
  wireframe, camera reset and an explicit **Export FBX** button. Previewing
  a model never writes a temporary FBX.
- `core.names.guess_name()` now names `MDLX` blocks `model_NNN.mdx`, so
  unnamed archive blocks are recognizable in the file table.

### Changed

- CI Linux runner is pinned to `ubuntu-24.04` because Python 3.9 has no x64
  build for Ubuntu 26.04. `actions/checkout` and `actions/setup-python` are
  upgraded to `v7` (Node 24).
- README and library API documentation cover the FBX exporter and 3D preview.

### Scope and limits

The exporter and preview are deliberately static and bounded: rest-pose
vertices, normals, first UV set and texture path references are exported.
Animation, skinning, texture pixels, shader semantics, particles, lights and
ribbons are reported in `unresolved[]`, not guessed. No screenshot parity with
Warcraft III is claimed.

### Validation

Separate `w3xmpq` suite: **151 passed / 0 failed**, 1 Pillow-only skip with
PySide6 installed. Real `Units\Human\Footman\Footman.mdx` from `War3.mpq`
exports and previews as 5 geosets / 582 vertices / 372 triangles.
