from rules import CandidatePart, Context, evaluate_replacement, load_rules

from conftest import FIXTURES

FW_OK = Context(controller_firmware="20.011")


def ev(seed, installed, candidate, ctx=FW_OK):
    return evaluate_replacement(installed, candidate, ctx, rules=seed)


# ---- defaults

def test_no_rule_needs_review(seed, device):
    v = ev(seed, device("1756-IB16", "A", keying=None), CandidatePart(catalog_number="1756-IB16/B"))
    assert v.result == "needs_review"
    assert v.rule_ids == [] and v.citations == []
    assert "No rule" in v.reasons[0]


def test_other_vendor_ignored(seed, device):
    v = ev(seed, device(vendor="Siemens", keying="Exact Match"), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "needs_review" and v.rule_ids == []


# ---- series_substitution

def test_series_sub_pass(seed, device):
    v = ev(seed, device(), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "compatible"
    assert "ra-1756-enbt-a-to-b" in v.rule_ids
    c = next(c for c in v.citations if c.rule_id == "ra-1756-enbt-a-to-b")
    assert c.source_url.startswith("https://") and c.source_note and c.synthetic


def test_series_sub_controller_fw_too_low(seed, device):
    v = ev(seed, device(), CandidatePart(catalog_number="1756-ENBT/B"), Context(controller_firmware="12.9"))
    assert v.result == "not_compatible"
    assert any("below" in r for r in v.reasons)


def test_series_sub_controller_fw_unknown(seed, device):
    v = ev(seed, device(), CandidatePart(catalog_number="1756-ENBT/B"), Context())
    assert v.result == "needs_review"


def test_series_sub_reverse_not_covered(seed, device):
    v = ev(seed, device(series="B", keying=None), CandidatePart(catalog_number="1756-ENBT/A"))
    assert v.result == "needs_review" and v.rule_ids == []


def test_series_sub_candidate_fw(seed, device):
    inst = device("1756-EN2T", "C", firmware="5.028")
    ok = ev(seed, inst, CandidatePart(catalog_number="1756-EN2T/D", firmware="10.6"))
    assert ok.result == "compatible"
    low = ev(seed, inst, CandidatePart(catalog_number="1756-EN2T/D", firmware="10.005"))
    assert low.result == "not_compatible"


def test_series_sub_fw_20_011_vs_20_2(seed, device):
    inst = device("1756-EN2T", "C", firmware="5.028")
    cand = CandidatePart(catalog_number="1756-EN2T/D", firmware="11.0")
    assert ev(seed, inst, cand, Context(controller_firmware="20.2")).result == "not_compatible"
    assert ev(seed, inst, cand, Context(controller_firmware="20.11")).result == "compatible"


# ---- firmware_requirement

def test_firmware_requirement_fail(seed, device):
    v = ev(seed, device("1756-EN2T", "C", firmware="5.028"),
           CandidatePart(catalog_number="1756-EN2T/D", firmware="11.0"),
           Context(controller_firmware="17.004"))
    assert v.result == "not_compatible"
    assert "ra-1756-en2t-fw-req" in v.rule_ids


def test_firmware_requirement_satisfied_alone_is_not_compatible_proof(seed, device):
    # Same catalog, same series: only the firmware requirement applies.
    v = ev(seed, device("1756-EN2T", "C", firmware="5.028"),
           CandidatePart(catalog_number="1756-EN2T/C", firmware="5.028"))
    assert v.rule_ids == ["ra-1756-en2t-fw-req"]
    assert v.result == "needs_review"


def test_firmware_requirement_unreadable(seed, device):
    v = ev(seed, device("1756-EN2T", "C"), CandidatePart(catalog_number="1756-EN2T/C"),
           Context(controller_firmware="latest"))
    assert v.result == "needs_review"


# ---- keying

def test_keying_exact_match_change_needs_review(seed, device):
    v = ev(seed, device(keying="ExactMatch"), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "needs_review"
    assert "ra-keying-exact-match" in v.rule_ids
    assert any("Exact" in r and "series A -> B" in r for r in v.reasons)


def test_keying_exact_match_firmware_change(seed, device):
    v = ev(seed, device(series="B", firmware="6.001", keying="Exact Match"),
           CandidatePart(catalog_number="1756-ENBT/B", firmware="6.006"))
    assert v.result == "needs_review"


def test_keying_exact_match_identical_no_objection(seed, device):
    v = ev(seed, device(series="B", firmware="6.001", keying="Exact Match"),
           CandidatePart(catalog_number="1756-ENBT/B", firmware="6.1"))
    assert "ra-keying-exact-match" not in v.rule_ids


def test_keying_disabled_relaxes(seed, device):
    v = ev(seed, device(keying="Disabled"), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "compatible"
    assert "ra-keying-disabled" in v.rule_ids


def test_keying_compatible_module_newer_ok(seed, device):
    v = ev(seed, device(keying="CompatibleModule"), CandidatePart(catalog_number="1756-ENBT/B", firmware="6.006"))
    assert v.result == "compatible"


def test_keying_compatible_module_older_needs_review(seed, device):
    v = ev(seed, device(keying="CompatibleModule", firmware="6.006"),
           CandidatePart(catalog_number="1756-ENBT/B", firmware="6.001"))
    assert v.result == "needs_review"


def test_keying_compatible_module_unknown_fw(seed, device):
    v = ev(seed, device(keying="CompatibleModule"), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "needs_review"


# ---- successor_link

def test_successor_alone_needs_review(seed, device):
    v = ev(seed, device("1756-ENBT", "A"), CandidatePart(catalog_number="1756-EN2T/D"),
           Context())  # controller firmware unknown -> fw requirement can't pass
    assert v.result == "needs_review"
    assert "ra-1756-enbt-successor" in v.rule_ids


def test_successor_only_rule(device):
    rules = load_rules([FIXTURES / "duplicate_a.yaml"])
    v = evaluate_replacement(device(), CandidatePart(catalog_number="1756-EN2T/D"), FW_OK, rules=rules)
    assert v.result == "needs_review"
    assert any("Successor link only" in r for r in v.reasons)


def test_successor_plus_firmware_pass(seed, device):
    v = ev(seed, device("1756-ENBT", "A", keying="Disabled"), CandidatePart(catalog_number="1756-EN2T/D"))
    assert v.result == "compatible"
    assert {"ra-1756-enbt-successor", "ra-1756-en2t-fw-req"} <= set(v.rule_ids)


def test_successor_plus_firmware_fail(seed, device):
    v = ev(seed, device("1756-ENBT", "A"), CandidatePart(catalog_number="1756-EN2T/D"),
           Context(controller_firmware="16.0"))
    assert v.result == "not_compatible"


# ---- combining

def test_not_compatible_wins_over_compatible_and_review(seed, device):
    # Exact Match -> needs_review; series sub with low controller fw -> not_compatible.
    v = ev(seed, device(keying="Exact Match"), CandidatePart(catalog_number="1756-ENBT/B"),
           Context(controller_firmware="10.0"))
    assert v.result == "not_compatible"
    assert {"ra-1756-enbt-a-to-b", "ra-keying-exact-match"} <= set(v.rule_ids)


def test_review_beats_compatible(seed, device):
    v = ev(seed, device(keying="Exact Match"), CandidatePart(catalog_number="1756-ENBT/B"))
    assert v.result == "needs_review"


def test_every_finding_cited(seed, device):
    v = ev(seed, device("1756-EN2T", "C", firmware="5.028", keying="CompatibleModule"),
           CandidatePart(catalog_number="1756-EN2T/D", firmware="11.0"))
    assert v.result == "compatible"
    assert [c.rule_id for c in v.citations] == v.rule_ids
    assert len(v.reasons) >= len(v.rule_ids)


def test_verdict_serializes(seed, device):
    v = ev(seed, device(), CandidatePart(catalog_number="1756-ENBT/B"))
    d = v.model_dump()
    assert set(d) == {"result", "reasons", "rule_ids", "citations"}
    assert set(d["citations"][0]) >= {"rule_id", "source_url", "source_note"}


def test_neutral_keying_alone_is_not_compatible(seed, device):
    v = ev(seed, device("1756-IB16", "A", keying="Disabled"), CandidatePart(catalog_number="1756-IB16/B"))
    assert v.result == "needs_review"
    assert v.rule_ids == ["ra-keying-disabled"]
