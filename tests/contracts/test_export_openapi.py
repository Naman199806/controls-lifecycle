import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("export_openapi", ROOT / "scripts" / "export_openapi.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_render_is_stable_sorted_and_newline_terminated():
    a, b = mod.render(), mod.render()
    assert a == b and a.endswith("\n") and not a.endswith("\n\n")
    doc = json.loads(a)
    assert doc["openapi"].startswith("3.")
    assert a == json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_write_then_check_passes_and_stale_fails(tmp_path, capsys):
    t = tmp_path / "openapi.json"
    assert mod.main([], target=t) == 0
    assert mod.main(["--check"], target=t) == 0
    t.write_text(t.read_text().replace('"0.1.0"', '"9.9.9"'))
    assert mod.main(["--check"], target=t) == 1
    assert "stale" in capsys.readouterr().out


def test_committed_contract_is_current():
    assert mod.main(["--check"]) == 0
