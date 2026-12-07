import pytest

from rules import DATA_DIR, RuleDataError, evaluate_replacement, load_rule_file, load_rules
from rules import CandidatePart, Context
from rules.models import RuleFile

from conftest import FIXTURES


def test_seed_loads_with_sources(seed):
    assert len(seed) == 7
    for item in seed.rules:
        assert item.synthetic
        assert str(item.rule.source_url).startswith("https://")
        assert item.rule.source_note.strip()


def test_synthetic_excluded_by_default():
    assert all(not r.synthetic for r in load_rules().rules)


def test_default_ruleset_never_says_compatible(device):
    v = evaluate_replacement(device(), CandidatePart(catalog_number="1756-ENBT/B"),
                             Context(controller_firmware="20.011"))
    assert v.result == "needs_review"


def test_missing_source_rejected():
    with pytest.raises(RuleDataError, match="source_url"):
        load_rule_file(FIXTURES / "missing_source.yaml")


def test_blank_source_note_rejected():
    with pytest.raises(RuleDataError, match="source_note"):
        load_rule_file(FIXTURES / "blank_note.yaml")


def test_bad_url_rejected():
    raw = {"schema_version": 1, "data_version": "t", "synthetic": True, "rules": [{
        "id": "x", "kind": "successor_link", "vendor": "Rockwell Automation",
        "catalog": "1756-ENBT", "successor_catalog": "1756-EN2T",
        "source_url": "not a url", "source_note": "n"}]}
    with pytest.raises(Exception):
        RuleFile.model_validate(raw)


def test_duplicate_ids_rejected():
    with pytest.raises(RuleDataError, match="duplicate"):
        load_rules([FIXTURES / "duplicate_a.yaml", FIXTURES / "duplicate_b.yaml"])


def test_unknown_kind_and_extra_fields_rejected(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text("schema_version: 1\ndata_version: t\nsynthetic: true\nrules:\n"
                 "  - {id: a, kind: magic, vendor: V, source_url: 'https://e.com', source_note: n}\n")
    with pytest.raises(RuleDataError):
        load_rule_file(p)
    p.write_text("schema_version: 1\ndata_version: t\nsynthetic: true\nrules:\n"
                 "  - {id: a, kind: successor_link, vendor: V, catalog: A-1, successor_catalog: A-2,"
                 " source_url: 'https://e.com', source_note: n, typo_field: 1}\n")
    with pytest.raises(RuleDataError):
        load_rule_file(p)


def test_catalog_with_embedded_series_rejected(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text("schema_version: 1\ndata_version: t\nsynthetic: true\nrules:\n"
                 "  - {id: a, kind: successor_link, vendor: V, catalog: 1756-ENBT/A,"
                 " successor_catalog: 1756-EN2T, source_url: 'https://e.com', source_note: n}\n")
    with pytest.raises(RuleDataError, match="series"):
        load_rule_file(p)


def test_invalid_yaml(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text("rules: [unclosed")
    with pytest.raises(RuleDataError):
        load_rule_file(p)


def test_data_dir_exists():
    assert (DATA_DIR / "seed_v0.synthetic.yaml").is_file()
