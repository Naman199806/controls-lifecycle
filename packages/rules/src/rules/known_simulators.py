"""The simulators and emulators we know by name (brief 377). The one list; each entry says where its name comes from.

A source that names itself as one of these reads as "simulator" in "Test on one machine". Nothing else is guessed:
any other source shows its own name. An entry is added only with a public page or a file that shows the exact words.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class Simulator:
    name: str
    source: str                                  # where the words below are shown
    marks: tuple[tuple[str, str], ...]           # (identity field, lower-case words it contains)


_OPC_PLC = "https://raw.githubusercontent.com/Azure-Samples/iot-edge-opc-plc/main/src/PlcServer.cs"

KNOWN = (
    Simulator("Racklore plant simulator (OPC UA)", "services/plantsim/src/plantsim/servers/opcua.py",
              (("namespaces", "urn:plantsim:"),)),
    Simulator("Racklore plant simulator (MQTT)", "services/plantsim/src/plantsim/servers/mqtt.py",
              (("nodes", "synthplant/"),)),
    Simulator("Microsoft OPC PLC simulator", _OPC_PLC,
              (("product_uri", "github.com/azure-samples/iot-edge-opc-plc"), ("product", "iot edge opc ua plc"),
               ("namespaces", "microsoft.com/opc/opcplc"))),
    Simulator("Prosys OPC UA Simulation Server",
              "https://downloads.prosysopc.com/opcua/apps/JavaServer/dist/5.6.0-6/"
              "Prosys_OPC_UA_Simulation_Server_UserManual.pdf",
              (("product", "prosys opc ua simulation server"),)),
    Simulator("opcua-asyncio example server",
              "https://raw.githubusercontent.com/FreeOpcUa/opcua-asyncio/master/examples/server-minimal.py",
              (("namespaces", "examples.freeopcua.github.io"),)),
)


def match(identity: Optional[Mapping[str, Any]]) -> Optional[Simulator]:
    """The known simulator this identity names, or None."""
    for sim in KNOWN:
        for field, words in sim.marks:
            got = (identity or {}).get(field)
            for text in got if isinstance(got, list) else [got]:
                if isinstance(text, str) and words in text.lower():
                    return sim
    return None


__all__ = ["KNOWN", "Simulator", "match"]
