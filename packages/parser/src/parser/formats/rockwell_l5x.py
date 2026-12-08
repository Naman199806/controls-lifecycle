"""Parse Rockwell Studio 5000 / RSLogix 5000 L5X exports into device records.

An L5X file is XML. We read the controller and every module in its I/O tree:
catalog number, firmware revision (major/minor), parent module, slot and network
address. Program logic is ignored here: only hardware metadata is extracted.

L5X files come from customers, so they are parsed with defusedxml to block
XML entity attacks.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device  # re-exported for compatibility
from parser.core.errors import AppError

ROCKWELL_VENDOR_ID = "1"
_LEADING = "\ufeff \t\r\n"  # BOM and blank space a pasted XML string may start with


class L5XParseError(AppError, ValueError):
    """Raised when a file is not a readable L5X export."""
    code = "PARSER_L5X_INVALID"



@dataclass
class L5XResult:
    controller_name: str
    processor_type: Optional[str]
    controller_firmware: Optional[str]
    software_revision: Optional[str]
    devices: list[Device] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["devices"] = [d.to_dict() for d in self.devices]
        return data


def _firmware(major: Optional[str], minor: Optional[str]) -> Optional[str]:
    if not major:
        return None
    if minor is None or minor == "":
        return major
    # Rockwell writes minor revisions as numbers; show them zero-padded like the UI (20.011)
    # isdecimal, not isdigit: "²".isdigit() is True but int("²") raises
    return f"{int(major)}.{int(minor):03d}" if minor.isdecimal() and major.isdecimal() else f"{major}.{minor}"


def _vendor_name(vendor_id: Optional[str]) -> str:
    if vendor_id == ROCKWELL_VENDOR_ID or vendor_id is None:
        return "Rockwell Automation"
    return f"vendor:{vendor_id}"


def parse_l5x(source: str | Path | bytes) -> L5XResult:
    """Parse an L5X export from a path, XML string or bytes."""
    try:
        if isinstance(source, str) and source.lstrip(_LEADING).startswith("<"):
            # Text may carry a BOM or leading blank lines (copy/paste); expat refuses both
            root = ET.fromstring(source.lstrip(_LEADING))
        elif isinstance(source, (str, Path)):
            root = ET.parse(str(source)).getroot()
        else:
            root = ET.fromstring(source)
    except DefusedXmlException as exc:
        raise L5XParseError(f"Refused unsafe XML: {exc}") from exc
    except ET.ParseError as exc:  # type: ignore[attr-defined]
        raise L5XParseError(f"Not valid XML: {exc}") from exc
    except (OSError, ValueError, LookupError) as exc:  # missing file, bad path, unknown encoding declaration
        raise L5XParseError(f"Cannot read L5X file: {exc}") from exc

    if root.tag != "RSLogix5000Content":
        raise L5XParseError(f"Unexpected root element <{root.tag}>; expected <RSLogix5000Content>")

    controller = root.find("Controller")
    if controller is None:
        raise L5XParseError("No <Controller> element; export the whole controller, not a single routine")

    result = L5XResult(
        controller_name=controller.get("Name", ""),
        processor_type=controller.get("ProcessorType"),
        controller_firmware=_firmware(controller.get("MajorRev"), controller.get("MinorRev")),
        software_revision=root.get("SoftwareRevision"),
    )

    modules = controller.find("Modules")
    if modules is None:
        result.warnings.append("No <Modules> section found; only the controller was recorded")
        if result.processor_type:
            base, series = normalize_catalog_number(result.processor_type)
            result.devices.append(Device(
                name=result.controller_name, catalog_number=base, series=series,
                raw_catalog_number=result.processor_type, vendor="Rockwell Automation",
                firmware=result.controller_firmware, parent=None, slot=None, address=None,
                keying=None, is_controller=True,
            ))
        return result

    for module in modules.findall("Module"):
        raw_catalog = module.get("CatalogNumber", "")
        if not raw_catalog.strip():
            result.warnings.append(f"Module '{module.get('Name')}' has no catalog number; skipped")
            continue
        base, series = normalize_catalog_number(raw_catalog)

        slot: Optional[int] = None
        address: Optional[str] = None
        ports = module.find("Ports")
        if ports is not None:
            for port in ports.findall("Port"):
                port_address = port.get("Address")
                if not port_address:
                    continue
                if port.get("Upstream") == "true":
                    # The upstream port says where this module sits on its parent
                    if port_address.isdecimal():
                        slot = int(port_address)
                    else:
                        address = port_address
                elif port.get("Type") == "Ethernet":
                    address = port_address

        ekey = module.find("EKey")
        name = module.get("Name", "")
        parent = module.get("ParentModule")
        is_controller = name == "Local" and parent == "Local"

        result.devices.append(Device(
            name=result.controller_name if is_controller else name,
            catalog_number=base,
            series=series,
            raw_catalog_number=raw_catalog,
            vendor=_vendor_name(module.get("Vendor")),
            firmware=_firmware(module.get("Major"), module.get("Minor")),
            parent=None if is_controller else parent,
            slot=slot,
            address=address,
            keying=ekey.get("State") if ekey is not None else None,
            inhibited=module.get("Inhibited") == "true",
            is_controller=is_controller,
        ))

    return result
