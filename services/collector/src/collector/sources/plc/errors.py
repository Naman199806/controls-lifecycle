from __future__ import annotations

from collector.errors import CollectorError


class PlcError(CollectorError):
    code = "COLLECTOR_PLC_ERROR"


class PlcUnreachable(PlcError):
    code = "COLLECTOR_PLC_UNREACHABLE"


class PlcBadAddress(PlcError):
    code = "COLLECTOR_PLC_BAD_ADDRESS"


class PlcProtocolError(PlcError):
    code = "COLLECTOR_PLC_PROTOCOL"
