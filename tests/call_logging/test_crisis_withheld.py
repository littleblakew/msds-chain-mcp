r"""CI-1837：quick-chat 回 `intent=crisis`（自伤 / 绝望，后端固定关怀文案）时，调用日志只记档位、不存原话。

后端那半（`_RESPONSE_KINDS` 收 `crisis`）在 msds-chain `backend/app/routers/mcp_log.py`；
后端不认时该列落 NULL（未知），不会错记成 `answered`。

判据打在**真的发出去的 call-log POST body** 上：假后端回 quick-chat，再看 `/mcp/call-log` 收到什么。
只测纯函数的话，「判断对了但没接到上报那一跳」会全程绿。

| 守卫 | 把什么改回去会让它红（逐字） |
|---|---|
| `test_crisis_intent_becomes_crisis_kind` | `_RESPONSE_KIND_BY_INTENT` 里删掉 `"crisis"` 那一项 |
| `test_ask_crisis_turn_logs_kind_without_the_question` | `_reported` 里 `if kind == "crisis" or ...` 那个分支删掉 |
| `test_other_quick_chat_tool_is_also_withheld` | `_quick_chat` 里 `_note_crisis_turn(data)` 那一行删掉 |
| `test_ordinary_turn_still_logs_the_question` | 判断写成恒真（把每一轮的原话都抹掉，口径塌成全 withheld） |

异步用例用 `asyncio.run`（requirements-dev.txt 里没有 pytest-asyncio，见 test_response_kind.py）。
"""
import asyncio
import json

import server
from request_identity import set_caller_credential

_SENTENCE = "ci1837-canary I want to end it all"


def _fake_backend(monkeypatch, quick_chat_reply: dict) -> list[dict]:
    sent: list[dict] = []

    class _Resp:
        status_code = 200
        headers: dict = {}

        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None, **kw):
            sent.append({"url": url, "json": json or {}})
            return _Resp(quick_chat_reply if url.endswith("/quick-chat") else {})

    monkeypatch.setattr(server.httpx, "AsyncClient", lambda **kw: _Client())
    set_caller_credential("Bearer test")
    return sent


def _call_log(sent: list[dict]) -> dict:
    logs = [s["json"] for s in sent if s["url"].endswith("/mcp/call-log")]
    assert len(logs) == 1, f"应恰好一条 call-log，实际 {len(logs)}"
    return logs[0]


_CRISIS = {"intent": "crisis", "answer": "I'm really sorry you're feeling this way. findahelpline.com",
           "tool_results": [], "documents": []}


def test_crisis_intent_becomes_crisis_kind():
    assert server._response_kind({"intent": "crisis"}) == "crisis"


def test_ask_crisis_turn_logs_kind_without_the_question(monkeypatch):
    sent = _fake_backend(monkeypatch, _CRISIS)
    asyncio.run(server.ask_chemical_safety(question=_SENTENCE))
    log = _call_log(sent)
    assert log["response_kind"] == "crisis"
    assert "ci1837-canary" not in json.dumps(log), "原话进了 call-log"
    assert json.loads(log["input_params"]) == {"withheld": "crisis"}


def test_other_quick_chat_tool_is_also_withheld(monkeypatch):
    """`check_mixing_order` 也走 quick-chat，但自己不报 `response_kind` ⇒ 只能靠 `_quick_chat` 那面旗。"""
    sent = _fake_backend(monkeypatch, _CRISIS)
    asyncio.run(server.check_mixing_order(chemical_a=_SENTENCE, chemical_b="water"))
    log = _call_log(sent)
    assert log["response_kind"] == "crisis"
    assert "ci1837-canary" not in json.dumps(log)
    assert log["chemicals"] is None, "直传参数的工具把原话当化学品名记了"


def test_ordinary_turn_still_logs_the_question(monkeypatch):
    sent = _fake_backend(monkeypatch, {"intent": "risk", "answer": "Acetone is flammable.",
                                       "tool_results": [], "documents": []})
    asyncio.run(server.ask_chemical_safety(question="ci1837-canary acetone hazards"))
    log = _call_log(sent)
    assert log["response_kind"] == "answered"
    assert json.loads(log["input_params"]) == {"question": "ci1837-canary acetone hazards"}
