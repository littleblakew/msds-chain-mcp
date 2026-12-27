"""Exercise the returned text and structured payload through the decorated tools."""
import asyncio
from itertools import combinations

import pytest

import server


def run_tool(monkeypatch, tool, backend, payload, **args):
    async def fake(*args, **kwargs):
        return payload

    monkeypatch.setattr(server, backend, fake)
    monkeypatch.setattr(server, "_log_call", lambda *a, **kw: asyncio.sleep(0))
    monkeypatch.setattr(server, "_session_from_batch", lambda *a: asyncio.sleep(0))
    result = asyncio.run(tool(**args))
    return result.content[0].text, result.structured_content


def risk(monkeypatch, submitted, **payload):
    return run_tool(monkeypatch, server.get_chemical_risk_warnings, "_direct_risk",
                    {"warnings": [], "unresolved": [], "no_hazard_basis": [], **payload},
                    chemicals=submitted)


def test_all_unresolved_retains_each_reason_and_candidate(monkeypatch):
    names = [f"input-{i}" for i in range(10)]
    detail = [{"query": name, "reason_en": f"Please verify {name}"} for name in names]
    for i, item in enumerate(detail[:8]):
        item["identity_confirmation"] = {"candidates": [{"name": f"candidate-{i}"}]}
    out, sc = risk(monkeypatch, names, unresolved=names, unresolved_detail=detail)
    assert "0 of 10 inputs eligible" in out
    assert "No risk warnings found" not in out
    assert out.count("Possible matches (unranked)") == 8
    assert all(item["reason_en"] in out for item in detail)
    assert sc["unresolved_detail"] == detail
    assert sc["risk_coverage"] == {"eligible": [], "excluded": names}
    assert sc["warnings"] == []


def test_mixed_risk_scope_excludes_products_and_missing_basis(monkeypatch):
    names = ["known", "missing", "mixture", "no-data"]
    out, sc = risk(monkeypatch, names, unresolved=["missing"],
                   rejected_products=[{"query": "mixture"}],
                   no_hazard_basis=[{"query": "no-data", "reason_en": "No basis."}],
                   warnings=[{"chemical": "display name", "level": "high"}])
    assert "Risk results cover only: known" in out
    assert "display name" in out and "No basis." in out
    assert sc["risk_coverage"] == {"eligible": ["known"], "excluded": names[1:]}
    assert sc["rejected_products"] == [{"query": "mixture"}]


def test_empty_warning_list_is_scoped_to_remaining_inputs(monkeypatch):
    out, sc = risk(monkeypatch, ["known", "unknown"], unresolved=["unknown"])
    assert "returned results for known." in out
    assert "Assessment completion is unconfirmed" in out
    assert "No risk warnings found for the given chemicals" not in out
    assert sc["risk_coverage"]["eligible"] == ["known"]
    assert sc["warnings"] == []


def test_only_rejected_products_are_ineligible(monkeypatch):
    out, sc = risk(monkeypatch, ["mixture"], rejected_products=[{"query": "mixture"}])
    assert "0 of 1 inputs eligible" in out
    assert "No risk warnings found" not in out
    assert sc["risk_coverage"]["eligible"] == []


def test_risk_scope_counts_distinct_nonblank_names(monkeypatch):
    out, sc = risk(monkeypatch, [" ", "missing", " missing "], unresolved=["missing"])
    assert "0 of 1 inputs eligible" in out
    assert sc["risk_coverage"] == {"eligible": [], "excluded": ["missing"]}
    out, sc = risk(monkeypatch, ["known", " known ", "missing"], unresolved=["missing"],
                   warnings=[{"chemical": "known"}])
    assert sc["risk_coverage"]["eligible"] == ["known"]
    assert "Risk results cover only: known, known" not in out


def test_empty_result_without_basis_disclosure_cannot_confirm_completion(monkeypatch):
    out, sc = risk(monkeypatch, ["known"])
    assert "No risk warnings found in the returned results for known" in out
    assert "Assessment completion is unconfirmed" in out
    assert "0 of" not in out
    assert sc["risk_coverage"] == {"eligible": ["known"], "excluded": [],
                                    "completion": "unconfirmed"}
    assert sc["warnings"] == []


def test_completed_lookup_without_warning_reports_the_basis_gap(monkeypatch):
    # A completed lookup with no warning returns a gap for each resolved name.
    gap = [{"query": "known", "code": "hazard_basis_unavailable",
            "cas": "67-64-1", "reason_en": "No hazard basis available."}]
    out, sc = risk(monkeypatch, ["known"], no_hazard_basis=gap)
    assert "No hazard basis available." in out
    assert "No risk warnings found" not in out
    assert sc["no_hazard_basis"] == gap
    assert sc["risk_coverage"] == {"eligible": [], "excluded": ["known"]}
    assert sc["warnings"] == []


def test_batch_excludes_unresolved_from_scan_and_missing_basis_from_risk(monkeypatch):
    payload = {
        "chemicals": [{"name": "known", "resolved": True},
                      {"name": "no-data", "resolved": True},
                      {"name": "missing", "resolved": False}],
        "unresolved": ["missing"], "precursor_disclosure": [],
        "no_hazard_basis": [{"query": "no-data", "reason_en": "No basis."}],
        "risk_warnings": [{"chemical": "known"}],
        "compatibility": {"pairs": [{"chem1": "known", "chem2": "no-data"}]},
    }
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["known", "no-data", "missing"])
    assert sc["precursor_scan"] == ["known", "no-data"]
    assert sc["risk_coverage"] == {"eligible": ["known"], "excluded": ["no-data", "missing"]}
    assert "Risk results cover only: known" in out
    assert "**known** + **no-data**" in out
    assert "reported in full" not in out


def test_batch_empty_results_do_not_imply_completed_checks(monkeypatch):
    names = ["a", "b", "c"]
    payload = {
        "chemicals": [{"name": name, "resolved": True} for name in names],
        "compatibility": {"summary": {"total": 0}, "pairs": []},
        "risk_warnings": [], "no_hazard_basis": [], "precursor_disclosure": [],
    }
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=names)
    assert "Pair results returned: 0 of 3" in out
    assert "Risk results cover only" not in out
    assert "Assessment completion is unconfirmed" in out
    assert sc["risk_coverage"]["completion"] == "unconfirmed"
    assert sc["compatibility"]["expected_pairs"] == 3
    assert sc["compatibility"]["pairs"] == []


@pytest.mark.parametrize("dropped", [None, ["b"]])
def test_missing_batch_rows_leave_scan_scope_unknown(monkeypatch, dropped):
    payload = {"precursor_disclosure": [{"query_name": "a", "statement": "List condition."}]}
    if dropped:
        payload.update(truncated=True, not_analysed=dropped)
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b"])
    assert sc["precursor_scan"] is None
    assert "Full precursor screening scope is unknown" in out
    assert "List condition." in out


def test_unknown_truncation_keeps_known_screened_names(monkeypatch):
    payload = {
        "chemicals": [{"name": "a", "resolved": True}, {"name": "b", "resolved": True}],
        "truncated": True, "not_analysed": [],
        "precursor_disclosure": [{"query_name": "a", "statement": "List condition."}],
    }
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b", "c"])
    assert sc["risk_coverage"]["eligible"] is None
    assert sc["precursor_scan"] is None
    assert sc["precursor_scan_known"] == ["a", "b"]
    assert "Known screened inputs: a, b" in out
    assert "Full precursor screening scope is unknown" in out
    assert "Pair results returned: 0 of 1" in out
    assert sc["compatibility"]["expected_pairs"] == 1


@pytest.mark.parametrize("screening", [None, {}])
def test_invalid_screening_payload_does_not_confirm_coverage(monkeypatch, screening):
    payload = {"chemicals": [{"name": "a", "resolved": True}, {"name": "b", "resolved": True}],
               "precursor_disclosure": screening}
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b"])
    assert sc["precursor_scan"] is None
    assert "Full precursor screening scope is unknown" in out
    assert "Known screened inputs" not in out


def test_legacy_rows_without_resolution_flags_do_not_imply_zero_pairs(monkeypatch):
    payload = {"chemicals": [{"name": "a"}, {"name": "b"}],
               "precursor_disclosure": [], "compatibility": {"pairs": [{"chem1": "a", "chem2": "b"}]}}
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b"])
    assert sc["precursor_scan"] is None
    assert sc["compatibility"]["expected_pairs"] is None
    assert "expected pair count is unknown" in out
    assert "**a** + **b**" in out


@pytest.mark.parametrize("rows", [None, [{"resolved": True}], ["legacy"]])
def test_missing_batch_rows_cannot_support_a_truncation_difference(monkeypatch, rows):
    payload = {
        "truncated": True, "limit": 2, "precursor_disclosure": [],
        "risk_warnings": [{"chemical": "a"}, {"chemical": "b"}],
        "compatibility": {"pairs": [{"chem1": "a", "chem2": "b"}]},
    }
    if rows is not None:
        payload["chemicals"] = rows
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b", "c"])
    assert "unknown subset" in out
    assert "0 of 3 inputs eligible" not in out
    assert "**a** + **b**" in out
    assert sc["not_analysed"] == []
    assert sc["risk_coverage"]["eligible"] is None
    assert sc["precursor_scan"] is None


def test_batch_duplicate_names_share_one_coverage_entry(monkeypatch):
    payload = {
        "chemicals": [{"name": "a", "resolved": True}, {"name": "b", "resolved": True}],
        "risk_warnings": [{"chemical": "a"}, {"chemical": "b"}],
        "precursor_disclosure": [], "truncated": True, "not_analysed": ["c"],
    }
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=["a", "b", "a", "c"])
    assert sc["risk_coverage"]["eligible"] == ["a", "b"]
    assert sc["precursor_scan"] == ["a", "b", "c"]
    assert "Risk results cover only: a, b." in out


@pytest.mark.parametrize("size,hit", [(12, 11), (6, 0), (3, 1), (3, None)])
def test_batch_scope_and_list_screening(monkeypatch, size, hit):
    names = [f"input-{i}" for i in range(size)]
    included = names[:3]
    pairs = [{"chem1": a, "chem2": b} for a, b in combinations(included, 2)]
    entries = [] if hit is None else [{"query_name": names[hit], "statement": "List condition."}]
    payload = {
        "chemicals": [{"name": name, "resolved": True} for name in included],
        "risk_warnings": [{"chemical": name} for name in included],
        "compatibility": {"pairs": pairs, "summary": {"total": len(pairs)}},
        "precursor_disclosure": entries,
        "truncated": size > 3, "limit": 3, "not_analysed": names[3:],
    }
    out, sc = run_tool(monkeypatch, server.batch_safety_check, "_direct_batch", payload,
                       chemicals=names)
    assert "reported in full" not in out
    assert ("Regulated-precursor notice" in out) == bool(entries)
    assert ("List condition." in out) == bool(entries)
    assert sc["precursor_disclosure"] == entries
    assert sc["precursor_scan"] == names
    assert sc["risk_coverage"]["eligible"] == included
    assert sc["not_analysed"] == names[3:]
    assert "Risk results cover only: input-0, input-1, input-2" in out
    assert len(sc["compatibility"]["pairs"]) == 3
    assert sc["compatibility"]["expected_pairs"] == 3
    assert "Pair results returned: 3 of 3" in out
    assert all(f"**{a}** + **{b}**" in out for a, b in combinations(included, 2))
    if size > 3:
        assert f"These {size - 3} were NOT analysed" in out
    if hit is not None and hit >= 3:
        assert all("precursor_restrictions" not in pair for pair in sc["compatibility"]["pairs"])
    elif hit is not None:
        assert sum("precursor_restrictions" in pair for pair in sc["compatibility"]["pairs"]) == 2


def test_quick_chat_keeps_unchecked_and_list_notice_separate(monkeypatch):
    payload = {"answer": "Partial response.", "unchecked": ["input-4"],
               "precursor_disclosure": [{"query_name": "input-0", "statement": "List condition."}]}
    out, sc = run_tool(monkeypatch, server.ask_chemical_safety, "_quick_chat", payload,
                       question="Review the inputs")
    assert "reported in full" not in out
    assert out.count("Regulated-precursor notice") == 1
    assert "List condition." in out and "[unchecked]" in out
    assert sc["unchecked"] == payload["unchecked"]
    assert sc["precursor_disclosure"] == payload["precursor_disclosure"]
