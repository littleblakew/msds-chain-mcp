"""CI-1695：PPE / 应急 / 废弃处置按同 CAS 另一份 SDS 的分类加严时，那句「是哪一家说的」进**文本**面。

这三个工具的文本面先渲染来源形态披露（「本回答依据的那份 SDS 是 5% 制剂…」），而结论里的
加严来自另一份 SDS。后端已在 `hazard_classification_conflict_note` 点名那一份的 supplier +
修订日；文本面不渲染它 ⇒ 模型读到的是「依据 5% 制剂那份」+ 一个没有出处的加严。
storage 那条在 `test_storage_conflict_attribution.py`，本文件守其余三条。
"""
import asyncio

import pytest

import server

_NOTE = ("⚠️ The SDS cited above does not carry this classification, but another SDS we hold "
         "for the same CAS does: H314 (Example Supplier / 2020-01-01). The PPE level here is set "
         "from the MORE severe classification, not from the cited sheet.")
_PREP = ("⚠️ The SDS this answer is based on describes a PREPARATION containing this "
         "substance at 5% by weight, not the pure substance.")


def _item(note):
    return {
        "chemical_name": "Sodium hypochlorite", "chemical": "Sodium hypochlorite", "cas": "7681-52-9",
        "preparation_disclosure": _PREP,
        "hazard_classification_conflict": {"codes": [{"code": "H314"}]} if note else None,
        "hazard_classification_conflict_note": note,
        # PPE
        "signal_word": "Danger", "minimum_ppe_level": "high",
        "ppe": {"gloves": ["Nitrile gloves"], "eye": ["Face shield"], "respiratory": [], "body": [], "other": []},
        # waste
        "waste_classification": "alkaline_waste", "data_source": "msds_parsed",
        # emergency
        "scenario": "spill", "immediate_actions": ["Evacuate the area"],
    }


_CASES = {
    "ppe": ("_direct_ppe", lambda: server.get_ppe_recommendation(["sodium hypochlorite"]),
            lambda it: {"results": [it], "documents": [], "unresolved": []}, "Nitrile gloves"),
    "waste": ("_direct_waste", lambda: server.get_waste_disposal(["sodium hypochlorite"]),
              lambda it: {"results": [it], "unresolved": []}, "alkaline_waste"),
    "emergency": ("_direct_emergency", lambda: server.get_emergency_response("sodium hypochlorite", "spill"),
                  lambda it: it, "Evacuate the area"),
}


def _run(kind, note):
    attr, call, wrap, _ = _CASES[kind]

    async def _fake(*_a, **_k):
        return wrap(_item(note))
    orig = getattr(server, attr)
    setattr(server, attr, _fake)
    try:
        res = asyncio.run(call())
        return res.content[0].text if hasattr(res, "content") else res
    finally:
        setattr(server, attr, orig)


@pytest.mark.parametrize("kind", sorted(_CASES))
def test_conflict_note_follows_the_form_disclosure(kind):
    txt = _run(kind, _NOTE)
    assert _NOTE in txt, f"{kind}：加严的出处没进文本面 —— {txt!r}"
    # 单独一条列表项：不能被 Markdown 并进上一条「依据那份 SDS」的披露里。
    assert f"\n- {_NOTE}" in txt, txt
    assert "5% by weight" in txt
    # 紧跟在「依据那份 SDS」之后，读者先读到的就是更正，不是在结论之后才看到。
    assert txt.index(_NOTE) > txt.index("5% by weight")
    assert _CASES[kind][3] in txt, "披露不能挤掉工具正文"


@pytest.mark.parametrize("kind", sorted(_CASES))
def test_no_conflict_means_no_extra_sentence(kind):
    txt = _run(kind, None)
    assert "another SDS" not in txt
    assert "5% by weight" in txt and _CASES[kind][3] in txt
