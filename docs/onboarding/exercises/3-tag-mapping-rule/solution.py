import re

RULES = [
    (re.compile(r"(?i)good[_ ]?(cnt|count|qty)"), "good_count"),
    (re.compile(r"(?i)^rej(ect)?[_ ]?(cnt|count|qty)$"), "reject_count"),
    (re.compile(r"(?i)fault[_ ]?(code|no)"), "fault_code"),
    (re.compile(r"(?i)(run[_ ]?)?state|status$"), "run_state"),
    (re.compile(r"(?i)speed|rpm"), "speed"),
]


def suggest_role(tag: str):
    last = tag.split(".")[-1]
    for pattern, role in RULES:
        if pattern.search(last):
            return role
    return None
