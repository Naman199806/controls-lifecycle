"""Read-only by construction: only documented GETs on https leave the process; base URL is checked."""
from __future__ import annotations

import pytest

from integrations.copia import ENDPOINTS, CopiaRequestError, CopiaWriteRefused, HttpRequest, check_base_url, check_read_only
from integrations.copia.transport import UrllibTransport

BASE = "https://app.copia.io/public/api/v1"


@pytest.mark.parametrize("path", ["/orgs/acme/repos", "/orgs/acme/repos/x/commits", "/orgs/acme/sites",
                                  "/orgs/acme/sites/s/devices", "/orgs/acme/sites/s/job_runs",
                                  "/orgs/acme/sites/s/job_runs/12/files"])
def test_documented_reads_pass(path):
    check_read_only(HttpRequest("GET", BASE + path))


@pytest.mark.parametrize("method,path", [
    ("POST", "/orgs/acme/repos"),                        # create repository
    ("DELETE", "/orgs/acme/repos/x"),                    # delete repository
    ("PATCH", "/orgs/acme/repos/x"),                     # update repository
    ("POST", "/orgs/acme/sites/s/job_runs"),             # start a job run
    ("POST", "/orgs/acme/repos/x/webhooks"),             # create a webhook
    ("POST", "/orgs/acme/incident/triggers"),
    ("PUT", "/orgs/acme/repos/x/topics"),
    ("GET", "/orgs/acme/members"),                       # a read, but not one we documented a need for
    ("GET", "/orgs/acme/repos/x/../../members"),
])
def test_everything_else_is_refused_before_sending(method, path):
    with pytest.raises(CopiaWriteRefused) as e:
        check_read_only(HttpRequest(method, BASE + path))
    assert e.value.code == "PARTNER_COPIA_WRITE_REFUSED"


def test_get_with_body_or_plain_http_is_refused():
    with pytest.raises(CopiaWriteRefused):
        check_read_only(HttpRequest("GET", BASE + "/orgs/acme/repos", body=b"{}"))
    with pytest.raises(CopiaWriteRefused):
        check_read_only(HttpRequest("GET", "http://app.copia.io/public/api/v1/orgs/acme/repos"))
    with pytest.raises(CopiaWriteRefused):
        UrllibTransport().send(HttpRequest("DELETE", BASE + "/orgs/acme/repos/x"))


def test_endpoint_list_is_reads_only_and_cites_scopes():
    assert {e.method for e in ENDPOINTS.values()} == {"GET"}
    assert all(e.scope.endswith(" read") for e in ENDPOINTS.values())


@pytest.mark.parametrize("url,expect", [(None, "https://app.copia.io"), ("", "https://app.copia.io"),
                                        ("app.copia.io", "https://app.copia.io"),
                                        ("https://copia.acme-plant.com/", "https://copia.acme-plant.com"),
                                        ("https://App.Copia.io/public", "https://app.copia.io")])
def test_base_url_ok(url, expect):
    assert check_base_url(url) == expect


@pytest.mark.parametrize("url", ["http://app.copia.io", "https://10.0.0.5", "https://localhost", "https://[::1]",
                                 "https://user:pw@app.copia.io", "https://app.copia.io:8443", "https://intranet",
                                 "https://app.copia.io/other", "https://app.copia.io/?x=1", "ftp://app.copia.io"])
def test_base_url_refused(url):
    with pytest.raises(CopiaRequestError):
        check_base_url(url)


@pytest.mark.parametrize("path", ["/orgs/../repos", "/orgs/acme/repos/%2E%2E/commits", "/orgs/acme/sites/./devices"])
def test_dot_segments_are_refused(path):
    with pytest.raises(CopiaWriteRefused):
        check_read_only(HttpRequest("GET", BASE + path))
