"""`search_chemical_database` on an empty wallet (backend 402).

The tool used to answer every non-200 with "search failed, try a different name": the model
retried, the user never saw the upgrade path, and the call log recorded a success.

| guard | smallest change that turns it red |
|---|---|
| `test_402_says_not_run_with_the_upgrade_link` | drop the `_billed_json(res)` call on 402 |
| `test_402_is_logged_as_a_failure` | drop both the `_billed_json(res)` call and the `success, error_msg` assignment (either one alone still logs the failure) |
| `test_other_errors_keep_the_generic_sentence` | route every non-200 through `_billed_json` |

Async cases use `asyncio.run` (no pytest-asyncio in requirements-dev.txt).
"""
import asyncio

import httpx
import pytest

import server
from msds_mcp import lookup_tools
from request_identity import set_caller_credential

_DETAIL = {"error": "credit_floor", "balance": 0.0,
           "message": "Today's free credits are used up. They reset at 00:00 UTC. "
                      "Upgrade to keep going now: https://msdschain.lagentbot.com/pricing",
           "upgrade_url": "https://msdschain.lagentbot.com/pricing",
           "resets_at": "2026-11-02T00:00:00+00:00"}


def _client(status: int, body: dict):
    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None):
            return httpx.Response(status, json=body, request=httpx.Request("GET", url))
    return _C


@pytest.fixture
def logged(monkeypatch):
    box: list = []

    async def _capture(tool_name, chemicals, ms, success, error_message=None, *a, **kw):
        box.append({"tool": tool_name, "success": success, "error": error_message})

    monkeypatch.setattr(server, "_log_call", _capture)
    set_caller_credential("sk-msds-test")
    yield box
    set_caller_credential(None)


def _search(monkeypatch, status, body):
    monkeypatch.setattr(lookup_tools.httpx, "AsyncClient", _client(status, body))
    res = asyncio.run(server.search_chemical_database(query="acetone"))
    content = res.content if hasattr(res, "content") else [res]
    return "\n".join(getattr(b, "text", b if isinstance(b, str) else "") for b in content)


def test_402_says_not_run_with_the_upgrade_link(monkeypatch, logged):
    text = _search(monkeypatch, 402, {"detail": _DETAIL})
    assert "NOT run" in text and "https://msdschain.lagentbot.com/pricing" in text, text
    assert "Try a different name" not in text


def test_402_is_logged_as_a_failure(monkeypatch, logged):
    _search(monkeypatch, 402, {"detail": _DETAIL})
    rows = [r for r in logged if r["tool"] == "search_chemical_database"]
    assert rows and rows[-1]["success"] is False, logged
    # growth counts empty-wallet hits with `error_message ILIKE '%exhaust%'`.
    assert "exhaust" in (rows[-1]["error"] or "").lower(), rows


def test_other_errors_keep_the_generic_sentence(monkeypatch, logged):
    text = _search(monkeypatch, 500, {"detail": "boom"})
    assert "Chemical search failed (HTTP 500)" in text, text
