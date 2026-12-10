"""CI-1725：后端在每个落点都可能回 `precursor_disclosure`，它必须出现在**每个工具的文本**里。

后端 CI-1725 第二刀起，`/api/v2` 全部、`/chemicals`（with_reason）、`/quick-chat` 在本请求
审计到管制清单命中时都回顶层 `precursor_disclosure`。`_expose()` 让它进 structuredContent；
而文本面原先只有 4 个工具自己渲染（CI-553）。`_reported` 里的 `_relay_precursor_disclosure`
把它补到其余工具的文本最前面。

判据形状照抄 `test_language_note_text.py`：替身在 HTTP 层、按 `list_tools()` 全量扫、
「跑到了」＝真的发过 HTTP 请求。

## 变异记录

- 把 `_relay_precursor_disclosure(...)` 从 `_reported` 里撤掉 ⇒
  `test_disclosure_reaches_the_text_of_every_tool_that_carries_it` 红。
- 把 `block[0] in content[0].text` 那个幂等判断删掉 ⇒
  `test_header_appears_once_even_where_the_tool_renders_it_itself` 红（CI-553 的 4 个工具播两遍）。
- 把渲染失败的 `except` 改成 `raise` ⇒ `test_a_broken_entry_never_costs_the_answer` 红。
- 删掉 `get_sds_document` / `search_chemical_database` / `check_regulatory_compliance` 里的
  `**_precursor_disclosure_of(...)` ⇒ 第一条在点名处红（手拼白名单不会自动带上新键）。
  （`get_sds_document` 有原件那条分支由 `test_get_sds_document_discloses_when_the_original_is_on_file` 抓。）
"""
import asyncio
import inspect

import pytest

import server
from mcp.types import CallToolRequestParams, CallToolResult, TextContent
from request_identity import set_caller_credential

_STATEMENT = ("This substance is listed as a drug precursor (DEA List II). Supply and "
              "transfer may be subject to registration and record-keeping requirements.")
_ENTRY = {"cas": "67-64-1", "query_name": "acetone", "matched_name": "Acetone",
          "regime": "drug_precursor", "tier": "DEA List II",
          "authority": "US DEA", "note": "", "statement": _STATEMENT}

_ITEM = {"chemical_name": "acetone", "cas": "67-64-1", "level": "high",
         "chemical": "acetone", "description": "irritant", "storage_class": "general"}
_PAYLOAD = {
    "results": [_ITEM], "chemicals": [_ITEM], "warnings": [_ITEM], "pairs": [_ITEM],
    "risk_warnings": [_ITEM], "source_info": dict(_ITEM), "sections": [_ITEM],
    "alternatives": [_ITEM], "tool_results": [_ITEM],
    "answer": "x", "url": "https://example.invalid/y.pdf", "session_id": "S1",
    "precursor_disclosure": [_ENTRY], **_ITEM,
}

_ARGS = {
    "chemicals": ["acetone", "bleach"], "chemical": "acetone", "session_id": "S1",
    "steps": [{"chemicals": ["acetone", "bleach"]}],
    "question": "hazards?", "protocol": "mix a and b", "section": 4,
    "url": "https://example.invalid/y.pdf", "file_path": "/tmp/x.pdf",
    "region": "EU", "days": 7, "scenario": "spill",
    "experiment_name": "probe run", "query": "acetone", "protocol_text": "mix a then b",
    "chemical_a": "acetone", "chemical_b": "bleach",
    "pdf_source": "data:application/pdf;base64,JVBERi0xLjQK",
    "ingredients": [{"chemical": "acetone", "concentration": "60%"}],
}

_HTTP_HITS = {"n": 0}
_BODY = {"payload": _PAYLOAD}


class _Resp:
    status_code = 200
    headers: dict = {}

    def json(self):
        return _BODY["payload"]

    def raise_for_status(self):
        pass


class _Client:
    def __init__(self, *a, **k): ...
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False

    async def post(self, *a, **k):
        _HTTP_HITS["n"] += 1
        return _Resp()

    async def get(self, *a, **k):
        _HTTP_HITS["n"] += 1
        return _Resp()


@pytest.fixture(autouse=True)
def _harness(monkeypatch):
    async def _noop(*a, **kw):
        return None
    monkeypatch.setattr(server.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(server, "_log_call", _noop)
    set_caller_credential("sk-msds-test")
    yield
    set_caller_credential(None)
    _BODY["payload"] = _PAYLOAD


def _text_of(res) -> str:
    blocks = getattr(res, "content", None) or []
    return "\n".join(t for b in blocks if (t := getattr(b, "text", None)))


def _header() -> str:
    return server._precursor_disclosure_block({"precursor_disclosure": [_ENTRY]})[0]


def _call_every_tool():
    """→ {工具名: 结果}，只收真打过后端的；外加一次 HTTP 都没发的清单。"""
    results, never = {}, []
    for tool in asyncio.run(server.mcp.list_tools()):
        fn = getattr(server, tool.name, None)
        if fn is None:
            continue
        # `ingredients` is optional only because the upload-conversion path of
        # draft_sds_sections replaces it; every other call of that tool needs it.
        required = [p for p, v in inspect.signature(fn).parameters.items()
                    if v.default is v.empty
                    or (tool.name == "draft_sds_sections" and p == "ingredients")]
        args = {p: _ARGS[p] for p in required if p in _ARGS}
        before = _HTTP_HITS["n"]
        try:
            res = asyncio.run(server.mcp._handle_call_tool(
                None, CallToolRequestParams(name=tool.name, arguments=args)))
        except Exception:
            res = None
        if _HTTP_HITS["n"] == before:
            never.append(tool.name)
            continue
        if res is not None:
            results[tool.name] = res
    return results, never


def _carried(results) -> list[str]:
    return [n for n, r in results.items()
            if isinstance(r.structured_content, dict)
            and r.structured_content.get("precursor_disclosure")]


def test_disclosure_reaches_the_text_of_every_tool_that_carries_it():
    """本票判据：structuredContent 里带了披露 ⇒ 文本里逐字有那句 `statement`。"""
    results, never = _call_every_tool()
    assert not never, f"这些工具一次 HTTP 都没发（缺参数）：{never}"
    carried = _carried(results)
    missing = [n for n in carried if _STATEMENT not in _text_of(results[n])]
    assert not missing, f"披露只在 structuredContent、没进文本：{missing}"
    # 没有这一条，`carried` 为空时上面是空跑。
    assert len(carried) >= 10, f"只有 {len(carried)} 个工具带了披露：{carried}"
    # 点名：触发本票的两个工具 + 三个手拼 structuredContent 的（掉出 `carried` 时上面两条都还是绿的）。
    for pinned in ("get_sds_section", "get_sds_document", "search_chemical_database",
                   "check_regulatory_compliance", "ask_chemical_safety"):
        assert pinned in carried, f"{pinned} 没把 precursor_disclosure 带进 structuredContent"


def test_header_appears_once_even_where_the_tool_renders_it_itself():
    """CI-553 的 4 个工具自己渲染过 ⇒ 中继不许再播一遍。"""
    results, _ = _call_every_tool()
    doubled = [n for n in _carried(results) if _text_of(results[n]).count(_header()) > 1]
    assert not doubled, f"同一段披露播了两遍：{doubled}"
    assert "check_chemical_compatibility" in results, "前置条件：自渲染的工具得在覆盖面里"


def test_no_disclosure_means_no_change():
    """后端没给（没命中）⇒ 文本里不出现指令也不出现头句。"""
    _BODY["payload"] = {k: v for k, v in _PAYLOAD.items() if k != "precursor_disclosure"}
    results, never = _call_every_tool()
    assert not never
    leaked = [n for n, r in results.items()
              if "[precursor]" in _text_of(r) or _header() in _text_of(r)]
    assert not leaked, f"后端没给披露，这些工具却播了：{leaked}"


def test_relay_leaves_non_text_and_plain_results_alone():
    text_only = CallToolResult(content=[TextContent(type="text", text="body")])
    assert server._relay_precursor_disclosure(text_only) is text_only
    empty = CallToolResult(content=[TextContent(type="text", text="body")],
                           structured_content={"precursor_disclosure": []})
    assert server._relay_precursor_disclosure(empty) is empty
    assert server._relay_precursor_disclosure("plain string") == "plain string"


def test_a_broken_entry_never_costs_the_answer(monkeypatch):
    """渲染披露抛了异常 ⇒ 原样返回答案，不许把用户要的东西换成工具错误。"""
    from msds_mcp import blocks

    def _boom(data):
        raise RuntimeError("render failed")
    monkeypatch.setattr(blocks, "_precursor_disclosure_block", _boom)
    res = CallToolResult(content=[TextContent(type="text", text="the answer")],
                         structured_content={"precursor_disclosure": [_ENTRY]})
    assert server._relay_precursor_disclosure(res) is res


def test_get_sds_document_discloses_when_the_original_is_on_file():
    """取原件有两条分支（有原件 / 没有原件），各自手拼 structuredContent ⇒ 两条都要带。
    全量扫描的载荷没有 `available`，只走到「没有原件」那条；这里补另一条。"""
    _BODY["payload"] = {**_PAYLOAD, "available": True, "pdf_url": "/api/v2/sds-pdf/x",
                        "supplier": "Example Supplier", "revision_date": "2024-01-01"}
    res = asyncio.run(server.mcp._handle_call_tool(
        None, CallToolRequestParams(name="get_sds_document", arguments={"chemical": "acetone"})))
    assert res.structured_content.get("available") is True, "前置条件：没走到有原件那条分支"
    assert res.structured_content.get("precursor_disclosure") == [_ENTRY]
    assert _STATEMENT in _text_of(res)
