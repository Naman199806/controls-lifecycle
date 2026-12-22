"""Brief 320.3: every Docker pull in CI is retried."""
import check_docker_pulls as d
import docker_images as img

JOB = "jobs:\n  a:\n    runs-on: ubuntu-latest\n"


def _check(tmp_path, body):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "x.yml").write_text(JOB + body, encoding="utf-8")
    return d.check(tmp_path)


def test_repo_is_clean():
    assert d.check(d.ROOT) == []


def test_service_containers_are_refused(tmp_path):
    assert _check(tmp_path, "    services:\n      pg:\n        image: postgres:16\n    steps: []\n")


def test_a_bare_docker_command_is_refused(tmp_path):
    assert _check(tmp_path, "    steps:\n      - run: docker build -t x .\n")
    

def test_a_retried_docker_command_passes(tmp_path):
    assert _check(tmp_path, "    steps:\n      - run: bash scripts/ci/retry.sh docker build -t x .\n") == []


def test_docker_run_needs_the_image_pulled_first(tmp_path):
    pull = "      - run: python3 scripts/ci/docker_images.py pull eclipse-mosquitto:2\n"
    assert _check(tmp_path, "    steps:\n" + pull + "      - run: docker run -d eclipse-mosquitto:2\n") == []


def test_a_single_buildx_setup_is_refused(tmp_path):
    assert _check(tmp_path, "    steps:\n      - uses: docker/setup-buildx-action@v3\n")


def test_pull_retries_then_uses_the_mirror():
    calls, slept = [], []

    def run(cmd):
        calls.append(cmd)
        return 0 if cmd[1] == "tag" or "mirror.gcr.io/library/redis:7-alpine" in cmd else 1

    img.pull("redis:7-alpine", run=run, sleep=slept.append)
    assert calls[-2:] == [["docker", "pull", "mirror.gcr.io/library/redis:7-alpine"],
                          ["docker", "tag", "mirror.gcr.io/library/redis:7-alpine", "redis:7-alpine"]]
    assert len(slept) >= 2


def test_pull_gives_up_loudly():
    import pytest
    with pytest.raises(SystemExit):
        img.pull("pgvector/pgvector:pg16", run=lambda cmd: 1, sleep=lambda s: None)


def test_images_are_read_from_dockerfiles_and_compose(tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text("# syntax=docker/dockerfile:1\nFROM node:22-alpine AS deps\nFROM deps AS build\n", encoding="utf-8")
    cf = tmp_path / "compose.yml"
    cf.write_text("services:\n  a:\n    image: redis:7-alpine\n  b:\n    build: .\n    image: local-edge\n", encoding="utf-8")
    assert img.from_dockerfile(df) == ["docker/dockerfile:1", "node:22-alpine"]
    assert img.from_compose(cf) == ["redis:7-alpine"]
