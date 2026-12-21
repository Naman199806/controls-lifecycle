"""The child process of ``cad.model_convert``: read STEP / IGES with Open CASCADE, mesh it, write the GLB levels.

``python -m cad.model_child <folder>``, the folder holding ``options.json`` and ``source.<format>``. The exit code
says what went wrong. Nothing is printed from the file.
"""
from __future__ import annotations

import importlib
import json
import math
import sys
from array import array
from pathlib import Path

from cad.mesh import cluster, glb_size, write_glb
from cad.model_convert import EXIT_TOO_COMPLEX, EXIT_UNAVAILABLE, EXIT_UNREADABLE, kernel_name

# Grid for each level as a share of the model's diagonal; 0 only welds. A level that is still over its byte
# budget gets a coarser grid until it fits.
_CELLS = (0.0, 1 / 300, 1 / 100)


class Stop(Exception):
    def __init__(self, code: int):
        super().__init__(code)
        self.code = code


def _limit(memory_mb: int, cpu_s: int) -> None:
    try:
        import resource
    except ImportError:  # Windows: the parent's time limit still applies
        return
    for kind, value in ((resource.RLIMIT_DATA, memory_mb * 1024 * 1024), (resource.RLIMIT_CPU, cpu_s),
                        (resource.RLIMIT_CORE, 0)):
        hard = resource.getrlimit(kind)[1]
        value = value if hard == resource.RLIM_INFINITY else min(value, hard)
        resource.setrlimit(kind, (value, value))


def _occ(module: str):
    return importlib.import_module(f"{kernel_name()}.{module}")


def _read(path: Path, fmt: str):
    control = "STEPControl" if fmt == "step" else "IGESControl"
    reader = getattr(_occ(control), f"{control}_Reader")()
    if reader.ReadFile(str(path)) != _occ("IFSelect").IFSelect_ReturnStatus.IFSelect_RetDone:
        raise Stop(EXIT_UNREADABLE)
    reader.TransferRoots()
    if reader.NbShapes() == 0:
        raise Stop(EXIT_UNREADABLE)
    return reader.OneShape()


def _mesh(shape, max_faces: int, max_triangles: int) -> tuple[array, array, float]:
    """Flat vertices (metres, Y up), triangles and the diagonal."""
    BRep_Tool = _occ("BRep").BRep_Tool
    topology = _occ("TopoDS")
    # OCP: the static casts hang off a TopoDS class; nanocct: they are functions of the module.
    to_face = getattr(getattr(topology, "TopoDS", None), "Face_s", None) or topology.Face
    abs_types = _occ("TopAbs").TopAbs_ShapeEnum
    reversed_face = _occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED
    faces = []
    explorer = _occ("TopExp").TopExp_Explorer(shape, abs_types.TopAbs_FACE)
    while explorer.More():
        faces.append(to_face(explorer.Current()))
        if len(faces) > max_faces:
            raise Stop(EXIT_TOO_COMPLEX)
        explorer.Next()
    if not faces:
        raise Stop(EXIT_UNREADABLE)
    box = _occ("Bnd").Bnd_Box()
    _occ("BRepBndLib").BRepBndLib.Add_s(shape, box)
    if box.IsVoid():
        raise Stop(EXIT_UNREADABLE)
    low, high = box.CornerMin(), box.CornerMax()
    diagonal = math.dist((low.X(), low.Y(), low.Z()), (high.X(), high.Y(), high.Z()))  # mm: readers convert to mm
    if not math.isfinite(diagonal) or diagonal <= 0 or diagonal > 1e6:
        raise Stop(EXIT_UNREADABLE)
    _occ("BRepMesh").BRepMesh_IncrementalMesh(shape, max(diagonal / 1500, 0.2), False, 0.5, False)

    vertices, triangles = array("d"), array("I")
    for face in faces:
        location = _occ("TopLoc").TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        if len(triangles) // 3 + mesh.NbTriangles() > max_triangles:
            raise Stop(EXIT_TOO_COMPLEX)
        transform = location.Transformation()
        first = len(vertices) // 3
        for i in range(1, mesh.NbNodes() + 1):
            p = mesh.Node(i).Transformed(transform)
            vertices.extend((p.X() / 1000, p.Z() / 1000, -p.Y() / 1000))  # CAD is Z up, glTF is Y up
        flip = face.Orientation() == reversed_face
        for i in range(1, mesh.NbTriangles() + 1):
            a, b, c = mesh.Triangle(i).Get()
            if flip:
                b, c = c, b
            triangles.extend((first + a - 1, first + b - 1, first + c - 1))
    if not triangles:
        raise Stop(EXIT_UNREADABLE)
    return vertices, triangles, diagonal / 1000


def levels(vertices: array, triangles: array, diagonal: float, budgets: list[int]) -> list[tuple[array, array]]:
    """One (vertices, triangles) per budget, finest first, each within its byte budget."""
    out: list[tuple[array, array]] = []
    v, t = vertices, triangles
    for share, budget in zip(_CELLS, budgets):
        cell = max(diagonal * share, diagonal * 1e-6)
        while True:
            made = cluster(v, t, cell)
            if not made[1]:  # smaller than one cell: keep what the finer level had
                made = (out[-1] if out else (v, t))
                break
            if glb_size(*made) <= budget:
                break
            cell = max(cell * 1.6, diagonal / 2000)
        if glb_size(*made) > budget:
            raise Stop(EXIT_TOO_COMPLEX)
        out.append(made)
        v, t = made
    return out


def main(folder: str) -> int:
    work = Path(folder)
    options = json.loads((work / "options.json").read_text(encoding="utf-8"))
    try:
        _limit(options["memory_mb"], options["cpu_s"])
        if kernel_name() is None:
            return EXIT_UNAVAILABLE
        shape = _read(work / f"source.{options['format']}", options["format"])
        vertices, triangles, diagonal = _mesh(shape, options["max_faces"], options["max_triangles"])
        size_mm = [round((max(vertices[k::3]) - min(vertices[k::3])) * 1000, 1) for k in range(3)]
        counts = []
        for i, (v, t) in enumerate(levels(vertices, triangles, diagonal, options["budgets"])):
            (work / f"lod{i}.glb").write_bytes(write_glb(v, t))
            counts.append(len(t) // 3)
        (work / "result.json").write_text(json.dumps({"triangles": counts, "size_mm": size_mm}), encoding="utf-8")
    except Stop as stop:
        return stop.code
    except MemoryError:
        return EXIT_TOO_COMPLEX
    except Exception:  # OCCT raises its own types on broken geometry
        return EXIT_UNREADABLE
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
