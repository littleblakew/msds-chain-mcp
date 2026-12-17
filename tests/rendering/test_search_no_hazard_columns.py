"""CI-1885：搜索列表的普通行不印危害栏。

后端 `/chemicals` 的普通行（解析层 / canonical 臂）只有身份字段：id、cas_number、name、
name_zh、state、type、match_type，没有任何危害字段。工具若照旧读 `flammability` /
`toxicity` 并在取不到时印「—」，那一栏恒为空，宿主模型会把它读成「没有危害」。

判据落在模型读到的文本和 structuredContent 上：普通行不出危害栏、列表尾部说明
这里不含危害数据并指向判定工具，工具描述不承诺后端不给的字段。
"""
import server

from tests.rendering.test_cas_mismatch import ORDINARY_ROW, _search


def test_ordinary_row_prints_no_hazard_column():
    txt, struct = _search([ORDINARY_ROW])

    assert "Flammability" not in txt and "Toxicity" not in txt
    assert "carry no hazard data" in txt
    assert "get_chemical_risk_warnings" in txt
    row = struct["results"][0]
    assert "flammability" not in row and "toxicity" not in row


def test_hazard_footer_only_when_ordinary_rows_are_shown():
    """只有无 CAS / 不一致行时不加那句尾注：无 CAS 行自带供应商 GHS 与披露。"""
    no_cas = {
        "id": 9, "cas_number": None, "name": "Building Block X",
        "record_kind": "substance_no_cas", "included_in_assessment": False,
        "ghs": {"signal_word": "Warning", "hazard_statements": ["H315"]},
    }
    txt, _ = _search([no_cas])

    assert "carry no hazard data" not in txt


def test_description_promises_only_what_the_backend_returns():
    doc = server.search_chemical_database.__doc__ or ""

    assert "NFPA" not in doc
    assert "GHS classification" not in doc
    assert "get_chemical_risk_warnings" in doc
