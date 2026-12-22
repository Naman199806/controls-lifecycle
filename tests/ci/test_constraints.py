"""Brief 320.1: one constraints file with exact versions, used by every CI install and every image."""
import constraints as c


def test_repo_is_clean():
    assert c.check(c.ROOT) == []


def test_every_line_is_an_exact_pin():
    pins = c.pins(c.ROOT / "constraints.txt")
    assert pins["asyncua"] and all(int(v.split(".")[0]) < 3 for v in pins["asyncua"])


def _repo(tmp_path, pins="pytest==8.0.0\n", workflow="", dockerfile=None):
    (tmp_path / "constraints.txt").write_text(pins, encoding="utf-8")
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "x.yml").write_text(workflow, encoding="utf-8")
    if dockerfile is not None:
        (tmp_path / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return tmp_path


JOB = "jobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
SET = '      - run: echo "PIP_CONSTRAINT=$GITHUB_WORKSPACE/constraints.txt" >> "$GITHUB_ENV"\n'


def test_a_job_that_installs_without_the_file_is_named(tmp_path):
    out = c.check(_repo(tmp_path, workflow=JOB + "      - run: pip install pytest\n"))
    assert len(out) == 1 and "x.yml" in out[0] and "job a" in out[0]


def test_the_file_must_be_set_before_the_first_install(tmp_path):
    assert c.check(_repo(tmp_path, workflow=JOB + "      - run: pip install pytest\n" + SET))


def test_a_job_that_sets_it_first_passes(tmp_path):
    assert c.check(_repo(tmp_path, workflow=JOB + SET + "      - run: pip install pytest\n")) == []


def test_an_unpinned_package_is_named(tmp_path):
    out = c.check(_repo(tmp_path, workflow=JOB + SET + "      - run: pip install pytest leftpad\n"))
    assert any("leftpad" in x for x in out)


def test_words_in_a_message_are_not_packages(tmp_path):
    step = '      - run: pip install pytest || echo "pip install failed" >> broken.txt\n'
    assert c.check(_repo(tmp_path, workflow=JOB + SET + step)) == []


def test_a_range_in_the_file_is_refused(tmp_path):
    assert c.check(_repo(tmp_path, pins="pytest>=8\n"))


def test_an_image_that_installs_without_the_file_is_named(tmp_path):
    out = c.check(_repo(tmp_path, dockerfile="FROM python:3.12-slim\nRUN pip install pytest\n"))
    assert any("Dockerfile" in x for x in out)


def test_the_weekly_job_asks_for_newest_versions():
    wf = (c.ROOT / ".github" / "workflows" / "dependency-refresh.yml").read_text(encoding="utf-8")
    assert "cron" in wf and "constraints.py lock --upgrade" in wf and "gh issue" in wf
