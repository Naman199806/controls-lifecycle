"""The founder's release script (brief 326): build, sign, verify, publish. Throwaway keys, no network. SAMPLE data."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from collector import __version__, signing

SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "release.py"
spec = importlib.util.spec_from_file_location("collector_release_script", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

API = "https://api.example.test"
URL = f"{API}/dl/collector-{__version__}.exe"
PHRASE = b"sample-" + b"passphrase"


@pytest.fixture
def work(tmp_path):
    release.keygen(tmp_path / "offline", PHRASE)
    release.keygen(tmp_path / "spare", PHRASE)
    trusted = tmp_path / "release-key.pub"
    trusted.write_text((tmp_path / "offline" / "release-key.pub").read_text()
                       + (tmp_path / "spare" / "release-key.pub").read_text())
    exe = tmp_path / "collector.exe"
    exe.write_bytes(b"SAMPLE-EXE")
    return {"key": tmp_path / "offline" / "release.pem", "exe": exe, "url": URL, "api": API, "trusted": trusted,
            "out": tmp_path / "out", "passphrase": lambda: PHRASE, "exe_version": lambda p: __version__}


def test_keygen_encrypts_never_overwrites_and_stays_out_of_the_repo(work, tmp_path):
    assert b"ENCRYPTED" in work["key"].read_bytes()
    with pytest.raises(FileExistsError):
        release.keygen(tmp_path / "offline", PHRASE)
    with pytest.raises(release.ReleaseError, match="repository"):
        release.keygen(SCRIPT.parent / "keys", PHRASE)


def test_sign_and_verify_writes_an_offer_the_collector_accepts(work):
    out = release.make_release(**work)
    offer = json.loads(out.read_text())
    got = signing.verify_offer(offer, signing.parse_keys(work["trusted"].read_text()), API)
    assert got.release.version == __version__ and got.release.url == URL


@pytest.mark.parametrize("change,why", [
    ({"exe_version": lambda p: "9.9.9"}, "says it is"),
    ({"passphrase": lambda: b"wrong"}, "passphrase"),
    ({"url": "https://elsewhere.example/x.exe"}, "API host"),
])
def test_nothing_is_written_when_the_release_does_not_check_out(work, change, why):
    with pytest.raises(release.ReleaseError, match=why):
        release.make_release(**{**work, **change})
    assert not list(work["out"].glob("*.json"))


def test_a_key_the_collectors_do_not_trust_cannot_release(work, tmp_path):
    release.keygen(tmp_path / "other", PHRASE)
    with pytest.raises(release.ReleaseError, match="signature does not match"):
        release.make_release(**{**work, "key": tmp_path / "other" / "release.pem"})
    work["trusted"].write_text("# empty\n")
    with pytest.raises(release.ReleaseError, match="public key"):
        release.make_release(**work)


def test_rotating_keys_puts_the_new_pair_in_the_signed_manifest(work, tmp_path):
    release.keygen(tmp_path / "third", PHRASE)
    new = tmp_path / "new.pub"
    keys = [(tmp_path / d / "release-key.pub").read_text().strip() for d in ("offline", "third")]
    new.write_text("\n".join(keys))
    offer = json.loads(release.make_release(**work, rotate_to=new).read_text())
    assert json.loads(offer["manifest"])["keys"] == keys


def test_publish_checks_the_hosted_file_first_and_the_api_key_comes_from_the_caller(work):
    offer = release.make_release(**work)
    seen: list[httpx.Request] = []
    hosted = {"body": b"not the signed file"}

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=hosted["body"])
        return httpx.Response(201, json={"items": []})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    api_key = "sample-" + "staff-key"
    with pytest.raises(release.ReleaseError, match="does not match"):
        release.publish(offer, API, api_key, http)
    assert [r.method for r in seen] == ["GET"] and "x-api-key" not in seen[0].headers
    hosted["body"] = b"SAMPLE-EXE"
    release.publish(offer, API, api_key, http)
    post = seen[-1]
    assert (post.method, post.url.path, post.headers["x-api-key"]) == ("POST", "/collector-fleet/releases", api_key)
    assert json.loads(post.content) == json.loads(offer.read_text())


def test_a_release_the_api_hosts_is_registered_and_its_file_uploaded_in_parts(work, monkeypatch):
    monkeypatch.setattr(release, "PART_BYTES", 4)
    offer = release.make_release(**{**work, "url": release.api_url_for(API)})
    seen: list[httpx.Request] = []
    again = {"registered": False}

    def handler(request):
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(409 if again["registered"] else 201, json={"items": []})
        n = int(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json={"items": [{"version": __version__, "file_ready": n == 2}]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    api_key = "sample-" + "staff-key"
    release.publish(offer, API, api_key, http, work["exe"])
    assert [r.method for r in seen] == ["POST", "PUT", "PUT", "PUT"]
    assert b"".join(r.content for r in seen[1:]) == work["exe"].read_bytes()
    assert all(r.headers["x-api-key"] == api_key for r in seen)
    again["registered"] = True                                     # a cut upload is run again
    release.publish(offer, API, api_key, http, work["exe"])
    work["exe"].write_bytes(b"something else")
    with pytest.raises(release.ReleaseError, match="does not match"):
        release.publish(offer, API, api_key, http, work["exe"])
