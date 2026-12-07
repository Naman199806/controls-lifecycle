"""Synthetic file builders for the robustness suite. Nothing here comes from a real plant."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import quoteattr  # escaping only; parsing always goes through defusedxml

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def l5x_module(name: str, catalog: str | None, parent: str, *, slot: str | None = None,
               ip: str | None = None, major: str = "1", minor: str = "1", vendor: str = "1",
               config_bytes: int = 0) -> str:
    cat = f" CatalogNumber={quoteattr(catalog)}" if catalog is not None else ""
    ports = []
    if slot is not None:
        ports.append(f'<Port Id="1" Address={quoteattr(slot)} Type="ICP" Upstream="true"/>')
    if ip is not None:
        ports.append(f'<Port Id="2" Address={quoteattr(ip)} Type="Ethernet" Upstream="true"/>')
    return (
        f'<Module Name={quoteattr(name)}{cat} Vendor={quoteattr(vendor)} Major={quoteattr(major)}'
        f' Minor={quoteattr(minor)} ParentModule={quoteattr(parent)} ParentModPortId="1"'
        f' Inhibited="false"><EKey State="CompatibleModule"/><Ports>{"".join(ports)}</Ports>'
        f"{_communications(config_bytes)}</Module>"
    )


def _communications(config_bytes: int) -> str:
    """Connection and config tag data like Studio 5000 writes (L5K-style hex words + decorated data)."""
    if not config_bytes:
        return ""
    words = " ".join("16#0000_0000" for _ in range(config_bytes // 26))
    members = "".join(f'<DataValueMember Name="Pt{i:02d}Filter" DataType="SINT" Radix="Decimal" Value="0"/>'
                      for i in range(config_bytes // 160))
    return (
        '<Communications CommMethod="536870913"><ConfigTag ConfigSize="400" ExternalAccess="Read/Write">'
        f'<Data Format="L5K"><![CDATA[[{words}]]]></Data>'
        f'<Data Format="Decorated"><Structure DataType="AB:1756_DI:C:0">{members}</Structure></Data>'
        "</ConfigTag></Communications>"
    )


def l5x_document(modules: list[str], *, software_revision: str = "33.00",
                 processor: str = "1756-L83E", major: str = "33", minor: str = "11") -> str:
    local = (
        f'<Module Name="Local" CatalogNumber={quoteattr(processor)} Vendor="1" Major="{major}"'
        f' Minor="{minor}" ParentModule="Local" ParentModPortId="1" Inhibited="false">'
        '<EKey State="ExactMatch"/><Ports><Port Id="1" Address="0" Type="ICP" Upstream="false"/>'
        "</Ports></Module>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="{software_revision}"'
        ' TargetName="Synth" TargetType="Controller" ContainsContext="false">'
        f'<Controller Use="Target" Name="Synth" ProcessorType={quoteattr(processor)}'
        f' MajorRev="{major}" MinorRev="{minor}"><Modules>{local}{"".join(modules)}</Modules>'
        "</Controller></RSLogix5000Content>"
    )


def large_l5x(module_count: int, config_bytes: int = 0) -> bytes:
    """A controller with `module_count` modules spread over remote 17-slot chassis."""
    modules: list[str] = []
    chassis = 0
    while len(modules) < module_count:
        chassis += 1
        adapter = f"RIO_{chassis:04d}"
        modules.append(l5x_module(adapter, "1756-EN2TR/C", "Local",
                                  ip=f"10.{chassis // 250}.{chassis % 250}.10", major="11", minor="2"))
        for slot in range(1, 17):
            if len(modules) >= module_count:
                break
            modules.append(l5x_module(f"{adapter}_S{slot:02d}", "1756-IB16/A", adapter,
                                      slot=str(slot), major="3", minor="1", config_bytes=config_bytes))
    return l5x_document(modules[:module_count]).encode("utf-8")


def aml_element(name: str, *, order: str | None = None, fw: str | None = None, pos: str | None = None,
                ip: str | None = None, role: str = "DeviceItem", children: str = "",
                type_name: str | None = None) -> str:
    attrs = ""
    if order is not None:
        attrs += f'<Attribute Name="OrderNumber"><Value>{_text(order)}</Value></Attribute>'
    if fw is not None:
        attrs += f'<Attribute Name="FirmwareVersion"><Value>{_text(fw)}</Value></Attribute>'
    if pos is not None:
        attrs += f'<Attribute Name="PositionNumber"><Value>{_text(pos)}</Value></Attribute>'
    if type_name is not None:
        attrs += f'<Attribute Name="TypeName"><Value>{_text(type_name)}</Value></Attribute>'
    if ip is not None:
        attrs += (
            '<InternalElement Name="PROFINET interface" ID="if">'
            '<InternalElement Name="E1" ID="node">'
            f'<Attribute Name="NetworkAddress"><Value>{_text(ip)}</Value></Attribute>'
            "</InternalElement></InternalElement>"
        )
    return (
        f'<InternalElement Name={quoteattr(name)} ID={quoteattr("id-" + name)}>{attrs}'
        f'<RoleRequirements RefBaseRoleClassPath="AutomationProjectConfigurationRoleClassLib/{role}"/>'
        f"{children}</InternalElement>"
    )


def aml_document(body: str, *, namespace: bool = False, schema: str = "2.15", project: str = "Synth") -> str:
    ns = ' xmlns="http://www.dke.de/CAEX"' if namespace else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<CAEXFile FileName="synth.aml" SchemaVersion="{schema}"{ns}>'
        f'<InstanceHierarchy Name={quoteattr(project)}>{body}</InstanceHierarchy></CAEXFile>'
    )


def _text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def assert_normalized(devices) -> None:
    """Every Device carries a non-empty catalog number produced by normalize_catalog_number."""
    from parser import normalize_catalog_number

    for d in devices:
        assert d.catalog_number, d
        assert (d.catalog_number, d.series) == normalize_catalog_number(d.raw_catalog_number), d
        assert d.catalog_number == d.catalog_number.upper() and " " not in d.catalog_number, d
