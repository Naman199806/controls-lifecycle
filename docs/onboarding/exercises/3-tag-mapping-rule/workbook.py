"""Exercise 3 (SAMPLE data): suggest a signal role from a PLC tag name. Edit this file, then run `make first-week N=3`.

A suggestion only proposes a role; an engineer confirms the signal map. The collector READS the tag, it never writes it.
"""
import re

# First matching rule wins. (pattern, role)
RULES = [
    (re.compile(r"(?i)good[_ ]?(cnt|count|qty)"), "good_count"),
    (re.compile(r"(?i)fault[_ ]?(code|no)"), "fault_code"),
    (re.compile(r"(?i)(run[_ ]?)?state|status$"), "run_state"),
    (re.compile(r"(?i)speed|rpm"), "speed"),
]


def suggest_role(tag: str):
    """The role for this tag name, or None when no rule is sure."""
    last = tag.split(".")[-1]
    for pattern, role in RULES:
        if pattern.search(last):
            return role
    return None
