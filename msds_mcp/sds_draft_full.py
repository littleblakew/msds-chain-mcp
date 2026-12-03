"""Render the per-section shape of `/api/v2/sds-draft` (CI-1700): any of Sections 1-16.

The backend answers in this shape whenever a section other than 8 / 15 is requested.
Every section is `{section, title, basis, drafted, content, citations, missing_inputs,
notes}`; `basis` says where the text came from and is printed under every heading.

🔴 Rendering red lines, on top of the CI-1138 ones kept by the shared helpers:
  ① `drafted=false` is said out loud, with the backend's `notes` (why) and its
     `missing_inputs` (what the user must supply). A section that was not drafted is
     never left out of the text: an LLM reading a gap-free list would call it complete.
  ② Sections 9 and 14 (`user_must_provide`) carry no values at all: only the fields
     the user must fill in. Nothing here may print a number for them.
  ③ Section 2 is printed only from what the backend computed; an undetermined hazard
     class is listed as undetermined, never folded into "not classified".
  ④ Backend sentences (`notes`, `notice`, `disclaimer`) are already localized and are
     printed verbatim; this module only adds labels.
"""
from __future__ import annotations

from msds_mcp.sds_authoring import (_SDS_DRAFT_STRINGS, _draft_blocks, _draft_flat, _draft_gaps,
                                    _draft_not_drafted, _draft_s15_body, _draft_who)

# Labels only. `basis` keys are the backend's machine values.
_SDS_FULL_STRINGS = {
    "en": {"basis": "Basis",
           "bases": {"user_input": "your input",
                     "calculated": "calculated from the composition",
                     "ingredient_sds": "quoted from each ingredient's supplier SDS, per ingredient",
                     "ingredient_listing": "listed per ingredient; no value for the mixture as a whole",
                     "user_must_provide": "you must provide this: it cannot be derived from the ingredients",
                     "template": "fixed template"},
           "needs_input": "Needs your input", "drafted": "Drafted", "not_drafted": "Not drafted",
           "classified": "Classified", "not_classified": "Not classified",
           "undetermined": "Not determined (this does NOT mean no hazard)",
           "provisional": "provisional, data gaps remain",
           "signal_word": "Signal word", "signal_undetermined": "not determined",
           "hazard_statements": "Hazard statements", "pictograms": "Pictograms",
           "revision_date": "Revision date", "abbreviations": "Abbreviations"},
    "zh": {"basis": "依据",
           "bases": {"user_input": "你提供的信息",
                     "calculated": "按成分计算",
                     "ingredient_sds": "逐成分摘自各自的供应商 SDS",
                     "ingredient_listing": "逐成分列出，不给混合物整体的数值",
                     "user_must_provide": "需由你提供：无法从成分推出",
                     "template": "固定模板"},
           "needs_input": "需你补充", "drafted": "已起草", "not_drafted": "未起草",
           "classified": "已分类", "not_classified": "不分类",
           "undetermined": "未能判定（这不等于没有危害）",
           "provisional": "暂定，仍有数据缺口",
           "signal_word": "信号词", "signal_undetermined": "未能判定",
           "hazard_statements": "危险说明", "pictograms": "象形图",
           "revision_date": "修订日期", "abbreviations": "缩写"},
    "zh-TW": {"basis": "依據",
              "bases": {"user_input": "你提供的資訊",
                        "calculated": "依成分計算",
                        "ingredient_sds": "逐成分摘自各自的供應商 SDS",
                        "ingredient_listing": "逐成分列出，不給混合物整體的數值",
                        "user_must_provide": "需由你提供：無法從成分推出",
                        "template": "固定範本"},
              "needs_input": "需你補充", "drafted": "已起草", "not_drafted": "未起草",
              "classified": "已分類", "not_classified": "不分類",
              "undetermined": "未能判定（這不等於沒有危害）",
              "provisional": "暫定，仍有資料缺口",
              "signal_word": "警示語", "signal_undetermined": "未能判定",
              "hazard_statements": "危害警告訊息", "pictograms": "危害圖式",
              "revision_date": "修訂日期", "abbreviations": "縮寫"},
    "ja": {"basis": "根拠",
           "bases": {"user_input": "ご入力の情報",
                     "calculated": "組成から計算",
                     "ingredient_sds": "成分ごとに各サプライヤーSDSから引用",
                     "ingredient_listing": "成分ごとに列挙（混合物全体の値は示さない）",
                     "user_must_provide": "ご提供が必要：成分からは導けません",
                     "template": "定型文"},
           "needs_input": "ご入力が必要", "drafted": "作成済み", "not_drafted": "未作成",
           "classified": "分類済み", "not_classified": "区分に該当しない",
           "undetermined": "判定できず（危険有害性がないという意味ではありません）",
           "provisional": "暫定、データの欠落あり",
           "signal_word": "注意喚起語", "signal_undetermined": "判定できず",
           "hazard_statements": "危険有害性情報", "pictograms": "絵表示",
           "revision_date": "改訂日", "abbreviations": "略語"},
    "de": {"basis": "Grundlage",
           "bases": {"user_input": "Ihre Angaben",
                     "calculated": "aus der Zusammensetzung berechnet",
                     "ingredient_sds": "je Bestandteil aus dessen Lieferanten-SDB zitiert",
                     "ingredient_listing": "je Bestandteil aufgeführt; kein Wert für das Gemisch als Ganzes",
                     "user_must_provide": "von Ihnen anzugeben: nicht aus den Bestandteilen ableitbar",
                     "template": "feste Vorlage"},
           "needs_input": "Ihre Angaben fehlen", "drafted": "Entworfen", "not_drafted": "Nicht entworfen",
           "classified": "Eingestuft", "not_classified": "Nicht eingestuft",
           "undetermined": "Nicht bestimmt (das heißt NICHT, dass keine Gefahr besteht)",
           "provisional": "vorläufig, Datenlücken bestehen",
           "signal_word": "Signalwort", "signal_undetermined": "nicht bestimmt",
           "hazard_statements": "Gefahrenhinweise", "pictograms": "Piktogramme",
           "revision_date": "Überarbeitungsdatum", "abbreviations": "Abkürzungen"},
    "id": {"basis": "Dasar",
           "bases": {"user_input": "masukan Anda",
                     "calculated": "dihitung dari komposisi",
                     "ingredient_sds": "dikutip dari SDS pemasok tiap bahan, per bahan",
                     "ingredient_listing": "dicantumkan per bahan; tanpa nilai untuk campuran secara keseluruhan",
                     "user_must_provide": "harus Anda isi: tidak dapat diturunkan dari bahan",
                     "template": "templat tetap"},
           "needs_input": "Perlu masukan Anda", "drafted": "Sudah disusun", "not_drafted": "Belum disusun",
           "classified": "Diklasifikasikan", "not_classified": "Tidak diklasifikasikan",
           "undetermined": "Tidak dapat ditentukan (ini TIDAK berarti tidak berbahaya)",
           "provisional": "sementara, masih ada kekurangan data",
           "signal_word": "Kata sinyal", "signal_undetermined": "tidak dapat ditentukan",
           "hazard_statements": "Pernyataan bahaya", "pictograms": "Piktogram",
           "revision_date": "Tanggal revisi", "abbreviations": "Singkatan"},
    "ko": {"basis": "근거",
           "bases": {"user_input": "입력하신 정보",
                     "calculated": "조성으로부터 계산",
                     "ingredient_sds": "성분별로 각 공급업체 SDS에서 인용",
                     "ingredient_listing": "성분별로 나열(혼합물 전체 값은 제시하지 않음)",
                     "user_must_provide": "직접 제공 필요: 성분으로부터 도출할 수 없음",
                     "template": "고정 템플릿"},
           "needs_input": "입력 필요", "drafted": "작성됨", "not_drafted": "작성되지 않음",
           "classified": "분류됨", "not_classified": "분류되지 않음",
           "undetermined": "판정 불가(유해성이 없다는 뜻이 아님)",
           "provisional": "잠정, 데이터 공백 있음",
           "signal_word": "신호어", "signal_undetermined": "판정 불가",
           "hazard_statements": "유해·위험 문구", "pictograms": "그림문자",
           "revision_date": "개정일", "abbreviations": "약어"},
    "ru": {"basis": "Основание",
           "bases": {"user_input": "ваши данные",
                     "calculated": "рассчитано по составу",
                     "ingredient_sds": "цитируется по SDS поставщика каждого компонента",
                     "ingredient_listing": "по каждому компоненту; без значения для смеси в целом",
                     "user_must_provide": "нужно указать вам: нельзя вывести из компонентов",
                     "template": "фиксированный шаблон"},
           "needs_input": "Нужны ваши данные", "drafted": "Составлено", "not_drafted": "Не составлено",
           "classified": "Классифицировано", "not_classified": "Не классифицируется",
           "undetermined": "Не определено (это НЕ означает отсутствие опасности)",
           "provisional": "предварительно, есть пробелы в данных",
           "signal_word": "Сигнальное слово", "signal_undetermined": "не определено",
           "hazard_statements": "Указания на опасность", "pictograms": "Пиктограммы",
           "revision_date": "Дата пересмотра", "abbreviations": "Сокращения"},
    "fr": {"basis": "Base",
           "bases": {"user_input": "vos informations",
                     "calculated": "calculé à partir de la composition",
                     "ingredient_sds": "cité de la FDS fournisseur de chaque composant, par composant",
                     "ingredient_listing": "indiqué par composant ; aucune valeur pour le mélange dans son ensemble",
                     "user_must_provide": "à fournir par vous : ne peut pas être déduit des composants",
                     "template": "modèle fixe"},
           "needs_input": "À compléter par vous", "drafted": "Rédigé", "not_drafted": "Non rédigé",
           "classified": "Classé", "not_classified": "Non classé",
           "undetermined": "Non déterminé (cela ne signifie PAS l'absence de danger)",
           "provisional": "provisoire, des données manquent",
           "signal_word": "Mention d'avertissement", "signal_undetermined": "non déterminée",
           "hazard_statements": "Mentions de danger", "pictograms": "Pictogrammes",
           "revision_date": "Date de révision", "abbreviations": "Abréviations"},
    "es": {"basis": "Base",
           "bases": {"user_input": "sus datos",
                     "calculated": "calculado a partir de la composición",
                     "ingredient_sds": "citado de la FDS del proveedor de cada componente, por componente",
                     "ingredient_listing": "indicado por componente; sin valor para la mezcla en su conjunto",
                     "user_must_provide": "debe aportarlo usted: no se puede deducir de los componentes",
                     "template": "plantilla fija"},
           "needs_input": "Requiere sus datos", "drafted": "Redactado", "not_drafted": "No redactado",
           "classified": "Clasificado", "not_classified": "No clasificado",
           "undetermined": "No determinado (esto NO significa que no haya peligro)",
           "provisional": "provisional, faltan datos",
           "signal_word": "Palabra de advertencia", "signal_undetermined": "no determinada",
           "hazard_statements": "Indicaciones de peligro", "pictograms": "Pictogramas",
           "revision_date": "Fecha de revisión", "abbreviations": "Abreviaturas"},
}

def _quote(text) -> list[str]:
    """A backend sentence as a blockquote; every line quoted so none of it escapes the quote."""
    return [f"> {ln}" if ln.strip() else ">" for ln in str(text).splitlines() or [""]]


def _value(v) -> str:
    # The user's own Section 1 text: one line, never cut short (the request caps each field),
    # since users copy it into their SDS.
    return " ".join(str(v).split())


# Bases whose gaps are already listed per ingredient (`not_drafted`) — printing
# `missing_inputs` too would list every gap twice.
_PER_INGREDIENT_BASES = frozenset({"ingredient_sds", "ingredient_listing", "existing"})


def _format_full_draft(data: dict, lg: str, requested: list[int] | None = None) -> str:
    s = _SDS_DRAFT_STRINGS.get(lg, _SDS_DRAFT_STRINGS["en"])
    f = _SDS_FULL_STRINGS.get(lg, _SDS_FULL_STRINGS["en"])
    sections = data.get("sections") or {}
    # Numeric order; any other key is still printed (last), never dropped.
    keys = sorted(sections, key=lambda k: (0, int(k), "") if str(k).isdigit() else (1, 0, str(k)))
    keys = [k for k in keys if isinstance(sections[k], dict)]

    lines = [f"**{s['title']}**\n"]
    if data.get("notice"):
        lines.extend(_quote(data["notice"]) + [""])
    s16_notes = (sections.get("16") or {}).get("notes") or [] if "16" in keys else []
    if data.get("disclaimer") and data["disclaimer"] not in s16_notes:
        # §16 normally carries the disclaimer as its note; without it the reader would never see it.
        lines.extend(_quote(data["disclaimer"]) + [""])
    drafted = [k for k in keys if sections[k].get("drafted")]
    skipped = [k for k in keys if not sections[k].get("drafted")]
    # A requested section the response does not hold is not drafted either: say it.
    absent = [str(n) for n in sorted(set(requested or [])) if str(n) not in sections]
    lines.append(f"**{f['drafted']}:** {', '.join('§' + k for k in drafted) or '—'} · "
                 f"**{f['not_drafted']}:** {', '.join('§' + k for k in skipped + absent) or '—'}\n")

    gaps = False
    for k in keys:
        n = int(k) if str(k).isdigit() else sections[k].get("section")
        gaps = _render_section(n if isinstance(n, int) else 0, sections[k], s, f, lines) or gaps

    if _draft_gaps(data, s, lg, lines) or gaps:
        lines.append(s["missing"])
    return "\n".join(lines).rstrip()


def _render_section(n: int, sec: dict, s: dict, f: dict, lines: list[str]) -> bool:
    """Append one section; True when it lists an ingredient whose SDS is missing."""
    basis = sec.get("basis") or ""
    lines.append(f"## §{n} {_draft_flat(sec.get('title') or '')}".rstrip())
    shown_basis = ("ingredient_sds" if basis == "existing" and n == 8 else basis)
    if not (basis == "existing" and n == 15):        # §15 prints its own basis line
        lines.append(f"*{f['basis']}: {f['bases'].get(shown_basis, shown_basis)}*")
    if not sec.get("drafted"):
        lines.append(f"**{f['not_drafted']}**")
    for note in sec.get("notes") or []:
        lines.extend(_quote(note))
    lines.append("")

    content = sec.get("content")
    gaps = False
    if n in (9, 14):
        pass    # by number, whatever the basis says: these sections never carry a value here
    elif basis == "existing" and n == 8 and isinstance(content, dict):
        lines.extend(_draft_blocks(content.get("drafted") or [], s))
        gaps = _draft_not_drafted(content.get("not_drafted") or [], s, lines, labels=True)
    elif basis == "existing" and n == 15 and isinstance(content, dict):
        lines.extend(_draft_s15_body(content, s))
    elif basis in ("ingredient_sds", "ingredient_listing"):
        lines.extend(_draft_blocks(content if isinstance(content, list) else [], s))
        gaps = _draft_not_drafted(sec.get("not_drafted") or [], s, lines, labels=True)
    elif n == 1 and isinstance(content, dict):
        lines.extend(f"- `{_draft_flat(k).replace('`', '')}`: {_value(v)}"
                     for k, v in content.items() if v is not None and str(v).strip())
    elif n == 2 and sec.get("drafted") is True and isinstance(content, dict):
        lines.extend(_section2(content, f))
    elif n == 3 and isinstance(content, list):
        lines.extend(_section3_row(r, s) for r in content if isinstance(r, dict))
    elif n == 16 and isinstance(content, dict):
        lines.append(f"- {f['revision_date']}: {_draft_flat(content.get('revision_date') or '—')}")
        abbr = content.get("abbreviations") or []
        if abbr:
            lines.append(f"- {f['abbreviations']}:")
            lines.extend(f"  - {_draft_flat(a)}" for a in abbr)

    missing = sec.get("missing_inputs") or []
    if missing and basis not in _PER_INGREDIENT_BASES:
        if lines[-1]:            # a bold line right after a list item would join that item
            lines.append("")
        lines.append(f"**{f['needs_input']}:** " + ", ".join(f"`{_draft_flat(m)}`" for m in missing))
    lines.append("")
    return gaps


def _section3_row(row: dict, s: dict) -> str:
    status = row.get("status")
    line = f"- {_draft_who(row)}"
    if status == "unresolved":
        line += f" · {s['unresolved']}"
    elif status == "lookup_failed":
        line += f" · {s['lookup_failed']}"
    entries = ((row.get("classification") or {}).get("entries")) or []
    codes = [e.get("h_code") for e in entries if isinstance(e, dict) and e.get("h_code")]
    if codes:
        line += " · " + ", ".join(_draft_flat(c) for c in dict.fromkeys(codes))
    return line


def _section2(content: dict, f: dict) -> list[str]:
    lines = []
    if content.get("primary_action"):
        lines.extend(_quote(content["primary_action"]))
    label = content.get("label_elements") or {}
    word = label.get("signal_word")
    lines.append(f"- {f['signal_word']}: {_draft_flat(word) if word else f['signal_undetermined']}")
    if label.get("hazard_statements"):
        lines.append(f"- {f['hazard_statements']}: "
                     + ", ".join(_draft_flat(h) for h in label["hazard_statements"]))
    pics = [(p.get("label") or p.get("code")) if isinstance(p, dict) else p
            for p in label.get("pictograms") or []]
    if pics:
        lines.append(f"- {f['pictograms']}: " + ", ".join(_draft_flat(p) for p in pics if p))
    classified = content.get("classified") or []
    if classified:
        lines.append(f"\n**{f['classified']}:**")
        for c in classified:
            row = f"- {_draft_flat(c.get('label') or c.get('hazard_class') or '?')}"
            if c.get("category") is not None:
                row += f" {_draft_flat(c['category'])}"
            if c.get("h_codes"):
                row += " (" + ", ".join(_draft_flat(h) for h in c["h_codes"]) + ")"
            if c.get("provisional"):
                row += f" · {f['provisional']}"
            lines.append(row)
    undetermined = content.get("unresolved_classes") or []
    if undetermined:
        lines.append(f"\n**{f['undetermined']}:**")
        lines.extend(f"- {_draft_flat(u.get('label') or u.get('hazard_class') or '?')}: "
                     f"`{_draft_flat(u.get('result') or '?')}`" for u in undetermined)
    # A class listed as undetermined is never also printed as "not classified".
    undetermined_labels = {u.get("label") for u in undetermined} | {u.get("hazard_class") for u in undetermined}
    not_classified = [x for x in content.get("not_classified") or [] if x not in undetermined_labels]
    if not_classified:
        lines.append(f"\n**{f['not_classified']}:** " + "; ".join(_draft_flat(x) for x in not_classified))
    return lines
