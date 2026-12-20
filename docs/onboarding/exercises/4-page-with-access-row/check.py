import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import load  # noqa: E402

m = load(__file__)


def test_the_first_day_page_exists_with_a_title():
    assert m.PAGES.get("/first-day") == "First day"


def test_every_page_has_an_access_row_with_real_roles():
    for route in m.PAGES:
        assert route in m.ACCESS, f"{route} has no access row"
        assert m.ACCESS[route], f"{route} would be invisible to everyone"
        assert set(m.ACCESS[route]) <= set(m.ROLES)


def test_no_access_row_without_a_page():
    assert set(m.ACCESS) <= set(m.PAGES)


def test_every_page_is_linked_from_somewhere():
    assert set(m.PAGES) <= m.reachable("/"), sorted(set(m.PAGES) - m.reachable("/"))


def test_links_only_point_at_pages_that_exist():
    assert all(a in m.PAGES and b in m.PAGES for a, b in m.LINKS)
