"""`draft_sds_sections` converting an SDS the user uploaded (`source_session_id` + `source_msds_id`).

The backend takes the composition from the uploaded SDS, copies Sections 4-14 from it and
returns `source` + `changes`. These guards cover what this side adds:

| guard | smallest change that turns it red |
|---|---|
| `test_source_is_forwarded_without_ingredients` | stop passing `source=` to `_direct_sds_draft` |
| `test_payload_carries_source_not_ingredients` | always put `ingredients` in the payload |
| `test_old_payload_unchanged` | send `source_*` keys as null when not converting |
| `test_half_a_source_is_refused_before_the_backend` | drop the "both ids" check |
| `test_source_and_ingredients_together_are_refused` | drop the "either or" check |
| `test_copied_sections_are_printed_even_9_and_14` | drop the `source_sds` branch in `_render_section` |
| `test_source_and_every_change_are_printed` | drop the `_changes(...)` call or the `source` header |
| `test_not_in_session_gets_the_conversion_sentence` | drop the 403/404 -> None branch in `_direct_sds_draft` |
| `test_backend_reason_reaches_the_caller_on_422` | `_billed_json` stops calling `_raise_for_status_with_reason` |
| `test_formulation_404_is_not_swallowed` | map 404 to None without checking `source` |

Tool-level calls go through `mcp.call_tool`, where argument validation lives.
"""
import asyncio

import pytest

import server as _s
from msds_mcp import direct as _direct
from msds_mcp.sds_draft_full import _format_full_draft
from request_identity import set_caller_credential


@pytest.fixture
def seen(monkeypatch):
    calls: list[dict] = []

    async def fake(ingredients, sections, region, lang=None, product=None, **kw):
        calls.append({"ingredients": ingredients, **kw})
        return {"notice": "draft", "sections": {}, "summary": {}}

    monkeypatch.setattr(_s, "_direct_sds_draft", fake)
    monkeypatch.setattr(_s, "_format_sds_draft", lambda *a, **k: "ok")
    set_caller_credential("sk-msds-test")
    yield calls
    set_caller_credential(None)


def _call(args: dict) -> str:
    """Whatever the caller sees: the result text, or the error the SDK raised."""
    try:
        res = asyncio.run(_s.mcp.call_tool("draft_sds_sections", {"region": "AU", **args}))
    except Exception as exc:
        return str(exc)
    content = res.content if hasattr(res, "content") else res[0]
    return "\n".join(getattr(b, "text", "") for b in content)


def test_source_is_forwarded_without_ingredients(seen):
    _call({"source_session_id": " sess-1 ", "source_msds_id": 42})
    assert seen == [{"ingredients": [],
                     "source": {"source_session_id": "sess-1", "source_msds_id": 42}}]


@pytest.mark.parametrize("args", [
    {"source_session_id": "sess-1"},
    {"source_msds_id": 42},
    {"source_session_id": "   ", "source_msds_id": 42},
])
def test_half_a_source_is_refused_before_the_backend(seen, args):
    text = _call(args)
    assert seen == []
    assert "source_session_id and source_msds_id" in text, text


@pytest.mark.parametrize("args", [
    {"source_session_id": "sess-1", "source_msds_id": 42, "ingredients": [{"chemical": "acetone"}]},
    {},
    {"ingredients": []},
])
def test_source_and_ingredients_together_are_refused(seen, args):
    text = _call(args)
    assert seen == []
    assert "either ingredients" in text, text


class _Client:
    sent: list[dict] = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, headers=None):
        _Client.sent.append(json)
        import httpx
        return httpx.Response(200, json={"sections": {}}, request=httpx.Request("POST", url))


@pytest.fixture
def sent(monkeypatch):
    _Client.sent = []
    monkeypatch.setattr(_direct.httpx, "AsyncClient", _Client)
    set_caller_credential("sk-msds-test")
    yield _Client.sent
    set_caller_credential(None)


def test_payload_carries_source_not_ingredients(sent):
    asyncio.run(_direct._direct_sds_draft([], None, "AU", lang="en",
                                          source={"source_session_id": "s", "source_msds_id": 7}))
    assert sent == [{"lang": "en", "source_session_id": "s", "source_msds_id": 7, "region": "AU"}]


def test_old_payload_unchanged(sent):
    asyncio.run(_direct._direct_sds_draft([{"chemical": "acetone", "concentration": None}], [8], "EU",
                                          lang="en"))
    assert sent == [{"lang": "en", "ingredients": [{"chemical": "acetone", "concentration": None}],
                     "sections": [8], "region": "EU"}]


def _converted() -> dict:
    cite = {"chemical": "Product X", "supplier": "Acme", "revision_date": "2024-01-01", "source": "source_sds"}

    def carried(n, text, missing=()):
        return {"section": n, "title": f"Section {n}", "basis": "source_sds", "drafted": True,
                "content": [{"chemical": "Product X", "content": text, "citation": cite}],
                "citations": [cite], "missing_inputs": list(missing), "notes": ["Copied from your SDS."]}

    return {
        "notice": "DRAFT",
        "sections": {"8": carried(8, "OEL text from the original", ["target_review"]),
                     "9": carried(9, "Flash point 12 C"),
                     "14": carried(14, "UN 1993", ["target_review"])},
        "source": {"type": "sds_upload", "msds_id": 7, "chemical_name": "Product X", "supplier": "Acme",
                   "region": "EU", "revision_date": "2024-01-01"},
        "changes": [
            {"section": 2, "change": "recalculated", "reason": "eu_clp_reference_only",
             "original": "H225 Highly flammable\nH319 Eye irritation", "new": "H225"},
            {"section": 9, "change": "carried_over", "reason": "carried_unchanged",
             "original": "Flash point 12 C", "new": "Flash point 12 C"},
            {"section": 15, "change": "replaced", "reason": "regulatory_lists_for_target",
             "original": None, "new": None},
        ],
    }


def test_copied_sections_are_printed_even_9_and_14():
    text = _format_full_draft(_converted(), "en", [8, 9, 14])
    for body in ("OEL text from the original", "Flash point 12 C", "UN 1993"):
        assert f"```\n{body}\n```" in text, body
    assert "copied from the SDS you uploaded" in text
    assert "`target_review`" in text


def test_a_derived_section_9_still_prints_no_value():
    data = _converted()
    data["sections"]["9"] = {**data["sections"]["9"], "basis": "user_must_provide"}
    assert "Flash point 12 C\n```" not in _format_full_draft(data, "en", [9])


def test_source_and_every_change_are_printed():
    text = _format_full_draft(_converted(), "en", [8, 9, 14])
    assert "**Converted from the SDS you uploaded:** Product X · Acme · EU · 2024-01-01 (`msds_id` 7)" in text
    assert "## Changes from the original SDS" in text
    for row in ("- §2 · `recalculated` · `eu_clp_reference_only`",
                "- §9 · `carried_over` · `carried_unchanged`",
                "- §15 · `replaced` · `regulatory_lists_for_target`"):
        assert row in text, row
    assert "    > H225 Highly flammable\n    > H319 Eye irritation" in text


def test_formulation_draft_has_no_conversion_blocks():
    data = _converted()
    del data["source"], data["changes"]
    text = _format_full_draft(data, "en", [8])
    assert "Converted from" not in text and "Changes from the original" not in text


class _Status(_Client):
    status, body = 404, {"detail": "SDS not found in this session"}

    async def post(self, url, json=None, headers=None):
        _Client.sent.append(json)
        import httpx
        return httpx.Response(self.status, json=self.body, request=httpx.Request("POST", url))


@pytest.mark.parametrize("status", [403, 404])
def test_not_in_session_gets_the_conversion_sentence(monkeypatch, status):
    _Status.status, _Status.body = status, {"detail": "SDS not found in this session"}
    monkeypatch.setattr(_direct.httpx, "AsyncClient", _Status)
    set_caller_credential("sk-msds-test")
    try:
        text = _call({"source_session_id": "s", "source_msds_id": 7, "lang": "en"})
    finally:
        set_caller_credential(None)
    assert text == _s._SDS_FULL_STRINGS["en"]["not_found"], text


def test_backend_reason_reaches_the_caller_on_422(monkeypatch):
    _Status.status, _Status.body = 422, {"detail": "the uploaded SDS has no composition or CAS number to draft from"}
    monkeypatch.setattr(_direct.httpx, "AsyncClient", _Status)
    set_caller_credential("sk-msds-test")
    try:
        text = _call({"source_session_id": "s", "source_msds_id": 7})
    finally:
        set_caller_credential(None)
    assert "the uploaded SDS has no composition" in text, text


def test_formulation_404_is_not_swallowed(monkeypatch):
    _Status.status, _Status.body = 404, {"detail": "nope"}
    monkeypatch.setattr(_direct.httpx, "AsyncClient", _Status)
    set_caller_credential("sk-msds-test")
    try:
        text = _call({"ingredients": [{"chemical": "acetone"}]})
    finally:
        set_caller_credential(None)
    # The error text itself differs by SDK version; what matters is that a formulation
    # call is not answered with the conversion's "not in this session" sentence.
    assert text and text != _s._SDS_FULL_STRINGS["en"]["not_found"], text
