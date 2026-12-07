"""Registry of file types the ingest API accepts.

Adding a parser = one line in REGISTRY (extension -> handler).
A handler takes the raw bytes and returns an IngestResponse, or raises
ParserError (-> 422) / NotImplementedYet (-> 501).
"""

from __future__ import annotations

from typing import Callable

from parser import L5XParseError, parse_l5x

from .schemas import ControllerOut, DeviceOut, IngestResponse


class ParserError(Exception):
    """The file was the right type but could not be parsed."""


class WrongContent(Exception):
    """Extension and content disagree (e.g. a .L5X that is not XML)."""


class NotImplementedYet(Exception):
    pass


def _l5x(data: bytes) -> IngestResponse:
    head = data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    if head != b"<":
        raise WrongContent("File has an .L5X extension but does not contain XML")
    try:
        res = parse_l5x(data)
    except L5XParseError as exc:
        raise ParserError(str(exc)) from exc
    except Exception as exc:  # defusedxml rejections (entities, DTDs) and anything unexpected
        raise ParserError(f"Could not parse L5X: {type(exc).__name__}: {exc}") from exc
    return IngestResponse(
        source_type="l5x",
        controller=ControllerOut(
            name=res.controller_name,
            processor_type=res.processor_type,
            firmware=res.controller_firmware,
        ),
        devices=[DeviceOut(**d.to_dict()) for d in res.devices],
        warnings=list(res.warnings),
    )


def _pending(data: bytes) -> IngestResponse:
    raise NotImplementedYet("parser not merged yet")


Handler = Callable[[bytes], IngestResponse]

REGISTRY: dict[str, Handler] = {
    ".l5x": _l5x,
    ".aml": _pending,
    ".csv": _pending,
}
