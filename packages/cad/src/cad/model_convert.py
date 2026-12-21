"""STEP / IGES machine models to light GLB levels of detail (brief 314).

The source file is untrusted and is only read. It is checked here (size, first line), then Open CASCADE opens it in
a child process (``cad.model_child``) with a time limit and, on Linux, a memory limit, so a hostile or huge model
ends that process and not the worker. The child gets none of the worker's secrets in its environment.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePath

from cad.errors import (CadBuildUnavailable, CadModelTimeout, CadModelTooComplex, CadModelTooLarge,
                        CadModelUnreadable, CadModelUnsupported)

MAX_MODEL_BYTES = 25 * 1024 * 1024
TIMEOUT_S = 90  # under the worker's soft time limit (120 s), so the job can still record why it failed
MEMORY_MB = 1024
MAX_FACES = 50_000
MAX_TRIANGLES = 1_500_000
# Bytes of each level of detail, finest first. Together they are the "under 5 MB per machine" of the brief.
LOD_BUDGETS = (3_500_000, 1_200_000, 300_000)

FORMATS = {".step": "step", ".stp": "step", ".iges": "iges", ".igs": "iges"}
EXIT_UNAVAILABLE, EXIT_UNREADABLE, EXIT_TOO_COMPLEX = 3, 4, 5
_KEEP_ENV = ("PATH", "PYTHONPATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LD_LIBRARY_PATH",
             "LANG")


@dataclass(frozen=True)
class Lod:
    glb: bytes
    triangles: int


@dataclass(frozen=True)
class ConvertedModel:
    lods: tuple[Lod, ...]                   # finest first
    size_mm: tuple[float, float, float]     # width, height, depth


def check_model_source(filename: str, data: bytes) -> str:
    """``"step"`` or ``"iges"``, or a CadModel* error. Cheap: run it before storing or queueing anything."""
    fmt = FORMATS.get(PurePath(filename).suffix.lower())
    if len(data) > MAX_MODEL_BYTES:
        raise CadModelTooLarge(f"The model is over {MAX_MODEL_BYTES // (1024 * 1024)} MB. Export a simplified "
                               "model (outer shell, no fasteners) and upload that.")
    if fmt == "step" and data[:200].lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"ISO-10303-21;"):
        return fmt
    if fmt == "iges":
        first = data[:100].split(b"\n", 1)[0].rstrip(b"\r")
        if len(first) >= 73 and first[72:73] == b"S":
            return fmt
    raise CadModelUnsupported("Upload a STEP (.step, .stp) or IGES (.igs, .iges) text file.")


# Open CASCADE bindings: build123d 0.11+ installs ``nanocct``, older releases ``OCP``. Same module and class names.
_KERNELS = ("nanocct", "OCP")


def kernel_name() -> str | None:
    return next((name for name in _KERNELS if importlib.util.find_spec(name)), None)


def kernel_available() -> bool:
    return kernel_name() is not None


def convert_model(filename: str, data: bytes, *, timeout_s: float = TIMEOUT_S, memory_mb: int = MEMORY_MB,
                  max_faces: int = MAX_FACES, max_triangles: int = MAX_TRIANGLES,
                  command: list[str] | None = None) -> ConvertedModel:
    """Convert one model in a limited child process. ``command`` replaces the child (tests)."""
    fmt = check_model_source(filename, data)
    command = command or [sys.executable, "-P", "-m", "cad.model_child"]
    env = {k: os.environ[k] for k in _KEEP_ENV if k in os.environ}
    env["OPENBLAS_NUM_THREADS"] = env["OMP_NUM_THREADS"] = "1"
    with tempfile.TemporaryDirectory(prefix="cad-model-") as tmp:
        work = Path(tmp)
        (work / f"source.{fmt}").write_bytes(data)
        options = {"format": fmt, "memory_mb": memory_mb, "cpu_s": int(timeout_s) + 10, "max_faces": max_faces,
                   "max_triangles": max_triangles, "budgets": list(LOD_BUDGETS)}
        (work / "options.json").write_text(json.dumps(options), encoding="utf-8")
        try:
            code = subprocess.run([*command, str(work)], cwd=work, env=env, timeout=timeout_s,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        except subprocess.TimeoutExpired:
            raise CadModelTimeout(f"Converting took more than {int(timeout_s)} s and was stopped. "
                                  "Upload a simplified model.") from None
        if code == EXIT_UNAVAILABLE:
            raise CadBuildUnavailable("Model conversion is not installed on this server.")
        if code == EXIT_UNREADABLE:
            raise CadModelUnreadable("No surfaces could be read from the file. Export it again as STEP (AP214).")
        if code != 0:  # over a limit, killed for memory or CPU, or a crash inside the kernel
            raise CadModelTooComplex("The model is too complex to convert. Upload a simplified model.")
        meta = json.loads((work / "result.json").read_text(encoding="utf-8"))
        lods = tuple(Lod((work / f"lod{i}.glb").read_bytes(), n) for i, n in enumerate(meta["triangles"]))
    return ConvertedModel(lods=lods, size_mm=tuple(meta["size_mm"]))
