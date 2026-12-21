"""CI-1907: storage guidance for several chemicals must say which pairs cannot share a cabinet."""
from msds_mcp.disclosures import _storage_separation_lines


def _pair(a, b):
    return {"chem1": a, "chem2": b, "level": "incompatible", "reason": "oxidiser + ketone",
            "source": "reactive_group_rule", "traceability": "rule_based"}


def test_incompatible_pair_is_named_first_and_unlisted_pairs_are_not_cleared():
    text = "\n".join(_storage_separation_lines(
        {"incompatible_pairs": [_pair("acetone", "bleach")], "judged_pairs": 3,
         "not_judged_pairs": [], "unlisted_not_confirmed": True}))
    assert "**acetone** + **bleach**: [DANGER] incompatible" in text
    assert "must not share a cabinet" in text
    assert "Basis (rule): reactive_group_rule" in text
    assert "not confirmed safe to store together" in text
    assert "check_chemical_compatibility" in text


def test_no_incompatible_pair_never_reads_as_compatible():
    text = "\n".join(_storage_separation_lines(
        {"incompatible_pairs": [], "judged_pairs": 1, "not_judged_pairs": []}))
    assert "not a confirmation that they can share a cabinet" in text
    lowered = text.lower()
    assert "all compatible" not in lowered and "safe to store together" not in lowered


def test_unchecked_pairs_are_named():
    text = "\n".join(_storage_separation_lines(
        {"incompatible_pairs": [], "judged_pairs": 0, "not_judged_pairs": [["a", "b"]]}))
    assert "Not judged by the rule-based check: **a** + **b**" in text


def test_absent_separation_renders_nothing():
    assert _storage_separation_lines(None) == []


def test_caution_pair_is_listed_as_keep_apart():
    p = dict(_pair("sulfuric acid", "ethanol"), level="caution")
    text = "\n".join(_storage_separation_lines(
        {"incompatible_pairs": [], "caution_pairs": [p], "judged_pairs": 1, "not_judged_pairs": []}))
    assert "**sulfuric acid** + **ethanol**: [CAUTION] caution" in text
    assert "Keep apart" in text and "not confirmed safe to store together" in text
