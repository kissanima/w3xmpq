#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preview-ready buffers for Warcraft III models.

This module is deliberately Qt-free. It turns a bounded geometry plan from
``core.mdx2fbx.extract`` into flat arrays that a GL widget can upload, and it
can swap in one posed frame from ``core.mdx_animation.sample_animation``. It is
a presentation adapter only: no archive writes, no FBX temp file and no claim
that the preview resolves effects or has screenshot parity with Warcraft III.
Geosets whose texture reference cannot be decoded can be hidden so effect-only
quads do not appear as solid planes.
"""

import hashlib
import math
import os

from ..core.blp import BlpError, open_blp
from ..core.extract import open_archive
from ..core.mdx2fbx import (DEFAULT_MAX_GEOSETS, DEFAULT_MAX_INDICES,
                            DEFAULT_MAX_VERTICES, Mdx2FbxError, extract,
                            extract_pack_member)
from ..core.sectors import extract_block

SCHEMA = "w3xmpq-model-preview-v1"

FALLBACK_PALETTE = (
    (0.78, 0.55, 0.38, 1.0),
    (0.36, 0.68, 0.78, 1.0),
    (0.58, 0.70, 0.42, 1.0),
    (0.72, 0.48, 0.70, 1.0),
    (0.76, 0.68, 0.39, 1.0),
    (0.45, 0.56, 0.82, 1.0),
)


def _stable_colour(seed):
    """Deterministic mid-bright colour from an MDX texture path."""
    digest = hashlib.sha256(str(seed or "").encode("utf-8", "replace")).digest()
    return tuple(0.35 + 0.65 * (digest[i] / 255.0) for i in range(3)) + (1.0,)


def _slot_colour(slots, geoset_index):
    """Pick one deterministic preview colour for a geoset.

    Team-colour replaceables get a fixed blue so they remain recognizable
    without pretending to resolve the game's team-colour texture.
    """
    if not slots:
        return FALLBACK_PALETTE[geoset_index % len(FALLBACK_PALETTE)]
    for slot in slots:
        if slot.get("team_colour"):
            return (0.28, 0.62, 0.86, 1.0)
    for slot in slots:
        path = slot.get("texture") or ""
        if path:
            colour = list(_stable_colour(path))
            try:
                colour[3] = max(0.15, min(1.0, float(slot.get("alpha", 1.0))))
            except (TypeError, ValueError):
                colour[3] = 1.0
            return tuple(colour)
    return FALLBACK_PALETTE[geoset_index % len(FALLBACK_PALETTE)]


def _slot_texture(slots):
    """First non-team-colour texture path in a geoset's material slots."""
    for slot in slots or ():
        if slot.get("team_colour") or slot.get("replaceable_id"):
            continue
        path = str(slot.get("texture") or "").strip()
        if path:
            return path
    return ""


def preview_archive_paths(current=None):
    """Archives to search for model textures, current one first."""
    paths = []
    seen = set()

    def add(path):
        if not path:
            return
        full = os.path.abspath(str(path))
        key = os.path.normcase(full)
        if key not in seen and os.path.isfile(full):
            seen.add(key)
            paths.append(full)

    add(current)
    root = os.path.abspath(os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "..", ".."))
    for name in ("War3.mpq", "War3x.mpq"):
        add(os.path.join(root, name))
        add(os.path.join(os.getcwd(), name))
    return paths


def _read_archive_file(archive_path, name):
    """Read one named MPQ member with direct hash probing."""
    archive = open_archive(archive_path)
    try:
        candidates = []
        for candidate in (name, name.replace("/", "\\"),
                          name.replace("\\", "/")):
            if candidate and candidate not in candidates:
                candidates.append(candidate)
        for candidate in candidates:
            try:
                entry = archive.get_hash_table_entry(candidate)
                if entry is None:
                    continue
                block = archive.block_table[entry.block_table_index]
                if not (block.flags & 0x80000000) or not block.archived_size:
                    continue
                raw = archive.read_block_data(block)
                data = extract_block(archive, block, raw,
                                     name=candidate, info={})
                if data:
                    return data
            except Exception:
                continue
        return None
    finally:
        try:
            archive.file.close()
        except Exception:
            pass


def load_preview_texture(name, archives):
    """Return a decoded texture dict for one BLP path, or ``None``."""
    name = str(name or "").strip()
    if not name:
        return None
    for archive in archives or ():
        data = _read_archive_file(archive, name)
        if not data:
            continue
        try:
            width, height, rgba = open_blp(data).rgba(0)
        except (BlpError, ValueError, OSError, ImportError):
            continue
        return {"width": width, "height": height, "rgba": rgba,
                "source": archive}
    return None


def build_preview_mesh(data, model_index=0,
                       max_vertices=DEFAULT_MAX_VERTICES,
                       max_indices=DEFAULT_MAX_INDICES,
                       max_geosets=DEFAULT_MAX_GEOSETS):
    """Build flat preview buffers from raw MDX ``data``.

    A concatenated model pack is detected when a single-model parse fails;
    ``model_index`` selects one member and the returned plan carries
    ``pack_count`` / ``pack_index``. Returns a JSON-safe dict with
    ``positions`` (xyz), ``normals`` (xyz), ``colors`` (rgba), ``indices``
    (triangle list) and ``wire_indices`` (line list). Missing normals use a
    +Z preview normal and are reported in ``unresolved``; they are never
    written back into FBX.
    """
    limits = dict(max_vertices=max_vertices, max_indices=max_indices,
                  max_geosets=max_geosets)
    try:
        plan = extract(data, **limits)
    except Mdx2FbxError:
        plan = extract_pack_member(data, model_index, **limits)
    positions = []
    normals = []
    colours = []
    uvs = []
    indices = []
    wire_indices = []
    ranges = []
    unresolved = list(plan.get("unresolved", []))

    included = 0
    for geo in plan.get("geosets", []):
        included += 1
        vertices = geo.get("vertices", [])
        vertex_count = len(vertices) // 3
        geo_normals = geo.get("normals", [])
        has_normals = len(geo_normals) == len(vertices)
        if not has_normals:
            note = "geoset %d has no normals; preview uses a +Z fallback" \
                   % geo.get("index", included - 1)
            if note not in unresolved:
                unresolved.append(note)
        slots = geo.get("texture_slots", [])
        colour = _slot_colour(slots, geo.get("index", included - 1))
        texture = _slot_texture(slots)
        effect_like = (vertex_count <= 16 and (
            any(slot.get("team_colour") or slot.get("replaceable_id")
                for slot in slots)
            or any(int(slot.get("filter_mode", 0)) in (2, 3, 4, 5, 6)
                   for slot in slots)))
        base_vertex = len(positions) // 3
        start_index = len(indices)
        start_wire = len(wire_indices)

        positions.extend(float(value) for value in vertices)
        if has_normals:
            normals.extend(float(value) for value in geo_normals)
        else:
            normals.extend([0.0, 0.0, 1.0] * vertex_count)
        for _ in range(vertex_count):
            colours.extend(colour)
        geo_uvs = geo.get("uvs", [])
        if len(geo_uvs) == vertex_count * 2:
            uvs.extend(float(value) for value in geo_uvs)
        else:
            uvs.extend([0.0, 0.0] * vertex_count)

        for value in geo.get("indices", []):
            indices.append(int(value) + base_vertex)
        for at in range(0, len(geo.get("indices", [])), 3):
            a, b, c = (int(value) + base_vertex
                       for value in geo["indices"][at:at + 3])
            wire_indices.extend((a, b, b, c, c, a))

        ranges.append({
            "geoset": geo.get("index", included - 1),
            "vertex_start": base_vertex,
            "vertex_count": vertex_count,
            "index_start": start_index,
            "index_count": len(indices) - start_index,
            "wire_start": start_wire,
            "wire_count": len(wire_indices) - start_wire,
            "colour": colour,
            "texture": texture,
            "effect_like": effect_like,
        })

    bounds = plan.get("bounds") or {}
    low = bounds.get("min") or [0.0, 0.0, 0.0]
    high = bounds.get("max") or [0.0, 0.0, 0.0]
    center = [(float(low[i]) + float(high[i])) / 2.0 for i in range(3)]
    radius = math.sqrt(sum((float(high[i]) - float(low[i])) ** 2
                           for i in range(3))) / 2.0
    if not math.isfinite(radius) or radius <= 0.0:
        radius = 1.0

    return {
        "schema": SCHEMA,
        "positions": positions,
        "normals": normals,
        "colors": colours,
        "uvs": uvs,
        "indices": indices,
        "wire_indices": wire_indices,
        "bone_positions": [],
        "bone_colors": [],
        "geoset_ranges": ranges,
        "bounds": bounds,
        "center": center,
        "radius": radius,
        "model_name": plan.get("model", ""),
        "pack_count": int(plan.get("pack_count", 1)),
        "pack_index": int(plan.get("pack_index", 0)),
        "pack_offset": int(plan.get("pack_offset", 0)),
        "pack_bytes": int(plan.get("pack_bytes", plan.get("source_size", 0))),
        "geoset_count": plan.get("geoset_count", 0),
        "included_geosets": included,
        "vertex_count": len(positions) // 3,
        "triangle_count": len(indices) // 3,
        "truncated": bool(plan.get("truncated")),
        "limits": plan.get("limits", {}),
        "unresolved": unresolved,
    }


def filter_unresolved_textures(mesh, textures, hide=True):
    """Hide geosets whose texture reference did not decode.

    Warcraft III effect models often use textured quads for impacts, trails and
    billboards. Without BLP pixels those quads look like solid planes in the
    preview, even though the game draws them only as brief transparent effects.
    Small team-colour/blend geosets are effect quads too, even when their base
    texture resolves. A geoset with no texture path and no effect markers is
    kept: it may be team-colour or solid geometry. The input mesh is never
    mutated.
    """
    if not mesh or not hide:
        return mesh
    ranges = mesh.get("geoset_ranges") or ()
    hidden = []
    keep = []
    for item in ranges:
        path = str(item.get("texture") or "").strip()
        reason = None
        if path and path not in (textures or {}):
            reason = "unresolved_texture"
        elif item.get("effect_like"):
            reason = "effect_quad"
        if reason:
            hidden.append({"geoset": item.get("geoset"), "texture": path,
                           "reason": reason})
        else:
            keep.append(item)
    if not hidden:
        return mesh

    out = dict(mesh)
    positions = []
    normals = []
    colours = []
    uvs = []
    indices = []
    wire_indices = []
    vertex_map = {}
    src_positions = mesh.get("positions") or ()
    src_normals = mesh.get("normals") or ()
    src_colours = mesh.get("colors") or ()
    src_uvs = mesh.get("uvs") or ()
    src_indices = mesh.get("indices") or ()
    src_wire = mesh.get("wire_indices") or ()
    kept_ranges = []

    for item in keep:
        old_start = int(item.get("vertex_start", 0))
        old_count = int(item.get("vertex_count", 0))
        new_start = len(positions) // 3
        for offset in range(old_count):
            vertex_map[old_start + offset] = new_start + offset
        positions.extend(src_positions[old_start * 3:(old_start + old_count) * 3])
        normals.extend(src_normals[old_start * 3:(old_start + old_count) * 3])
        colours.extend(src_colours[old_start * 4:(old_start + old_count) * 4])
        uvs.extend(src_uvs[old_start * 2:(old_start + old_count) * 2])

        index_start = len(indices)
        for value in src_indices[int(item.get("index_start", 0)):
                                 int(item.get("index_start", 0)) +
                                 int(item.get("index_count", 0))]:
            mapped = vertex_map.get(int(value))
            if mapped is not None:
                indices.append(mapped)
        wire_start = len(wire_indices)
        for value in src_wire[int(item.get("wire_start", 0)):
                              int(item.get("wire_start", 0)) +
                              int(item.get("wire_count", 0))]:
            mapped = vertex_map.get(int(value))
            if mapped is not None:
                wire_indices.append(mapped)

        new_range = dict(item)
        new_range["vertex_start"] = new_start
        new_range["index_start"] = index_start
        new_range["index_count"] = len(indices) - index_start
        new_range["wire_start"] = wire_start
        new_range["wire_count"] = len(wire_indices) - wire_start
        kept_ranges.append(new_range)

    low = [float("inf")] * 3
    high = [float("-inf")] * 3
    for at in range(0, len(positions), 3):
        for axis in range(3):
            value = float(positions[at + axis])
            low[axis] = min(low[axis], value)
            high[axis] = max(high[axis], value)
    if not math.isfinite(low[0]):
        low = high = [0.0, 0.0, 0.0]
    center = [(low[i] + high[i]) / 2.0 for i in range(3)]
    radius = math.sqrt(sum((high[i] - low[i]) ** 2
                           for i in range(3))) / 2.0
    if not math.isfinite(radius) or radius <= 0.0:
        radius = 1.0

    note = "hidden %d geoset(s) as unresolved/effect quads" % len(hidden)
    unresolved = list(mesh.get("unresolved", ()))
    if note not in unresolved:
        unresolved.append(note)
    out.update({
        "positions": positions,
        "normals": normals,
        "colors": colours,
        "uvs": uvs,
        "indices": indices,
        "wire_indices": wire_indices,
        "geoset_ranges": kept_ranges,
        "bounds": {"min": low, "max": high},
        "center": center,
        "radius": radius,
        "included_geosets": len(keep),
        "vertex_count": len(positions) // 3,
        "triangle_count": len(indices) // 3,
        "hidden_geosets": hidden,
        "texture_filtered": True,
        "unresolved": unresolved,
    })
    return out


def _dequantise(values, scale):
    factor = 1.0 / float(scale or 1)
    return [int(value) * factor for value in values or ()]


def build_animation_mesh(mesh, plan, frame_index=0):
    """Return one posed frame of ``mesh`` from a bounded animation plan.

    The static mesh still owns topology, UVs, material ranges and textures;
    only the vertex/normal buffers and the derived bone overlay are replaced.
    The input mesh is never mutated so switching frames stays cheap and the
    rest pose can always be restored.
    """
    frames = (plan or {}).get("frames") or ()
    if not frames or not mesh:
        return mesh
    frame_index = max(0, min(int(frame_index), len(frames) - 1))
    frame = frames[frame_index]
    out = dict(mesh)
    out["positions"] = list(mesh.get("positions", ()))
    out["normals"] = list(mesh.get("normals", ()))
    unresolved = list(mesh.get("unresolved", ()))

    scale = int((plan or {}).get("position_scale", 1000) or 1000)
    normal_scale = int((plan or {}).get("normal_scale", 10000) or 10000)
    posed = {int(item.get("index", -1)): item
             for item in frame.get("geosets", ())}
    for item in mesh.get("geoset_ranges", ()):
        geoset = posed.get(int(item.get("geoset", -1)))
        if not geoset:
            continue
        start = int(item.get("vertex_start", 0)) * 3
        count = int(item.get("vertex_count", 0)) * 3
        if count <= 0:
            continue
        positions = _dequantise(geoset.get("vertices", ()), scale)
        if len(positions) == count:
            out["positions"][start:start + count] = positions
        normals = _dequantise(geoset.get("normals", ()), normal_scale)
        if len(normals) == count:
            out["normals"][start:start + count] = normals

    nodes = (plan or {}).get("nodes") or ()
    heads = _dequantise(frame.get("heads", ()), scale)
    by_object = {int(node.get("object_id", -1)): index
                 for index, node in enumerate(nodes)}
    bone_positions = []
    bone_colors = []
    radius = float(mesh.get("radius") or 1.0)
    stub = max(radius * 0.04, 0.01)
    for index, node in enumerate(nodes):
        base = index * 3
        if base + 3 > len(heads):
            break
        head = heads[base:base + 3]
        parent = int(node.get("parent_id", -1))
        parent_index = by_object.get(parent)
        if (parent_index is not None and parent_index != index
                and (parent_index + 1) * 3 <= len(heads)):
            pbase = parent_index * 3
            tail = heads[pbase:pbase + 3]
            colour = (0.32, 0.86, 1.0, 1.0)
        else:
            tail = [head[0], head[1], head[2] + stub]
            colour = (1.0, 0.82, 0.24, 1.0)
        if head == tail:
            continue
        bone_positions.extend(head)
        bone_positions.extend(tail)
        bone_colors.extend(colour)
        bone_colors.extend(colour)
    out["bone_positions"] = bone_positions
    out["bone_colors"] = bone_colors
    out["animation_frame"] = int(frame.get("frame", 0))
    out["animation_sequence"] = str(
        (plan.get("sequence") or {}).get("name", ""))
    if (out["bone_positions"] and
            "bone overlay drawn from node joint heads" not in unresolved):
        unresolved.append("bone overlay drawn from node joint heads")
    out["unresolved"] = unresolved
    return out


def empty_preview_mesh(message=""):
    """A valid empty mesh used when a model cannot be decoded."""
    return {
        "schema": SCHEMA,
        "positions": [],
        "normals": [],
        "colors": [],
        "uvs": [],
        "indices": [],
        "wire_indices": [],
        "geoset_ranges": [],
        "bounds": {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]},
        "center": [0.0, 0.0, 0.0],
        "radius": 1.0,
        "model_name": "",
        "pack_count": 1,
        "pack_index": 0,
        "pack_offset": 0,
        "pack_bytes": 0,
        "geoset_count": 0,
        "included_geosets": 0,
        "hidden_geosets": [],
        "texture_filtered": False,
        "vertex_count": 0,
        "triangle_count": 0,
        "truncated": False,
        "limits": {},
        "unresolved": [message] if message else [],
    }


__all__ = ["SCHEMA", "Mdx2FbxError", "build_preview_mesh",
           "build_animation_mesh", "filter_unresolved_textures",
           "empty_preview_mesh", "load_preview_texture",
           "preview_archive_paths"]
