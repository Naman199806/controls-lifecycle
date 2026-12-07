from collector.doctor import run_doctor


class FakeClient:
    def __init__(self, ok):
        self.ok = ok

    def check_key(self):
        return self.ok, "accepted" if self.ok else "rejected (401)"

    def close(self):
        pass


def _write(tmp_path, folder):
    p = tmp_path / "collector.toml"
    p.write_text(f'api_url = "https://api.example.test"\napi_key_env = "COLLECTOR_TEST_KEY"\n'
                 f'folders = ["{folder.as_posix()}"]\nstate_dir = "{(tmp_path / "st").as_posix()}"\n')
    return p


def test_doctor_all_pass(tmp_path, export_dir, monkeypatch):
    monkeypatch.setenv("COLLECTOR_TEST_KEY", "k")
    out = []
    rc = run_doctor(_write(tmp_path, export_dir), network=False,
                    client_factory=lambda cfg, key: FakeClient(True), emit=out.append)
    assert rc == 0, out
    assert all(line.startswith("[PASS]") for line in out[:-1])


def test_doctor_reports_bad_key_and_missing_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("COLLECTOR_TEST_KEY", "k")
    out = []
    rc = run_doctor(_write(tmp_path, tmp_path / "missing"), network=False,
                    client_factory=lambda cfg, key: FakeClient(False), emit=out.append)
    assert rc == 1
    assert sum(line.startswith("[FAIL]") for line in out) >= 2


def test_doctor_missing_key_env(tmp_path, export_dir, monkeypatch):
    monkeypatch.delenv("COLLECTOR_TEST_KEY", raising=False)
    out = []
    rc = run_doctor(_write(tmp_path, export_dir), network=False,
                    client_factory=lambda cfg, key: FakeClient(True), emit=out.append)
    assert rc == 1 and any("COLLECTOR_TEST_KEY" in line for line in out)


def test_doctor_bad_config(tmp_path):
    p = tmp_path / "collector.toml"
    p.write_text('api_url = "ftp://x"\napi_key = "leak"\n')
    out = []
    assert run_doctor(p, network=False, emit=out.append) == 1
    assert out[0].startswith("[FAIL] config")
