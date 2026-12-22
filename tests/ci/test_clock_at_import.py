"""Brief 320.2: tests never read the real clock at import."""
import check_test_clock as c


def test_repo_is_clean():
    assert c.find(c.ROOT) == []


def _found(tmp_path, source, extra=None):
    d = tmp_path / "tests"
    d.mkdir()
    (d / "test_x.py").write_text(source, encoding="utf-8")
    for name, text in (extra or {}).items():
        (d / name).write_text(text, encoding="utf-8")
    return c.find(tmp_path, files=["tests/test_x.py", *(f"tests/{n}" for n in (extra or {}))])


def test_module_level_now_today_and_time(tmp_path):
    src = "from datetime import date, datetime\nimport time\nA = datetime.now()\nB = date.today()\nC = time.time()\n"
    assert [line for _, line, _ in _found(tmp_path, src)] == [3, 4, 5]


def test_decorators_defaults_and_class_bodies_run_at_import(tmp_path):
    src = ("from datetime import datetime\nimport pytest\n"
           "@pytest.mark.parametrize('a', [datetime.now()])\ndef test_a(a): pass\n"
           "def f(now=datetime.utcnow()): pass\n"
           "class K:\n    at = datetime.today()\n")
    assert [line for _, line, _ in _found(tmp_path, src)] == [3, 5, 7]


def test_inside_functions_is_fine(tmp_path):
    src = ("from datetime import datetime\nimport dataclasses\n"
           "def test_a():\n    datetime.now()\n"
           "g = lambda: datetime.now()\n"
           "class K:\n    at: object = dataclasses.field(default_factory=lambda: datetime.now())\n")
    assert _found(tmp_path, src) == []


def test_the_script_entry_point_is_not_import(tmp_path):
    src = "import time\ndef main():\n    time.time()\nif __name__ == '__main__':\n    main()\n"
    assert _found(tmp_path, src) == []


def test_a_helper_that_reads_the_clock_counts_when_called_at_import(tmp_path):
    src = "import time\ndef tok():\n    return time.time()\ndef bearer():\n    return tok()\nA = bearer()\n"
    assert [line for _, line, _ in _found(tmp_path, src)] == [6]


def test_a_helper_imported_from_a_sibling_test_module_counts(tmp_path):
    extra = {"test_y.py": "import time\ndef tok():\n    return time.time()\n"}
    assert [line for _, line, _ in _found(tmp_path, "from test_y import tok\nA = tok()\n", extra)] == [2]
