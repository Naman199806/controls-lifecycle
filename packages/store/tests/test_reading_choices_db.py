"""Brief 394: the kept choice, per company and file format."""
from store import reading_choices


def test_a_choice_is_kept_per_format_and_per_company(a, b):
    with a() as s:
        assert reading_choices.get(s, "t394:wo") == (None, None)
        reading_choices.save(s, "t394:wo", decimal=",")
        reading_choices.save(s, "t394:wo", date_order="day_first")
        reading_choices.save(s, "t394:wo")
    with a() as s:
        assert reading_choices.get(s, "t394:wo") == (",", "day_first")
        assert reading_choices.get(s, "t394:other") == (None, None)
    with b() as s:
        assert reading_choices.get(s, "t394:wo") == (None, None)
