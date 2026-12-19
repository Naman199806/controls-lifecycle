"""Tags map themselves (brief 281): suggest role mappings from a PLC program, confirm them with live values.

    from parser.tagmap import suggest_mappings, confirm_machine
"""
from parser.tagmap.confirm import Check, MachineCheck, confirm_machine
from parser.tagmap.model import ROLES, Candidate, Evidence, MachineSuggestion, MappingSuggestions, TagRecord
from parser.tagmap.score import Score, evaluate
from parser.tagmap.suggest import TagMapError, suggest_from_tags, suggest_mappings

__all__ = ["Candidate", "Check", "Evidence", "MachineCheck", "MachineSuggestion", "MappingSuggestions", "ROLES", "Score",
           "TagMapError", "TagRecord", "confirm_machine", "evaluate", "suggest_from_tags", "suggest_mappings"]
