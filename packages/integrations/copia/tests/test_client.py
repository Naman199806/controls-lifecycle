"""The real Copia client against recorded payloads written from Copia's published spec (no network)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from conftest import make_zip

from integrations.copia import (
    CopiaAuthError, CopiaClient, CopiaInvalidResponse, CopiaLimitError, CopiaObject, CopiaRateLimited,
    CopiaRequestError, CopiaUnavailable, RetryPolicy,
)
from integrations.copia.testing import RecordedTransport

FILES = "/orgs/acme/sites/Plant North/job_runs/9001/files"
SHA = "3f2a9c1e5b7d4a6f8e0c1b2d3e4f5a6b7c8d9e0f"


def client(t, **kw) -> CopiaClient:
    return CopiaClient("tok-123", org="acme", transport=t, sleep=lambda _s: None, **kw)


def test_list_objects_maps_repos_and_devicelink_devices(recording):
    t = RecordedTransport(recording)
    objs = {o.ref: o for o in client(t).list_objects()}
    assert set(objs) == {"repo:filler-3", "repo:Capper 2", "device:Plant North/501", "device:Plant North/502"}
    dev = objs["device:Plant North/501"]
    assert (dev.kind, dev.name, dev.site, dev.project_id, dev.repo_name) == ("device", "Filler 3 PLC", "Plant North", 77, "filler-3")
    assert dev.detail == {"type": "rockwell_plc", "name_in_project": "Filler_3", "project": "Filler 3", "criticality": "high"}
    assert "password" not in repr(dev) and "comm_path" not in dev.detail          # never kept
    assert objs["device:Plant North/502"].project_id is None
    assert all(r.method == "GET" and r.headers["Authorization"] == "Bearer tok-123" for r in t.sent)
    assert t.sent[0].url == "https://app.copia.io/public/api/v1/orgs/acme/repos"
    assert t.sent[0].params == {"page": "1", "limit": "50"}


def test_device_revision_reads_latest_run_commit_and_program(recording, l5x_v1):
    t = RecordedTransport(recording, files={FILES: make_zip({"Filler_3.L5X": l5x_v1, "notes.txt": b"x"})})
    c = client(t)
    dev = next(o for o in c.list_objects() if o.ref == "device:Plant North/501")
    [rev] = c.new_revisions(dev, last_seen="older-sha")
    assert rev.revision == SHA and rev.job_run_id == "9001"
    assert rev.message == "Raise jam timer to 4 s after Tuesday's stops" and rev.author == "Dana Ortiz"
    assert rev.committed_at == datetime(2026, 12, 4, 8, 5, tzinfo=timezone.utc)
    assert rev.url == f"https://app.copia.io/acme/filler-3/commit/{SHA}"
    assert rev.program is not None and rev.program.filename == "Filler_3.L5X" and rev.program.data == l5x_v1
    assert rev.skipped is None
    runs = next(r for r in t.sent if r.url.endswith("/job_runs"))
    assert runs.params["projectId"] == "77" and runs.params["status"] == ["successful", "modified"]
    assert runs.params["orderByField"] == "ended_at" and runs.params["orderByDirection"] == "desc"
    files = next(r for r in t.sent if r.url.endswith("/files"))
    assert files.params == {"convert": "true"} and files.binary
    commit = next(r for r in t.sent if r.url.endswith("/commits"))
    assert commit.params == {"sha": SHA, "limit": "1"}
    # the same run again is not new
    assert c.new_revisions(dev, last_seen=SHA) == []


def test_device_revision_without_l5x_is_kept_with_reason(recording):
    t = RecordedTransport(recording, files={FILES: make_zip({"Filler_3.ACD.txt": b"raw"})})
    c = client(t)
    dev = next(o for o in c.list_objects() if o.ref == "device:Plant North/501")
    [rev] = c.new_revisions(dev, last_seen=None)
    assert rev.program is None and "no .L5X" in rev.skipped
    assert [r.params.get("convert") for r in t.sent if r.url.endswith("/files")] == ["true", None]   # converted, then raw


def test_device_revision_without_output_yet(recording):
    c = client(RecordedTransport(recording))
    dev = next(o for o in c.list_objects() if o.ref == "device:Plant North/501")
    [rev] = c.new_revisions(dev, last_seen=None)
    assert rev.program is None and rev.skipped == "the job run has no output yet"


def test_repo_revisions_first_sync_takes_head_then_new_commits_oldest_first(recording):
    t = RecordedTransport(recording)
    c = client(t)
    repo = CopiaObject(kind="repo", ref="repo:Capper 2", name="Capper 2", repo_name="Capper 2")
    [head] = c.new_revisions(repo, last_seen=None)
    assert head.revision == "c3" and head.program is None and "no file download" in head.skipped
    assert t.sent[-1].url.endswith("/repos/Capper%202/commits") and t.sent[-1].params == {"page": "1", "limit": "1"}
    revs = c.new_revisions(repo, last_seen="c1", since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert [r.revision for r in revs] == ["c2", "c3"]
    assert [r.message for r in revs] == ["Add reject count", "Torque limit 12 Nm"]
    assert t.sent[-1].params["since"] == "2026-12-01T00:00:00Z"


def test_retries_honour_retry_after_then_give_up(recording):
    slept: list[float] = []
    t = RecordedTransport(recording, fail=[429, 503], retry_after="7")
    c = CopiaClient("tok", org="acme", transport=t, sleep=slept.append)
    assert len(c.list_repos()) == 3
    assert slept == [7.0, 2.0]
    t = RecordedTransport(recording, fail=[429] * 9)
    with pytest.raises(CopiaRateLimited) as e:
        CopiaClient("tok", org="acme", transport=t, sleep=lambda _s: None, retry=RetryPolicy(max_retries=2)).list_repos()
    assert e.value.retryable and e.value.code == "PARTNER_COPIA_RATE_LIMITED"
    with pytest.raises(CopiaUnavailable):
        client(RecordedTransport(recording, fail=[500] * 9), retry=RetryPolicy(max_retries=1)).list_repos()


@pytest.mark.parametrize("status,err", [(401, CopiaAuthError), (403, CopiaAuthError), (400, CopiaRequestError)])
def test_refusals_are_typed_and_never_carry_the_token(recording, status, err):
    with pytest.raises(err) as e:
        client(RecordedTransport(recording, fail=[status])).list_repos()
    assert "tok-123" not in str(e.value) and "tok-123" not in repr(e.value.details)
    assert not e.value.retryable


def test_bad_shapes_and_limits(recording):
    with pytest.raises(CopiaInvalidResponse):
        client(RecordedTransport({"/orgs/acme/repos": [{"data": "nope"}]})).list_repos()
    with pytest.raises(CopiaInvalidResponse):
        client(RecordedTransport({"/orgs/acme/repos": [["not", "objects"]]})).list_repos()
    big = {"/orgs/acme/repos": [{"data": [{"id": i, "name": f"r{i}"} for i in range(50)], "total_count": 500}] * 10}
    with pytest.raises(CopiaLimitError):
        client(RecordedTransport(big), max_pages=3).list_repos()


def test_client_repr_and_settings_never_show_the_token():
    c = CopiaClient("secret-token-xyz", org="acme")
    assert "secret-token-xyz" not in repr(c)
    with pytest.raises(CopiaAuthError):
        CopiaClient("  ", org="acme")
    for org in ("", "a/b", "x?y", "has space"):
        with pytest.raises(CopiaRequestError):
            CopiaClient("t", org=org)
