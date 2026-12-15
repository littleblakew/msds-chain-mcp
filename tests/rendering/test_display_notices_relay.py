"""CI-1856: the backend's `display_notices` (statements that must be shown word for word, such
as a data-source attribution required by a licence) reach the TEXT of every tool, at the top,
with an instruction not to rewrite them.

The backend hangs the key at different depths: top level of `/regulatory-lists`,
`sections["15"]` of `/sds-draft`, every `region_results[]` row of `/compliance`. The relay in
`_reported` finds it by key name at any depth, so the three tools below need no code of their own.

| guard | smallest change that turns it red (each one run) |
|---|---|
| the three tool tests | drop `_relay_display_notices(...)` from `_reported` |
| `test_compliance_relays_row_notices_once` | stop recursing into lists, or drop the de-duplication |
| `test_sds_draft_relays_section_15_notice` | stop recursing into dicts (the compliance test goes red too) |
| `test_notice_already_in_body_is_still_relayed` | skip notices already present in the body (a change to add, not to remove) |
| `test_no_notices_leaves_text_untouched` | prepend the directive unconditionally |
| `test_relay_is_idempotent` | drop the `startswith(block)` check |
"""
import asyncio

import pytest

import server
from mcp.types import CallToolResult, TextContent
from request_identity import set_caller_credential

_NOTICE = "ZZ-ATTRIBUTION: list data from an example open-data portal."
_SCOPE = "ZZ-SCOPE: only the ordinances in our copy were checked."
_DIRECTIVE_HEAD = server._DISPLAY_NOTICES_DIRECTIVE.splitlines()[0]


@pytest.fixture(autouse=True)
def _cred():
    set_caller_credential("sk-msds-test")
    yield
    set_caller_credential(None)


def _text(res) -> str:
    return "\n".join(getattr(b, "text", "") or "" for b in res.content)


def _top_block(text: str) -> str:
    """The relayed block: from the directive up to the first blank line after it."""
    assert text.startswith(_DIRECTIVE_HEAD), text[:300]
    return text.split("\n\n", 1)[0]


def test_regulatory_lists_relays_top_level_notice(monkeypatch):
    async def fake(chemical, lang=None):
        return {"chemical": chemical, "cas": "0-00-0", "count": 1,
                "lists": [{"list": "Example Ordinance", "source": "x", "region": "HK"}],
                "display_notices": [_NOTICE]}
    monkeypatch.setattr(server, "_direct_regulatory_lists", fake)
    text = _text(asyncio.run(server.check_regulatory_lists(chemical="PFOS")))
    assert f"> {_NOTICE}" in _top_block(text)
    assert "Example Ordinance" in text, "the answer itself must still be there"


def test_compliance_relays_row_notices_once(monkeypatch):
    async def fake(chemical, regions, lang=None):
        return {"chemical": chemical, "cas": "0-00-0", "summary_level": "low",
                "region_results": [
                    {"region": "HK", "status": "restricted", "flags": [],
                     "details": f"{_SCOPE}; {_NOTICE}", "display_notices": [_SCOPE, _NOTICE]},
                    {"region": "EU", "status": "compliant", "flags": [], "details": "",
                     "display_notices": []},
                ]}
    monkeypatch.setattr(server, "_direct_compliance", fake)
    text = _text(asyncio.run(server.check_regulatory_compliance(
        chemicals=["a", "b"], regions=["HK", "EU"])))
    block = _top_block(text)
    assert block.count(f"> {_NOTICE}") == 1 and block.count(f"> {_SCOPE}") == 1, block
    assert block.index(_SCOPE) < block.index(_NOTICE), "backend order must be kept"


def test_sds_draft_relays_section_15_notice(monkeypatch):
    async def fake(ingredients, sections, region, lang=None, product=None, **kw):
        return {"notice": "draft", "summary": {}, "sections": {"15": {
            "region": "HK", "lists_checked": [], "scope_note": "scope.",
            "ingredients": [], "display_notices": [_NOTICE]}}}
    monkeypatch.setattr(server, "_direct_sds_draft", fake)
    monkeypatch.setattr(server, "_format_sds_draft", lambda *a, **k: "DRAFT-BODY")
    res = asyncio.run(server.draft_sds_sections(
        ingredients=[{"chemical": "acetone", "concentration": "10%"}], sections=[15], region="HK"))
    text = _text(res)
    assert f"> {_NOTICE}" in _top_block(text) and "DRAFT-BODY" in text


def test_notice_already_in_body_is_still_relayed():
    """The body holding the sentence is not enough: the instruction not to rewrite it is the point."""
    res = CallToolResult(content=[TextContent(type="text", text=f"body {_NOTICE}")],
                         structured_content={"display_notices": [_NOTICE]})
    out = _text(server._relay_display_notices(res))
    assert f"> {_NOTICE}" in _top_block(out) and out.endswith(f"body {_NOTICE}")


def test_no_notices_leaves_text_untouched():
    for sc in ({}, {"display_notices": []}, {"rows": [{"display_notices": None}]}):
        res = CallToolResult(content=[TextContent(type="text", text="body")], structured_content=sc)
        assert server._relay_display_notices(res) is res


def test_relay_is_idempotent():
    res = CallToolResult(content=[TextContent(type="text", text="body")],
                         structured_content={"x": [{"display_notices": [_NOTICE]}]})
    once = server._relay_display_notices(res)
    assert server._relay_display_notices(once) is once
