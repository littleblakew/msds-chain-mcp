"""CI-428：整份列表都是名字相近的猜测时，要在列表前说出来。

后端 `with_reason` 信封在「列表非空、每一行都低于身份门槛」时置 `no_identity_match`，
并给每行 `identity_grade`。不说出来的话，抬头「Found N result(s)」读起来就是「找到了」，
宿主模型会从第一行取 CAS 回给用户。

判据落在模型读到的文本和 structuredContent 上；老后端不给这两个字段时输出不变。
"""
from tests.rendering.test_cas_mismatch import ORDINARY_ROW, _search

GUESS_ROW = {
    "id": 3, "cas_number": "1234-56-7", "name": "Some Unrelated Ester",
    "match_type": "vector", "identity_grade": False,
}

WARNING = "None of these could be confirmed as"


def test_all_guesses_says_none_is_confirmed():
    txt, struct = _search({"chemicals": [GUESS_ROW], "unresolved": None,
                           "no_identity_match": True})

    assert WARNING in txt
    assert "Do not take a CAS number" in txt
    # 门槛分不开「俗名指向正主」与「不相干」，所以不许断言「都不是」
    assert "is the substance you searched for" not in txt
    # 警告在列表行之前，不是埋在尾部
    assert txt.index(WARNING) < txt.index("Some Unrelated Ester")
    assert struct["no_identity_match"] is True
    assert struct["results"][0]["included_in_assessment"] is False


def test_identity_rows_stay_in_assessment():
    row = {**ORDINARY_ROW, "identity_grade": True}
    txt, struct = _search({"chemicals": [row, GUESS_ROW], "unresolved": None,
                           "no_identity_match": False})

    assert WARNING not in txt
    assert struct["no_identity_match"] is False
    by_name = {r["name"]: r for r in struct["results"]}
    assert by_name["Acetone"]["included_in_assessment"] is True
    assert by_name["Some Unrelated Ester"]["included_in_assessment"] is False


def test_old_backend_without_fields_is_unchanged():
    """老后端：裸 list、行上没有 identity_grade ⇒ 不加警告，普通行仍进判定。"""
    txt, struct = _search([ORDINARY_ROW])

    assert WARNING not in txt
    assert struct["no_identity_match"] is False
    assert struct["results"][0]["included_in_assessment"] is True
