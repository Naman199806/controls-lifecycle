"""Alarm and operator-event history from HMIs and SCADA, read-only (brief 282).

    opcua_ac      OPC UA Alarms & Conditions subscription
    ignition      Ignition alarm journal (SQL view)
    factorytalk   FactoryTalk Alarms and Events database (SQL, read-only login)
    wincc         WinCC / TIA alarm logging (SQL, or CSV archive via csv_export)
    csv           generic CSV alarm export

Nothing here acknowledges, shelves, enables or disables an alarm, writes a tag or changes a mode:
tests/alarms/test_no_writes.py scans the code and every reader's public surface.
"""
from collector.sources.alarms.csv_export import CsvAlarmSource
from collector.sources.alarms.model import AlarmEvent, AlarmSpec, rows_to_events
from collector.sources.alarms.opcua_ac import OpcuaAlarmSource
from collector.sources.alarms.sql_journal import (
    FACTORYTALK, IGNITION, PRESETS, WINCC, SqlAlarmSource, factorytalk_events, ignition_journal, wincc_alarm_log,
)

READ_ONLY_API = frozenset({"connect", "check", "close", "read_since", "start", "stop", "handle_condition", "drain", "kind"})
__all__ = ["AlarmEvent", "AlarmSpec", "CsvAlarmSource", "FACTORYTALK", "IGNITION", "OpcuaAlarmSource", "PRESETS",
           "READ_ONLY_API", "SqlAlarmSource", "WINCC", "factorytalk_events", "ignition_journal", "rows_to_events",
           "wincc_alarm_log"]
