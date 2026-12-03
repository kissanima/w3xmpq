#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preview-ready buffers for static Warcraft III models.

This module is deliberately Qt-free. It turns a bounded geometry plan from
``core.mdx2fbx.extract`` into flat arrays that a GL widget can upload. It is a
presentation adapter only: no archive writes, no FBX temp file and no claim
that the preview resolves animation, skinning, texture pixels or effects.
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
        colour = _slot_colour(geo.get("texture_slots", []),
                              geo.get("index", included - 1))
        texture = _slot_texture(geo.get("texture_slots", []))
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
        "vertex_count": 0,
        "triangle_count": 0,
        "truncated": False,
        "limits": {},
        "unresolved": [message] if message else [],
    }


__all__ = ["SCHEMA", "Mdx2FbxError", "build_preview_mesh",
           "empty_preview_mesh", "load_preview_texture",
           "preview_archive_paths"]
