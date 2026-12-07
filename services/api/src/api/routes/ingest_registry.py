"""Registry of file types the ingest API accepts.

Adding a parser = one line in REGISTRY (extension -> handler).
A handler takes the raw bytes and returns an IngestResponse, or raises
ParserError (-> 422) / NotImplementedYet (-> 501).
"""

from __future__ import annotations

from typing import Callable

from parser import (
    AMLParseError,
    GXParseError,
    L5XParseError,
    parse_aml,
    parse_gxworks_csv,
    parse_l5x,
)

from ..schemas import ControllerOut, DeviceOut, IngestResponse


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


def _controller(devices) -> ControllerOut:
    cpu = next((d for d in devices if d.is_controller), None)
    if cpu is None:
        return ControllerOut(name="Unknown controller")
    return ControllerOut(name=cpu.name, processor_type=cpu.catalog_number, firmware=cpu.firmware)


def _aml(data: bytes) -> IngestResponse:
    if data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] != b"<":
        raise WrongContent("File has an .aml extension but does not contain XML")
    try:
        res = parse_aml(data)
    except AMLParseError as exc:
        raise ParserError(str(exc)) from exc
    except Exception as exc:
        raise ParserError(f"Could not parse AML: {type(exc).__name__}: {exc}") from exc
    return IngestResponse(
        source_type="aml",
        controller=_controller(res.devices),
        devices=[DeviceOut(**d.to_dict()) for d in res.devices],
        warnings=list(res.warnings),
    )


def _gxworks(data: bytes) -> IngestResponse:
    # .csv is GX Works module configuration for now; storeroom CSVs get their own endpoint.
    try:
        res = parse_gxworks_csv(data)
    except GXParseError as exc:
        raise ParserError(str(exc)) from exc
    except Exception as exc:
        raise ParserError(f"Could not parse GX Works CSV: {type(exc).__name__}: {exc}") from exc
    return IngestResponse(
        source_type="gxworks_csv",
        controller=_controller(res.devices),
        devices=[DeviceOut(**d.to_dict()) for d in res.devices],
        warnings=list(res.warnings),
    )


Handler = Callable[[bytes], IngestResponse]

REGISTRY: dict[str, Handler] = {
    ".l5x": _l5x,
    ".aml": _aml,
    ".csv": _gxworks,
}
