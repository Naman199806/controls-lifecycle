"""Triangle meshes to light GLB (brief 314): weld, decimate by vertex clustering, write uncompressed glTF 2.0.

Pure Python. Coordinates are metres with Y up (the glTF convention); ``vertices`` is a flat x,y,z array and
``triangles`` a flat array of vertex indices. No names, colours or metadata from the source file are written.
"""
from __future__ import annotations

import json
import struct
import sys
from array import array

_HEADER_BYTES = 1024  # generous bound for the GLB header and JSON chunk


def cluster(vertices: array, triangles: array, cell: float) -> tuple[array, array]:
    """Merge the vertices that fall in one ``cell``-sized cube (the first one stands for all) and drop the
    triangles that collapse. A very small ``cell`` only welds the duplicates along face edges."""
    low = [min(vertices[k::3], default=0.0) for k in range(3)]
    keys: dict[tuple[int, int, int], int] = {}
    remap = array("I")
    out_v = array("f")
    for i in range(0, len(vertices), 3):
        p = vertices[i:i + 3]
        key = (round((p[0] - low[0]) / cell), round((p[1] - low[1]) / cell), round((p[2] - low[2]) / cell))
        at = keys.get(key)
        if at is None:
            at = keys[key] = len(out_v) // 3
            out_v.extend(p.tolist())
        remap.append(at)
    out_t = array("I")
    seen: set[tuple[int, int, int]] = set()
    for i in range(0, len(triangles), 3):
        a, b, c = remap[triangles[i]], remap[triangles[i + 1]], remap[triangles[i + 2]]
        if a == b or b == c or a == c:
            continue
        # The same three corners in the same winding (the start corner does not matter) is one triangle.
        key = min((a, b, c), (b, c, a), (c, a, b))
        if key not in seen:
            seen.add(key)
            out_t.extend((a, b, c))
    return _compact(out_v, out_t)


def _compact(vertices: array, triangles: array) -> tuple[array, array]:
    used: dict[int, int] = {}
    out_v = array("f")
    out_t = array("I")
    for i in triangles:
        at = used.get(i)
        if at is None:
            at = used[i] = len(used)
            out_v.extend(vertices[i * 3:i * 3 + 3].tolist())
        out_t.append(at)
    return out_v, out_t


def glb_size(vertices: array, triangles: array) -> int:
    width = 2 if len(vertices) // 3 <= 0xFFFF else 4
    return _HEADER_BYTES + len(vertices) * 4 + len(triangles) * width


def write_glb(vertices: array, triangles: array) -> bytes:
    count = len(vertices) // 3
    short = count <= 0xFFFF
    positions = array("f", vertices)
    indices = array("H" if short else "I", triangles)
    low = [min(positions[k::3]) for k in range(3)]
    high = [max(positions[k::3]) for k in range(3)]
    if sys.byteorder == "big":
        positions.byteswap()
        indices.byteswap()
    vertex_bytes, index_bytes = positions.tobytes(), indices.tobytes()
    binary = vertex_bytes + index_bytes + b"\0" * (-len(index_bytes) % 4)
    document = {
        "asset": {"version": "2.0", "generator": "Racklore"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        # A matte grey: the glTF default material is metallic and renders almost black without an environment.
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [0.55, 0.58, 0.62, 1.0], "metallicFactor": 0.0,
                                                "roughnessFactor": 0.8}, "doubleSided": True}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(vertex_bytes), "target": 34962},
                        {"buffer": 0, "byteOffset": len(vertex_bytes), "byteLength": len(index_bytes),
                         "target": 34963}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": count, "type": "VEC3", "min": low, "max": high},
            {"bufferView": 1, "componentType": 5123 if short else 5125, "count": len(indices), "type": "SCALAR"},
        ],
    }
    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    return b"".join((struct.pack("<4sII", b"glTF", 2, total), struct.pack("<I4s", len(text), b"JSON"), text,
                     struct.pack("<I4s", len(binary), b"BIN\0"), binary))
