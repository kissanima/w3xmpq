#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""w3xmpq.core.mdx_animation — bounded MDX pose sampling for previews.

This is a **presentation** reader. It samples one named sequence from a single
Warcraft III ``.mdx`` blob into a small JSON-safe plan: per-frame node world
matrices, skinned geoset vertices and derived joint heads. The skinning rule is
the measured WC3 rule already proven in ``Tools/mdx_pose.py``: vertices are in
model space, there is no inverse bind pose, and a vertex is transformed by the
world matrix of every node in its group with equal weights.

Nothing here opens a simulation frame, sends a command, changes a replay hash
or claims screenshot parity with Warcraft III. Effects, material animation,
visibility tracks and shader semantics stay out of scope.
"""

import bisect
import math
import struct

from .mdx2fbx import (DEFAULT_MAX_GEOSETS, DEFAULT_MAX_INDICES,
                      DEFAULT_MAX_VERTICES, MAGIC, Mdx2FbxError,
                      _chunk_table, _cstr, _geoset_boundaries, _i32,
                      _parse_geoset, _u32, pack_member)

SCHEMA = "w3xmpq-mdx-animation-v1"

DEFAULT_STEP = 100
DEFAULT_MAX_FRAMES = 48
DEFAULT_MAX_NODES = 96

POSITION_SCALE = 1000
NORMAL_SCALE = 10000
MATRIX_SCALE = 10000

_U32_RANGE = 1 << 32
_NODE_HEADER = 96
_NODE_TRAILER = 8
_NODE_TRACK_SIZE = {"KGTR": 12, "KGRT": 16, "KGSC": 12}
_TANGENT_INTERP = (2, 3)


class MdxAnimationError(Mdx2FbxError):
    """A sequence, node graph or skinning table cannot be sampled safely."""


# -- small readers --------------------------------------------------------

def _resolve_blob(data, model_index=0):
    """Return one MDX model blob from a loose model or a concatenated pack."""
    if not data or data[:4] != MAGIC:
        raise MdxAnimationError("not an MDX model")
    try:
        _chunk_table(data)
        return data
    except Mdx2FbxError:
        blob, _count, _start, _end = pack_member(data, model_index)
        return blob


def _chunks(data):
    out = {}
    for tag, start, size in _chunk_table(data):
        out.setdefault(tag, data[start:start + size])
    return out


def _parse_sequences(payload):
    if len(payload) % 132:
        raise MdxAnimationError("SEQS is %d bytes, not a multiple of 132"
                               % len(payload))
    out = []
    for base in range(0, len(payload), 132):
        start = _u32(payload, base + 80)
        end = _u32(payload, base + 84)
        flags = _u32(payload, base + 92)
        wrapped = start > end
        duration = ((_U32_RANGE - start) + end) if wrapped else (end - start)
        out.append({
            "name": _cstr(payload, base, 80),
            "start": start,
            "end": end,
            "move_speed": struct.unpack_from("<f", payload, base + 88)[0],
            "flags": flags,
            "looping": not bool(flags & 1),
            "wrapped": wrapped,
            "duration_ms": duration,
        })
    return out


def _parse_pivots(payload):
    if len(payload) % 12:
        raise MdxAnimationError("PIVT is %d bytes, not a multiple of 12"
                               % len(payload))
    return [struct.unpack_from("<3f", payload, at)
            for at in range(0, len(payload), 12)]


def _read_track(data, at, value_size):
    """Read one node track; returns ``(track, next_offset)``."""
    if at + 16 > len(data):
        raise MdxAnimationError("node track header overruns at %d" % at)
    tag = data[at:at + 4].decode("latin-1")
    count = _u32(data, at + 4)
    interpolation = _u32(data, at + 8)
    global_sequence = _i32(data, at + 12)
    if count > 0x100000:
        raise MdxAnimationError("track %s claims %d keys" % (tag, count))
    if interpolation > 3:
        raise MdxAnimationError("track %s has interpolation %d"
                               % (tag, interpolation))
    tangent = interpolation in _TANGENT_INTERP
    stride = 4 + value_size * (3 if tangent else 1)
    end = at + 16 + count * stride
    if end > len(data):
        raise MdxAnimationError("track %s at %d overruns" % (tag, at))
    unpack = struct.Struct("<%df" % (value_size // 4)).unpack_from
    frames = []
    values = []
    tangents = [] if tangent else None
    for i in range(count):
        base = at + 16 + i * stride
        frames.append(_u32(data, base))
        raw = unpack(data, base + 4)
        values.append(raw[0] if len(raw) == 1 else tuple(raw))
        if tangent:
            left = unpack(data, base + 4 + value_size)
            right = unpack(data, base + 4 + 2 * value_size)
            tangents.append((left[0] if len(left) == 1 else tuple(left),
                             right[0] if len(right) == 1 else tuple(right)))
    return {
        "tag": tag,
        "count": count,
        "interpolation": interpolation,
        "global_sequence": global_sequence,
        "frames": frames,
        "values": values,
        "tangents": tangents,
    }, end


def _parse_nodes(payload, tag):
    """Read the ``BONE`` / ``HELP`` node records of one chunk."""
    out = []
    pos = 0
    trailer = tag == "BONE"
    while pos < len(payload):
        if pos + _NODE_HEADER > len(payload):
            raise MdxAnimationError("%s node header overruns at %d"
                                    % (tag, pos))
        incl = _u32(payload, pos)
        if incl < _NODE_HEADER or pos + incl > len(payload):
            raise MdxAnimationError("%s node at %d claims %d bytes"
                                    % (tag, pos, incl))
        end = pos + incl
        p = pos + _NODE_HEADER
        tracks = {}
        while p + 16 <= end:
            tag4 = payload[p:p + 4].decode("latin-1")
            value_size = _NODE_TRACK_SIZE.get(tag4)
            if value_size is None:
                break
            track, p = _read_track(payload, p, value_size)
            tracks[tag4] = track
        if p != end:
            raise MdxAnimationError("%s node %r leaves %d byte(s)"
                                    % (tag, _cstr(payload, pos + 4, 80),
                                       end - p))
        out.append({
            "name": _cstr(payload, pos + 4, 80),
            "object_id": _i32(payload, pos + 84),
            "parent_id": _i32(payload, pos + 88),
            "flags": _u32(payload, pos + 92),
            "chunk": tag,
            "tracks": tracks,
        })
        pos = end + (_NODE_TRAILER if trailer else 0)
    return out


def _matrix_groups(geo):
    counts = geo.get("matrix_group_counts") or []
    ids = geo.get("matrix_indices") or []
    out = []
    base = 0
    for count in counts:
        out.append(ids[base:base + count])
        base += count
    return out


# -- matrices and interpolation -------------------------------------------

def identity():
    return [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def multiply(a, b):
    out = [0.0] * 16
    for c in range(4):
        b0, b1, b2, b3 = b[c * 4:c * 4 + 4]
        for r in range(4):
            out[c * 4 + r] = (a[r] * b0 + a[4 + r] * b1 +
                              a[8 + r] * b2 + a[12 + r] * b3)
    return out


def transform_point(m, v):
    x, y, z = v
    return (m[0] * x + m[4] * y + m[8] * z + m[12],
            m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


def transform_vector(m, v):
    x, y, z = v
    return (m[0] * x + m[4] * y + m[8] * z,
            m[1] * x + m[5] * y + m[9] * z,
            m[2] * x + m[6] * y + m[10] * z)


def _from_trs_origin(q, t, s, o):
    """Rotate/scale about the node pivot, then translate."""
    x, y, z, w = q
    x2, y2, z2 = x + x, y + y, z + z
    xx, xy, xz = x * x2, x * y2, x * z2
    yy, yz, zz = y * y2, y * z2, z * z2
    wx, wy, wz = w * x2, w * y2, w * z2
    sx, sy, sz = s
    m = [0.0] * 16
    m[0] = (1.0 - (yy + zz)) * sx
    m[1] = (xy + wz) * sx
    m[2] = (xz - wy) * sx
    m[4] = (xy - wz) * sy
    m[5] = (1.0 - (xx + zz)) * sy
    m[6] = (yz + wx) * sy
    m[8] = (xz + wy) * sz
    m[9] = (yz - wx) * sz
    m[10] = (1.0 - (xx + yy)) * sz
    ox, oy, oz = o
    m[12] = t[0] + ox - (m[0] * ox + m[4] * oy + m[8] * oz)
    m[13] = t[1] + oy - (m[1] * ox + m[5] * oy + m[9] * oz)
    m[14] = t[2] + oz - (m[2] * ox + m[6] * oy + m[10] * oz)
    m[15] = 1.0
    return m


def _lerp3(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def _hermite3(a, b, c, d, t):
    t2 = t * t
    f1 = t2 * (2.0 * t - 3.0) + 1.0
    f2 = t2 * (t - 2.0) + t
    f3 = t2 * (t - 1.0)
    f4 = t2 * (3.0 - 2.0 * t)
    return tuple(a[i] * f1 + b[i] * f2 + c[i] * f3 + d[i] * f4
                 for i in range(3))


def _bezier3(a, b, c, d, t):
    inv = 1.0 - t
    f1 = inv * inv * inv
    f2 = 3.0 * t * inv * inv
    f3 = 3.0 * t * t * inv
    f4 = t * t * t
    return tuple(a[i] * f1 + b[i] * f2 + c[i] * f3 + d[i] * f4
                 for i in range(3))


def _slerp(a, b, t):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    cosom = ax * bx + ay * by + az * bz + aw * bw
    if cosom < 0.0:
        cosom = -cosom
        bx, by, bz, bw = -bx, -by, -bz, -bw
    if 1.0 - cosom > 1e-6:
        omega = math.acos(cosom)
        sinom = math.sin(omega)
        scale0 = math.sin((1.0 - t) * omega) / sinom
        scale1 = math.sin(t * omega) / sinom
    else:
        scale0 = 1.0 - t
        scale1 = t
    return (scale0 * ax + scale1 * bx,
            scale0 * ay + scale1 * by,
            scale0 * az + scale1 * bz,
            scale0 * aw + scale1 * bw)


def _sqlerp(a, b, c, d, t):
    return _slerp(_slerp(a, d, t), _slerp(b, c, t),
                  2.0 * t * (1.0 - t))


def _sample_track(track, frame, first, last):
    """The track value at ``frame`` inside ``[first, last]``, or ``None``."""
    if not track or not track["frames"]:
        return None
    frames = track["frames"]
    values = track["values"]
    if frames[0] > last or frames[-1] < first:
        return None
    i = bisect.bisect_right(frames, frame)
    if i >= len(frames) or frames[i] > last:
        if i > 0 and frames[i - 1] >= first:
            return values[i - 1]
        return None
    if i == 0 or frames[i - 1] < first:
        if frames[i] <= last:
            return values[i]
        return None
    left, right = i - 1, i
    if frames[left] == frames[right]:
        return values[left]
    t = (frame - frames[left]) / float(frames[right] - frames[left])
    interp = track["interpolation"]
    if interp == 0:
        return values[left]
    lv, rv = values[left], values[right]
    if track["tag"] == "KGRT":
        tangents = track["tangents"]
        if interp in _TANGENT_INTERP and tangents:
            return _sqlerp(lv, tangents[left][1],
                           tangents[right][0], rv, t)
        return _slerp(lv, rv, t)
    tangents = track["tangents"]
    if interp in _TANGENT_INTERP and tangents:
        if interp == 2:
            return _hermite3(lv, tangents[left][1],
                             tangents[right][0], rv, t)
        return _bezier3(lv, tangents[left][1],
                        tangents[right][0], rv, t)
    return _lerp3(lv, rv, t)


class Pose(object):
    """Node world matrices and WC3 equal-weight skinning for one frame."""

    def __init__(self, nodes, pivots):
        self.nodes = {}
        self.pivots = pivots
        for node in nodes:
            object_id = int(node["object_id"])
            if object_id in self.nodes:
                raise MdxAnimationError("two nodes share object id %d"
                                        % object_id)
            self.nodes[object_id] = node

    def _pivot(self, object_id):
        if 0 <= object_id < len(self.pivots):
            return self.pivots[object_id]
        return (0.0, 0.0, 0.0)

    def _value(self, node, tag, frame, first, last, default):
        value = _sample_track(node["tracks"].get(tag), frame, first, last)
        return value if value is not None else default

    def _local(self, node, frame, first, last):
        object_id = int(node["object_id"])
        return _from_trs_origin(
            self._value(node, "KGRT", frame, first, last,
                        (0.0, 0.0, 0.0, 1.0)),
            self._value(node, "KGTR", frame, first, last,
                        (0.0, 0.0, 0.0)),
            self._value(node, "KGSC", frame, first, last,
                        (1.0, 1.0, 1.0)),
            self._pivot(object_id))

    def world_matrices(self, frame, sequence):
        if sequence["wrapped"]:
            first, last = 0, _U32_RANGE - 1
        else:
            first, last = int(sequence["start"]), int(sequence["end"])
        out = {}
        for object_id in self.nodes:
            self._world(object_id, frame, first, last, out, set())
        return out

    def _world(self, object_id, frame, first, last, out, active):
        if object_id in out:
            return out[object_id]
        node = self.nodes.get(object_id)
        if node is None:
            return identity()
        if object_id in active:
            raise MdxAnimationError("node graph has a cycle at %d"
                                    % object_id)
        active.add(object_id)
        local = self._local(node, frame, first, last)
        parent = int(node["parent_id"])
        if parent in self.nodes and parent != object_id:
            world = multiply(self._world(parent, frame, first, last, out,
                                         active), local)
        else:
            world = local
        active.discard(object_id)
        out[object_id] = world
        return world

    def skinned_positions(self, geo, world, groups=None):
        positions = geo.get("vertices") or []
        vertex_groups = geo.get("vertex_groups") or []
        if groups is None:
            groups = _matrix_groups(geo)
        out = []
        for index, _ in enumerate(range(0, len(positions), 3)):
            x, y, z = positions[index * 3:index * 3 + 3]
            group = vertex_groups[index] if index < len(vertex_groups) else 0
            members = groups[group] if group < len(groups) else []
            if not members:
                out.append((x, y, z))
                continue
            ax = ay = az = 0.0
            for node_id in members:
                m = world.get(int(node_id))
                if m is None:
                    continue
                ax += m[0] * x + m[4] * y + m[8] * z + m[12]
                ay += m[1] * x + m[5] * y + m[9] * z + m[13]
                az += m[2] * x + m[6] * y + m[10] * z + m[14]
            if not any(int(node_id) in world for node_id in members):
                out.append((x, y, z))
                continue
            divisor = float(len(members))
            out.append((ax / divisor, ay / divisor, az / divisor))
        return out

    def skinned_normals(self, geo, world, groups=None):
        normals = geo.get("normals") or []
        vertex_groups = geo.get("vertex_groups") or []
        if groups is None:
            groups = _matrix_groups(geo)
        out = []
        for index, _ in enumerate(range(0, len(normals), 3)):
            nx, ny, nz = normals[index * 3:index * 3 + 3]
            group = vertex_groups[index] if index < len(vertex_groups) else 0
            members = groups[group] if group < len(groups) else []
            if not members:
                out.append((nx, ny, nz))
                continue
            ax = ay = az = 0.0
            used = 0
            for node_id in members:
                m = world.get(int(node_id))
                if m is None:
                    continue
                dx, dy, dz = transform_vector(m, (nx, ny, nz))
                ax += dx
                ay += dy
                az += dz
                used += 1
            if not used:
                out.append((nx, ny, nz))
                continue
            length = math.sqrt(ax * ax + ay * ay + az * az)
            if length < 1e-9:
                out.append((0.0, 0.0, 0.0))
            else:
                out.append((ax / length, ay / length, az / length))
        return out

    def head(self, object_id, world):
        matrix = world.get(int(object_id)) or identity()
        return transform_point(matrix, self._pivot(int(object_id)))


# -- frame selection -------------------------------------------------------

def _count_frames(sequence, step):
    if sequence["wrapped"]:
        head = (_U32_RANGE - sequence["start"] - 1) // step + 1
        tail = sequence["end"] // step + 1
        return head + tail
    return (sequence["end"] - sequence["start"]) // step + 1


def _sequence_frames(sequence, step, max_frames):
    step = max(1, int(step))
    count = _count_frames(sequence, step)
    if count > max_frames:
        step *= int(math.ceil(count / float(max_frames)))
        count = _count_frames(sequence, step)
    if sequence["wrapped"]:
        frames = list(range(sequence["start"], _U32_RANGE, step))
        frames.extend(range(0, sequence["end"] + 1, step))
    else:
        frames = list(range(sequence["start"], sequence["end"] + 1, step))
    return frames[:max_frames], step


def _quantise(values, scale):
    out = []
    for value in values:
        number = float(value)
        out.append(int(round(number * scale)) if math.isfinite(number) else 0)
    return out


def _flatten(points):
    return [component for point in points for component in point]


def list_sequences(data, model_index=0):
    """Return the cheap sequence list for one MDX blob or pack member."""
    blob = _resolve_blob(data, model_index)
    payload = _chunks(blob).get("SEQS")
    return _parse_sequences(payload) if payload is not None else []


def sample_animation(data, sequence=0, step=DEFAULT_STEP,
                     max_frames=DEFAULT_MAX_FRAMES,
                     max_nodes=DEFAULT_MAX_NODES,
                     max_vertices=DEFAULT_MAX_VERTICES,
                     max_indices=DEFAULT_MAX_INDICES,
                     max_geosets=DEFAULT_MAX_GEOSETS,
                     model_index=0):
    """Build a bounded pose plan from one MDX blob.

    ``max_vertices`` / ``max_indices`` apply per sampled frame, not across the
    sequence, because the same bounded geometry is replayed at every frame.
    """
    blob = _resolve_blob(data, model_index)
    chunks = _chunks(blob)
    if max_frames < 1:
        raise MdxAnimationError("max_frames must be at least 1")
    if step < 1:
        raise MdxAnimationError("step must be at least 1")
    if sequence < 0:
        raise MdxAnimationError("sequence index must be non-negative")

    model_name = ""
    modl = chunks.get("MODL")
    if modl is not None and len(modl) >= 80:
        model_name = _cstr(modl, 0, 80)
    sequences = _parse_sequences(chunks["SEQS"]) if "SEQS" in chunks else []
    if sequence >= len(sequences):
        raise MdxAnimationError("sequence %d is out of range 0..%d"
                                % (sequence, max(0, len(sequences) - 1)))
    seq = sequences[sequence]
    pivots = _parse_pivots(chunks["PIVT"]) if "PIVT" in chunks else []
    nodes = []
    for tag in ("BONE", "HELP"):
        if tag in chunks:
            nodes.extend(_parse_nodes(chunks[tag], tag))
    nodes.sort(key=lambda node: node["object_id"])
    included_nodes = nodes[:max_nodes]

    geos_payload = chunks.get("GEOS")
    boundaries = _geoset_boundaries(geos_payload) if geos_payload else []
    geosets = []
    included_ids = []
    truncated = len(nodes) > len(included_nodes)
    total_vertices = 0
    total_indices = 0
    for index, (start, end) in enumerate(boundaries):
        if index >= max_geosets:
            truncated = True
            break
        geo = _parse_geoset(geos_payload, start, end)
        vertex_count = len(geo["vertices"]) // 3
        if (total_vertices + vertex_count > max_vertices or
                total_indices + len(geo["indices"]) > max_indices):
            truncated = True
            break
        total_vertices += vertex_count
        total_indices += len(geo["indices"])
        included_ids.append(index)
        geosets.append((index, geo, _matrix_groups(geo)))

    node_plan = []
    for node in included_nodes:
        object_id = int(node["object_id"])
        pivot = pivots[object_id] if 0 <= object_id < len(pivots) \
            else (0.0, 0.0, 0.0)
        node_plan.append({
            "object_id": object_id,
            "parent_id": int(node["parent_id"]),
            "name": node["name"],
            "chunk": node["chunk"],
            "pivot": [round(float(value), 6) for value in pivot],
        })

    pose = Pose(included_nodes, pivots)
    frames = []
    frame_numbers, effective_step = _sequence_frames(seq, step, max_frames)
    for frame in frame_numbers:
        world = pose.world_matrices(frame, seq)
        frame_geosets = []
        for index, geo, groups in geosets:
            positions = pose.skinned_positions(geo, world, groups)
            if len(geo["normals"]) == len(geo["vertices"]):
                normals = pose.skinned_normals(geo, world, groups)
            else:
                normals = [(0.0, 0.0, 1.0)] * len(positions)
            frame_geosets.append({
                "index": index,
                "vertices": _quantise(_flatten(positions), POSITION_SCALE),
                "normals": _quantise(_flatten(normals), NORMAL_SCALE),
            })
        heads = [pose.head(node["object_id"], world)
                 for node in included_nodes]
        frames.append({
            "frame": int(frame),
            "geosets": frame_geosets,
            "heads": _quantise(_flatten(heads), POSITION_SCALE),
        })

    unresolved = [
        "sampled node transforms, joint heads and posed vertices are preview evidence",
        "material, visibility and attachment tracks are not sampled",
        "particle, light, ribbon and emitter systems are separate plans",
        "no screenshot parity with Warcraft III is claimed",
    ]
    if not sequences:
        unresolved.append("the model has no named sequences")
    if len(nodes) > len(included_nodes):
        unresolved.append("node matrices are truncated by the node cap")
    if len(boundaries) > len(included_ids):
        unresolved.append("geosets are truncated by a preview cap")

    sequence_meta = dict(seq)
    sequence_meta["index"] = int(sequence)
    return {
        "schema": SCHEMA,
        "model": model_name,
        "source_size": len(blob),
        "model_index": int(model_index),
        "sequence_count": len(sequences),
        "sequences": sequences,
        "sequence": sequence_meta,
        "step": int(effective_step),
        "frame_count": len(frames),
        "position_scale": POSITION_SCALE,
        "normal_scale": NORMAL_SCALE,
        "matrix_scale": MATRIX_SCALE,
        "node_count": len(nodes),
        "included_nodes": len(included_nodes),
        "nodes": node_plan,
        "geoset_count": len(boundaries),
        "included_geosets": len(included_ids),
        "vertex_count": total_vertices,
        "truncated": bool(truncated),
        "frames": frames,
        "limits": {
            "max_frames": int(max_frames),
            "max_nodes": int(max_nodes),
            "max_vertices": int(max_vertices),
            "max_indices": int(max_indices),
            "max_geosets": int(max_geosets),
        },
        "unresolved": unresolved,
    }


__all__ = [
    "SCHEMA", "DEFAULT_STEP", "DEFAULT_MAX_FRAMES", "DEFAULT_MAX_NODES",
    "MdxAnimationError", "list_sequences", "sample_animation",
]
