"""Pick the PLC program out of a job run's ZIP. The ZIP is untrusted: bounded entries and sizes, read
in memory only (nothing is written to disk, so entry paths never matter)."""
from __future__ import annotations

import io
import zipfile
from typing import Optional

from .errors import CopiaInvalidResponse, CopiaLimitError
from .models import ProgramFile

PROGRAM_EXTENSIONS = (".l5x",)           # what our PLC change tracking parses (parser.diff_logic)
MAX_ENTRIES = 5000
MAX_PROGRAM_BYTES = 30 * 1024 * 1024     # same cap as a program upload
MAX_RATIO = 200                          # uncompressed / compressed, per entry (zip bomb guard)


def extract_program(zip_bytes: bytes) -> tuple[Optional[ProgramFile], list[str]]:
    """(the first L5X by name, every file name in the archive). (None, names) when there is no L5X."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except (zipfile.BadZipFile, ValueError):
        raise CopiaInvalidResponse("Copia job run files are not a ZIP archive") from None
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_ENTRIES:
        raise CopiaLimitError("the backup has more files than one sync reads", details={"max_entries": MAX_ENTRIES})
    names = sorted(i.filename for i in infos)
    programs = sorted((i for i in infos if i.filename.lower().endswith(PROGRAM_EXTENSIONS)), key=lambda i: i.filename)
    if not programs:
        return None, names
    info = programs[0]
    if info.file_size > MAX_PROGRAM_BYTES or info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise CopiaLimitError("the program file in the backup is too large", details={"max_bytes": MAX_PROGRAM_BYTES})
    try:
        with zf.open(info) as fh:
            data = fh.read(MAX_PROGRAM_BYTES + 1)
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError):
        raise CopiaInvalidResponse("the program file in the backup could not be read") from None
    if len(data) > MAX_PROGRAM_BYTES:
        raise CopiaLimitError("the program file in the backup is too large", details={"max_bytes": MAX_PROGRAM_BYTES})
    return ProgramFile(filename=info.filename.rsplit("/", 1)[-1], data=data), names


__all__ = ["MAX_PROGRAM_BYTES", "PROGRAM_EXTENSIONS", "extract_program"]
