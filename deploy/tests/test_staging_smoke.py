import staging_smoke as s


def fake(statuses):
    return lambda url: statuses.get(url, 200)


def test_ten_routes_all_up():
    r = s.run("http://a", "http://w", get=fake({}))
    assert len(r) == 10 and all(c.ok for c in r)
    assert s.render(r).endswith("10/10 routes up")


def test_sign_in_redirect_and_401_count_as_up_but_5xx_does_not():
    r = s.run("http://a/", "http://w/", get=fake({"http://a/plants": 401, "http://w/lines": 307, "http://w/machines": 500}))
    bad = [c.path for c in r if not c.ok]
    assert bad == ["/machines"]


def test_no_answer_fails_and_health_must_be_200():
    r = s.run("http://a", "http://w", get=fake({"http://a/health": 0, "http://a/ready": 401}))
    assert [(c.path, c.ok) for c in r if c.where == "api"] == [("/health", False), ("/ready", False), ("/plants", True)]
    assert "no answer" in s.render(r)


def test_wait_window_retries_until_up():
    calls = {"n": 0}
    now = {"t": 0.0}

    def get(url):
        if url.endswith("/health"):
            calls["n"] += 1
            return 200 if calls["n"] >= 3 else 0
        return 200

    def sleep(n):
        now["t"] += n

    r = s.run("http://a", "http://w", wait=30, get=get, sleep=sleep, clock=lambda: now["t"])
    assert all(c.ok for c in r) and calls["n"] == 3


def test_wait_window_gives_up():
    now = {"t": 0.0}
    r = s.run("http://a", "http://w", wait=6, get=lambda u: 0, sleep=lambda n: now.__setitem__("t", now["t"] + n), clock=lambda: now["t"])
    assert not any(c.ok for c in r)
