r"""CI-1755: `check_regulatory_compliance` makes one backend call, and one charge, per chemical.
When the wallet empties part-way, the chemicals already checked were paid for, so they must be
delivered, with the rest named as not checked. Only a 402 on the first chemical (nothing paid
for) may replace the answer with the empty-wallet result.

| guard | what reverting makes it fail |
|---|---|
| `test_paid_results_survive_a_mid_batch_402` | let the 402 escape the loop (paid results dropped) |
| `test_unchecked_are_named_and_not_judged` | drop the closing block, or list a checked chemical as unchecked |
| `test_structured_content_lists_unchecked` | drop the `unchecked` key |
| `test_usage_line_counts_the_paid_calls` | reset or skip the usage tally on the partial path |
| `test_402_on_first_chemical_is_still_the_empty_wallet_result` | swallow the 402 when nothing was checked |
| `test_unmetered_results_before_the_402_are_still_the_empty_wallet_result` | decide on `results` being non-empty instead of on a charge |
| `test_off_origin_upgrade_link_is_replaced` | use the backend `upgrade_url` without `allowed_upgrade_link` |

Async cases use `asyncio.run` (no pytest-asyncio in requirements-dev.txt).
"""
import asyncio

import server

_DETAIL = {
    "error": "credit_floor", "balance": 0.0,
    "message": "Today's free credits are used up. They reset at 00:00 UTC.",
    "upgrade_url": "https://msdschain.lagentbot.com/pricing",
    "resets_at": "2026-11-02T00:00:00+00:00",
}


class _Resp:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        return None

    @property
    def text(self):
        return str(self._body)


def _ok(chemical):
    return _Resp(200, {"chemical": chemical, "cas": "0-00-0", "summary_level": "low",
                       "region_results": []},
                 {"X-Msds-Credits-Cost": "3", "X-Msds-Credits-Balance": "0",
                  "X-Msds-Credits-Reason": ""})


def _run(monkeypatch, chemicals, paid, detail=_DETAIL):
    """The first `paid` chemicals succeed (3 credits each), every later one gets a 402."""
    calls = []

    async def _fake(chemical, regions, lang=None):
        calls.append(chemical)
        if len(calls) <= paid:
            return server._billed_json(_ok(chemical))
        return server._billed_json(_Resp(402, {"detail": detail}))

    monkeypatch.setattr(server, "_direct_compliance", _fake)
    res = asyncio.run(server.check_regulatory_compliance(chemicals=chemicals, regions=["EU"]))
    return res, calls


def _text(res):
    return "\n".join(getattr(b, "text", "") or "" for b in res.content)


_CHEMS = ["acetone", "methanol", "toluene", "benzene"]


def test_paid_results_survive_a_mid_batch_402(monkeypatch):
    res, calls = _run(monkeypatch, _CHEMS, paid=2)
    text = _text(res)
    assert calls == ["acetone", "methanol", "toluene"]  # stops at the first 402
    assert "### acetone" in text and "### methanol" in text
    assert not res.is_error


def test_unchecked_are_named_and_not_judged(monkeypatch):
    text = _text(_run(monkeypatch, _CHEMS, paid=2)[0])
    tail = text.split("Not checked", 1)[1]
    assert "2 of 4" in text
    assert "toluene, benzene" in tail and "acetone" not in tail
    assert "### toluene" not in text and "### benzene" not in text
    assert _DETAIL["message"] in tail
    assert "https://msdschain.lagentbot.com/pricing" in tail


def test_structured_content_lists_unchecked(monkeypatch):
    sc = _run(monkeypatch, _CHEMS, paid=2)[0].structured_content
    assert sc["unchecked"] == ["toluene", "benzene"]
    assert sc["unchecked_reason"] == "credits_exhausted"
    assert [r["chemical"] for r in sc["results"]] == ["acetone", "methanol"]


def test_usage_line_counts_the_paid_calls(monkeypatch):
    assert "used 6 credits" in _text(_run(monkeypatch, _CHEMS, paid=2)[0])


def test_full_batch_has_no_unchecked_key(monkeypatch):
    res = _run(monkeypatch, ["acetone", "methanol"], paid=2)[0]
    assert "unchecked" not in res.structured_content
    assert "Not checked" not in _text(res)


def test_402_on_first_chemical_is_still_the_empty_wallet_result(monkeypatch):
    res, calls = _run(monkeypatch, _CHEMS, paid=0)
    assert calls == ["acetone"]
    assert "NOT run" in _text(res) and res.structured_content is None


def test_unmetered_results_before_the_402_are_still_the_empty_wallet_result(monkeypatch):
    """An unresolved name can come back with no charge; nothing was paid, so nothing to deliver."""
    calls = []

    async def _fake(chemical, regions, lang=None):
        calls.append(chemical)
        if len(calls) == 1:
            return server._billed_json(_Resp(200, {"chemical": chemical, "cas": None,
                                                   "region_results": [], "unresolved": True}))
        return server._billed_json(_Resp(402, {"detail": _DETAIL}))

    monkeypatch.setattr(server, "_direct_compliance", _fake)
    res = asyncio.run(server.check_regulatory_compliance(chemicals=_CHEMS, regions=["EU"]))
    assert calls == ["acetone", "methanol"]
    assert "NOT run" in _text(res) and res.structured_content is None


def test_off_origin_upgrade_link_is_replaced(monkeypatch):
    evil = dict(_DETAIL, upgrade_url="https://evil.example/pricing")
    text = _text(_run(monkeypatch, _CHEMS, paid=1, detail=evil)[0])
    assert "evil.example" not in text
