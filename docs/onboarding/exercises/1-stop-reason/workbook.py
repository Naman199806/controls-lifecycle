"""Exercise 1 (SAMPLE data): the stop-reason list of a line. Edit this file, then run `make first-week N=1`."""

GROUPS = ("breakdown", "planned", "material", "quality")

# code, text, group, planned
STOP_REASONS = [
    ("F12", "Jam at infeed", "breakdown", False),
    ("F07", "Low air pressure", "breakdown", False),
    ("S01", "Operator break", "planned", True),
    ("S02", "Waiting for material", "material", False),
]


def reason_text(code: str) -> str:
    for c, text, _group, _planned in STOP_REASONS:
        if c == code:
            return text
    raise KeyError(f"unknown stop reason {code!r}")
