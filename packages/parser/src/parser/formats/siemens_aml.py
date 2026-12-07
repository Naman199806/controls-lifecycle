"""Siemens AutomationML (CAEX) parser.

Reads the AML file TIA Portal writes with "Export CAx data" and returns the
hardware configuration as shared ``parser.formats.rockwell_l5x.Device`` objects.

Read-only: this module only parses a file. Untrusted XML goes through
``defusedxml`` so entity expansion and external entities are refused.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device
from parser.core.errors import AppError

Element = Any  # defusedxml returns stdlib Elements; no xml.etree import here

VENDOR = "Siemens"

# CAEX child elements of an InternalElement that we know and skip quietly.
_KNOWN_CHILDREN = {
    "Attribute",
    "InternalElement",
    "RoleRequirements",
    "SupportedRoleClass",
    "ExternalInterface",
    "InternalLink",
    "Description",
    "Version",
    "Revision",
    "Copyright",
    "AdditionalInformation",
    "SourceObjectInformation",
    "MappingObject",
    "Communication",
}
_ADDRESS_ATTRS = ("NetworkAddress", "IPAddress")
# TIA exports nest about ten levels deep. The walk is recursive, so anything far deeper is
# refused with AMLParseError rather than letting Python raise RecursionError.
MAX_DEPTH = 200
_LEADING = "\ufeff \t\r\n"  # BOM and blank space a pasted XML string may start with

Source = Union[str, bytes, Path]


class AMLParseError(AppError, ValueError):
    """Input is not a readable CAEX / AutomationML document."""
    code = "PARSER_AML_INVALID"


@dataclass
class AMLResult:
    project_name: Optional[str]
    devices: list[Device] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["devices"] = [d.to_dict() for d in self.devices]
        return data


def _local(tag: object) -> str:
    """Tag name without its namespace (CAEX 3.0 uses a default namespace)."""
    if not isinstance(tag, str):  # comments / processing instructions
        return ""
    return tag.rsplit("}", 1)[-1]


def _children(el: Element, name: str) -> Iterator[Element]:
    return (c for c in el if _local(c.tag) == name)


def _attributes(el: Element) -> dict[str, str]:
    """Direct ``<Attribute Name=..><Value>..</Value>`` children as a dict."""
    out: dict[str, str] = {}
    for attr in _children(el, "Attribute"):
        name = attr.get("Name")
        if not name:
            continue
        value = next(_children(attr, "Value"), None)
        out[name] = (value.text or "").strip() if value is not None else ""
    return out


def _role_paths(el: Element) -> list[str]:
    paths = []
    for tag in ("RoleRequirements", "SupportedRoleClass"):
        for rr in _children(el, tag):
            path = rr.get("RefBaseRoleClassPath") or rr.get("RefRoleClassPath")
            if path:
                paths.append(path)
    return paths


def _load(source: Source) -> Element:
    try:
        if isinstance(source, str) and source.lstrip(_LEADING).startswith("<"):
            # Text may carry a BOM or leading blank lines (copy/paste); expat refuses both
            root = ET.fromstring(source.lstrip(_LEADING))
        elif isinstance(source, (str, Path)):
            root = ET.parse(str(source)).getroot()
        else:
            root = ET.fromstring(source)
    except DefusedXmlException as exc:
        raise AMLParseError(f"Refused unsafe XML: {exc}") from exc
    except ET.ParseError as exc:  # type: ignore[attr-defined]
        raise AMLParseError(f"Not valid XML: {exc}") from exc
    except (OSError, ValueError) as exc:  # missing file, bad path (NUL byte, too long)
        raise AMLParseError(f"Cannot read AML file: {exc}") from exc
    if _local(root.tag) != "CAEXFile":
        raise AMLParseError(
            f"Unexpected root element <{_local(root.tag)}>; expected <CAEXFile>"
        )
    return root


def _order_number(attrs: dict[str, str]) -> tuple[Optional[str], Optional[str]]:
    """Return (raw order number, firmware from TypeIdentifier) or (None, None).

    TIA Portal writes either ``OrderNumber`` or a ``TypeIdentifier`` such as
    ``OrderNumber:6ES7 522-1BL01-0AB0/V1.1``.
    """
    if attrs.get("OrderNumber", "").strip():
        return attrs["OrderNumber"].strip(), None
    type_id = attrs.get("TypeIdentifier", "").strip()
    if type_id.startswith("OrderNumber:"):
        rest = type_id[len("OrderNumber:"):].strip()
        number, _, fw = rest.partition("/")
        return (number.strip() or None), (fw.strip() or None)
    return None, None


def _is_controller(catalog: str, markers: list[str]) -> bool:
    """Deterministic CPU rule (brief 01, Siemens order-number families).

    Source: Siemens SIMATIC order-number scheme. 6ES7 51x is the S7-1500 /
    ET 200SP CPU family; 6ES7 3xx (S7-300), 4xx (S7-400) and 5xx (S7-1500)
    also contain I/O and comms modules, so those count only when the name,
    type name or role class says "CPU".
    """
    if catalog.startswith("6ES751"):
        return True
    if catalog.startswith(("6ES73", "6ES74", "6ES75")):
        return any("CPU" in m.upper() for m in markers)
    return False


def _is_rack(el: Element, attrs: dict[str, str]) -> bool:
    if any(p.rsplit("/", 1)[-1].lower() == "rack" for p in _role_paths(el)):
        return True
    return attrs.get("TypeName", "").lower() in {"rack", "rail"}


def _find_address(el: Element, depth: int = 0) -> Optional[str]:
    """IP from the element, a <Communication> child, or a non-device
    descendant such as a PROFINET interface node."""
    if depth > MAX_DEPTH:
        return None  # the walk raises AMLParseError when it gets this deep
    attrs = _attributes(el)
    for key in _ADDRESS_ATTRS:
        if attrs.get(key):
            return attrs[key]
    for comm in _children(el, "Communication"):
        comm_attrs = _attributes(comm)
        for key in _ADDRESS_ATTRS:
            if comm_attrs.get(key):
                return comm_attrs[key]
    for child in _children(el, "InternalElement"):
        child_attrs = _attributes(child)
        if _order_number(child_attrs)[0]:
            continue  # another device; its address is its own
        found = _find_address(child, depth + 1)
        if found:
            return found
    return None


class _Walker:
    def __init__(self) -> None:
        self.devices: list[Device] = []
        self.warnings: list[str] = []

    def walk(self, el: Element, parent: Optional[str], path: str, depth: int = 0) -> None:
        if depth > MAX_DEPTH:
            raise AMLParseError(
                f"InternalElement nesting deeper than {MAX_DEPTH} levels at {path}",
                details={"max_depth": MAX_DEPTH},
            )
        name = el.get("Name") or el.get("ID") or "<unnamed>"
        here = f"{path}/{name}"
        attrs = _attributes(el)

        for child in el:
            tag = _local(child.tag)
            if tag and tag not in _KNOWN_CHILDREN:
                self.warnings.append(f"{here}: skipped unknown element <{tag}>")

        next_parent = parent
        raw, fw_from_type = _order_number(attrs)
        if "OrderNumber" in attrs and not raw:
            self.warnings.append(f"{here}: empty OrderNumber, not treated as a device")
        if raw:
            self.devices.append(self._device(el, name, here, attrs, raw, fw_from_type, parent))
            next_parent = name
        elif _is_rack(el, attrs):
            next_parent = name

        for child in _children(el, "InternalElement"):
            self.walk(child, next_parent, here, depth + 1)

    def _device(
        self,
        el: Element,
        name: str,
        here: str,
        attrs: dict[str, str],
        raw: str,
        fw_from_type: Optional[str],
        parent: Optional[str],
    ) -> Device:
        catalog, series = normalize_catalog_number(raw)
        slot: Optional[int] = None
        pos = attrs.get("PositionNumber", "")
        if pos:
            try:
                slot = int(pos)
            except ValueError:
                self.warnings.append(f"{here}: PositionNumber {pos!r} is not an integer")
        markers = [name, attrs.get("TypeName", ""), *_role_paths(el)]
        return Device(
            name=name,
            catalog_number=catalog,
            series=series,
            raw_catalog_number=raw,
            vendor=VENDOR,
            firmware=attrs.get("FirmwareVersion") or fw_from_type,
            parent=parent,
            slot=slot,
            address=_find_address(el),
            keying=None,
            is_controller=_is_controller(catalog, markers),
        )


def parse_aml(source: Source) -> AMLResult:
    """Parse a TIA Portal AML export from a path, XML string or bytes."""
    root = _load(source)

    hierarchies = list(_children(root, "InstanceHierarchy"))
    project_name: Optional[str] = None
    for info in _children(root, "SourceDocumentInformation"):
        project_name = info.get("ProjectTitle") or project_name
    if project_name is None and hierarchies:
        project_name = hierarchies[0].get("Name")

    walker = _Walker()
    if not hierarchies:
        walker.warnings.append("No <InstanceHierarchy> found; no devices read")
    for ih in hierarchies:
        ih_name = ih.get("Name") or "<unnamed>"
        for child in ih:
            tag = _local(child.tag)
            if tag == "InternalElement":
                walker.walk(child, None, ih_name)
            elif tag and tag not in {"Description", "Version", "Revision", "Copyright", "AdditionalInformation"}:
                walker.warnings.append(f"{ih_name}: skipped unknown element <{tag}>")

    return AMLResult(project_name=project_name, devices=walker.devices, warnings=walker.warnings)
