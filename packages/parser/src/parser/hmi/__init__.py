"""HMI alarms (brief 91): alarm configuration exports -> alarm map, alarm word decoding, alarm history logs.

Read-only copies of HMI exports. Fixed rules, no AI. XML through defusedxml only.
"""
from .config import detect_config_format, parse_alarm_config, parse_factorytalk_alarm_xml, parse_tabular_alarm_list
from .decode import AlarmWordDecoder, active_numbers
from .log import alarm_intervals, parse_alarm_log
from .model import (
    MAX_ALARMS, MAX_BIT, MAX_LOG_ROWS, MAX_NUMBER, MAX_TAG, MAX_TEXT, TRIGGERS, AlarmDef, AlarmInterval, AlarmLog,
    AlarmLogEntry, AlarmMapResult, HmiParseError,
)

__all__ = [
    "AlarmDef", "AlarmInterval", "AlarmLog", "AlarmLogEntry", "AlarmMapResult", "AlarmWordDecoder", "HmiParseError",
    "MAX_ALARMS", "MAX_BIT", "MAX_LOG_ROWS", "MAX_NUMBER", "MAX_TAG", "MAX_TEXT", "TRIGGERS", "active_numbers",
    "alarm_intervals", "detect_config_format", "parse_alarm_config", "parse_alarm_log", "parse_factorytalk_alarm_xml",
    "parse_tabular_alarm_list",
]
