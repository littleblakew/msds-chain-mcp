"""`draft_sds_sections` numeric concentrations and whole-mixture inputs (Section 2).

Section 2 is calculated only from numeric fields; the free-text `concentration` is
echoed, not parsed. These guards cover four properties:

| guard | smallest change that turns it red |
|---|---|
| `test_old_call_reaches_backend_unchanged` | dump the ingredient with plain `model_dump()` (three nulls appear) |
| `test_numeric_and_mixture_fields_are_forwarded` | stop passing `mixture=` to `_direct_sds_draft` |
| `test_wrong_concentration_never_reaches_the_backend` | drop `strict=True` from `_PCT_ABOVE_0`, or a check in `_one_numeric_form` |
| `test_wrong_types_never_reach_the_backend` | `StrictBool` -> `bool`, or drop `strict=True` from `ph` |
| `test_mixture_cannot_override_request_keys` | add `"lang"` to `_SDS_MIXTURE_FIELDS` |
| `test_values_are_not_logged` | log `mixture.model_dump()` instead of its field names |

Every call goes through `mcp.call_tool`: argument validation lives in that layer, and
calling the function directly would bypass the gate under test.
"""
import asyncio
import json

import pytest

import server as _s
from request_identity import set_caller_credential


def _draft_payload() -> dict:
    return {"notice": "draft", "sections": {}, "summary": {}}


@pytest.fixture
def seen(monkeypatch):
    calls: list[dict] = []

    async def fake(ingredients, sections, region, lang=None, product=None, **kw):
        calls.append({"ingredients": ingredients, "product": product, **kw})
        return _draft_payload()

    monkeypatch.setattr(_s, "_direct_sds_draft", fake)
    monkeypatch.setattr(_s, "_format_sds_draft", lambda *a, **k: "ok")
    set_caller_credential("sk-msds-test")
    yield calls
    set_caller_credential(None)


def _call(args: dict) -> str | None:
    """The error text if the call was rejected, else None."""
    try:
        asyncio.run(_s.mcp.call_tool("draft_sds_sections", {"region": "EU", **args}))
    except Exception as exc:
        return str(exc)
    return None


def _rejected_by_validation(seen, args) -> None:
    err = _call(args)
    assert seen == [], f"accepted {args!r}"
    # Not just "failed before the backend": the argument validation is what said no.
    assert err and "validation error" in err.lower(), err


def test_old_call_reaches_backend_unchanged(seen):
    _call({"ingredients": [{"chemical": "acetone", "concentration": "60%"}, {"chemical": "water"}]})
    assert seen == [{"ingredients": [{"chemical": "acetone", "concentration": "60%"},
                                     {"chemical": "water", "concentration": None}],
                     "product": None}]


def test_numeric_and_mixture_fields_are_forwarded(seen):
    _call({"ingredients": [{"chemical": "a", "concentration": "60%", "concentration_pct": 60},
                           {"chemical": "b", "concentration_min_pct": 0, "concentration_max_pct": 5.5}],
           "mixture": {"physical_state": "liquid", "unlisted_remainder_non_hazardous": False,
                       "ph": 7, "viscosity_40c_mm2s": 12.5}})
    assert len(seen) == 1, "valid numeric inputs never reached the backend call"
    assert seen[0]["ingredients"] == [
        {"chemical": "a", "concentration": "60%", "concentration_pct": 60},
        {"chemical": "b", "concentration": None, "concentration_min_pct": 0, "concentration_max_pct": 5.5}]
    assert seen[0]["mixture"] == {"physical_state": "liquid", "unlisted_remainder_non_hazardous": False,
                                  "ph": 7, "viscosity_40c_mm2s": 12.5}


@pytest.mark.parametrize("ingredient", [
    {"concentration_pct": "50"},
    {"concentration_pct": True},
    {"concentration_pct": 0},
    {"concentration_pct": 100.5},
    {"concentration_pct": 10, "concentration_min_pct": 5, "concentration_max_pct": 20},
    {"concentration_min_pct": 5},
    {"concentration_max_pct": 5},
    {"concentration_min_pct": 20, "concentration_max_pct": 10},
    {"concentration_min_pct": "5", "concentration_max_pct": 10},
])
def test_wrong_concentration_never_reaches_the_backend(seen, ingredient):
    _call({"ingredients": [{"chemical": "a", "concentration_pct": 1}]})
    assert len(seen) == 1, "control: the same call with a valid value must reach the backend"
    seen.clear()
    _rejected_by_validation(seen, {"ingredients": [{"chemical": "a", **ingredient}]})


@pytest.mark.parametrize("mixture", [
    {"unlisted_remainder_non_hazardous": "false"},
    {"unlisted_remainder_non_hazardous": 0},
    {"ph": "7"},
    {"ph": 15},
    {"ph": True},
    {"viscosity_40c_mm2s": 0},
    {"viscosity_40c_mm2s": "12"},
    {"physical_state": "paste"},
])
def test_wrong_types_never_reach_the_backend(seen, mixture):
    _rejected_by_validation(seen, {"ingredients": [{"chemical": "a"}], "mixture": mixture})


def test_mixture_cannot_override_request_keys(monkeypatch):
    sent = {}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            sent.update(json)

    import msds_mcp.direct as direct
    monkeypatch.setattr(direct.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(_s, "_billed_json", lambda res: {})
    asyncio.run(_s._direct_sds_draft(
        [{"chemical": "a"}], [2], None, lang="en",
        mixture={"lang": "ZZ", "ingredients": [], "structured": True, "ph": 3, "physical_state": None}))
    assert sent["lang"] == "en" and sent["ingredients"] == [{"chemical": "a"}]
    assert sent["ph"] == 3
    assert "structured" not in sent and "physical_state" not in sent


def test_values_are_not_logged(monkeypatch, seen):
    logged = {}

    def log(tool, names, params=None, **kw):
        logged.update(json.loads(params))

    monkeypatch.setattr(_s, "_log_intent", log)
    _call({"ingredients": [{"chemical": "a", "concentration_pct": 37.125},
                           {"chemical": "b", "concentration_min_pct": 1.375, "concentration_max_pct": 2.625}],
           "mixture": {"ph": 3.875, "viscosity_40c_mm2s": 41.625, "physical_state": "liquid"}})
    assert logged.get("mixture_fields") == ["ph", "physical_state", "viscosity_40c_mm2s"]
    assert logged.get("numeric_concentrations") == 2
    for v in ("37.125", "1.375", "2.625", "3.875", "41.625"):
        assert v not in json.dumps(logged), v
