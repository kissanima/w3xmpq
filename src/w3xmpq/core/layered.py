#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""w3xmpq.core.layered — ordered data-source resolution.

Warcraft III reads one logical path through a stack of sources: the map first,
then base MPQs, then folders. This module implements the same bounded idea for
inspection only. It does not write archives and does not change game state.

Clean-room note: the layered-source pattern comes from studying
nikoltu/W3AndroidEngine and Retera/WarsmashModEngine, both AGPL-3.0. The
reusable JSON profile is our own design; no code, config or assets from those
repositories are copied here.
"""

import hashlib
import json
import os

from .extract import open_archive
from .sectors import extract_block

SCHEMA = "w3xmpq-layered-resolve-v1"
PROFILE_SCHEMA = "w3xmpq-source-profile-v1"


def normalise_member(path):
    """Return the WC3-style backslash member path for ``path``."""
    raw = str(path or "").strip().replace("/", "\\")
    while "\\\\" in raw:
        raw = raw.replace("\\\\", "\\")
    raw = raw.strip("\\")
    if not raw:
        raise ValueError("empty member path")
    return raw


def load_profile(path):
    """Load a reusable source stack.

    Accepts either a plain JSON list of paths or
    ``{"schema": "w3xmpq-source-profile-v1", "sources": [...]}``.
    Relative source paths are resolved against the profile file's folder.
    """
    profile_path = os.path.abspath(str(path))
    with open(profile_path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        schema = payload.get("schema")
        if schema not in (None, PROFILE_SCHEMA):
            raise ValueError("unknown source profile schema: %s" % schema)
        sources = payload.get("sources")
    elif isinstance(payload, list):
        sources = payload
    else:
        raise ValueError("source profile must be a list or an object")
    if not isinstance(sources, list) or not sources:
        raise ValueError("source profile has no sources")

    base = os.path.dirname(profile_path)
    resolved = []
    for source in sources:
        text = str(source)
        if not text:
            raise ValueError("empty source path in profile")
        resolved.append(text if os.path.isabs(text)
                        else os.path.normpath(os.path.join(base, text)))
    return dict(schema=PROFILE_SCHEMA, path=profile_path,
                sources=resolved, source_count=len(resolved))


def _source_kind(path):
    if os.path.isdir(path):
        return "folder"
    return "archive"


def _read_archive(path, member):
    arch = open_archive(path)
    try:
        try:
            entry = arch.get_hash_table_entry(member)
        except Exception:
            return None
        if entry is None:
            return None
        block = arch.block_table[entry.block_table_index]
        if not (block.flags & 0x80000000) or not block.archived_size:
            return None
        try:
            fd = arch.read_block_data(block)
            data = extract_block(arch, block, fd, name=member, info={})
        except Exception:
            return None
        return data or None
    finally:
        try:
            arch.file.close()
        except Exception:
            pass


def _read_folder(path, member):
    parts = [part for part in member.split("\\") if part]
    if not parts:
        return None
    candidate = os.path.join(path, *parts)
    if not os.path.isfile(candidate):
        return None
    try:
        with open(candidate, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def read_source(source, member):
    """Read ``member`` from one source. Returns bytes or ``None``."""
    path = os.path.abspath(str(source))
    kind = _source_kind(path)
    if kind == "folder":
        return _read_folder(path, member)
    return _read_archive(path, member)


def resolve_member(member, sources, all_hits=False, include_data=False):
    """Resolve one path through an ordered source stack.

    ``sources`` is an ordered iterable of archive/folder paths. The first hit
    wins unless ``all_hits`` is true. Every hit records its source index,
    source path, kind, size and SHA-256 so callers can show provenance.
    """
    name = normalise_member(member)
    paths = [os.path.abspath(str(source)) for source in (sources or [])]
    hits = []
    for index, path in enumerate(paths):
        kind = _source_kind(path)
        if kind == "folder":
            data = _read_folder(path, name)
        else:
            data = _read_archive(path, name)
        if data is None:
            continue
        hit = dict(source_index=index, source=path, kind=kind,
                   member=name, size=len(data),
                   sha256=hashlib.sha256(data).hexdigest())
        if include_data:
            hit["data"] = data
        hits.append(hit)
        if not all_hits:
            break

    resolved = hits[0] if hits else None
    return dict(schema=SCHEMA, member=name, source_count=len(paths),
                found=bool(hits), resolved=resolved, hits=hits)
