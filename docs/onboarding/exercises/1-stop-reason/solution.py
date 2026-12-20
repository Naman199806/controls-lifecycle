GROUPS = ("breakdown", "planned", "material", "quality")

STOP_REASONS = [
    ("F12", "Jam at infeed", "breakdown", False),
    ("F07", "Low air pressure", "breakdown", False),
    ("S01", "Operator break", "planned", True),
    ("S02", "Waiting for material", "material", False),
    ("S05", "Changeover", "planned", True),
]


def reason_text(code: str) -> str:
    for c, text, _group, _planned in STOP_REASONS:
        if c == code:
            return text
    raise KeyError(f"unknown stop reason {code!r}")
