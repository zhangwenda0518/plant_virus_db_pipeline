# -*- coding: utf-8 -*-
"""Shared bilingual label helper for relations page generators.

LBL: key -> (en, zh). LBL_RE: key -> regex for text with numbers.
LBLK(key) renders  <span data-i18n="en|zh">en</span>.
LBLA(attr_key, text) renders  <elem data-i18n="...">text</elem> bodies are
assembled by callers.
"""
import re

LBL = {
    "host_kind": ("Host", "宿主"),
    "vector_kind": ("Vector", "媒介"),
    "explorer_table": ("4-axis Explorer (table) →", "四维 Explorer（表格）→"),
    "explorer_net": ("Network →", "网络 →"),
    "explorer_sankey": ("Sankey →", "桑基 →"),
    "host_tree": ("Host tree →", "宿主树 →"),
    "symptom_photos": ("Symptom photos →", "症状照片 →"),
    "triplet_network": ("Triplet network →", "三元组网络 →"),
    "relations_table": ("Relations table →", "关系主表 →"),
    "transmission_modes": ("Transmission modes", "传播方式"),
    "transmission_dir": ("Transmission modes directory →", "传播方式目录 →"),
    "all_modes": ("All modes", "全部传播方式"),
    "main_vectors": ("Main vectors:", "主要媒介"),
    "main_hosts": ("Main hosts:", "主要宿主"),
    "persistence": ("Persistence", "持久性"),
    "mechanism": ("Mechanism", "机制"),
    "route": ("Route", "途径"),
    "virus": ("Virus", "病毒"),
    "family": ("Family", "科"),
    "hosts_col": ("Hosts", "宿主"),
    "vectors_col": ("Vectors", "媒介"),
    "evidence_col": ("Evidence", "证据"),
    "vector_col": ("Vector", "媒介"),
    "evidence_sentence": ("Evidence sentence", "证据句"),
    "virus_records": ("virus records", "病毒记录"),
    "evidence_records": ("evidence records", "证据记录"),
    "dois": ("DOIs", "DOI"),
    "virus_families": ("virus families", "病毒科数"),
    "vectors_kpi": ("vectors", "媒介数"),
    "hosts_kpi": ("hosts", "宿主数"),
    "viruses_kpi": ("viruses", "病毒数"),
    "card_table": ("Card table →", "卡片表 →"),
    "in_explorer": ("Open in Explorer (table) →", "在 Explorer 中打开（表格）→"),
    "open_explorer_mode": ("Open in Explorer (table) →", "在 Explorer 中打开（表格）→"),
    "back_all_modes": ("All modes", "全部传播方式"),
    "partners": ("Partners", "相关实体"),
    "viruses_box": ("Viruses", "病毒"),
    "vectors_box": ("Vectors", "媒介"),
        "hosts_box": ("Hosts", "宿主"),
    "co_occur": ("Co-occurring modes", "共现标签"),
    "mode_th": ("Mode", "传播方式"),
    "records": ("Records", "记录"),
    "records_first": ("evidence ({n} records, first {m} shown)", "证据（{n} 条，显示前 {m} 条）"),
    "no_evidence_rows": ("No evidence rows.", "无证据行。"),
    "no_labels": ("No labels.", "无标签。"),
    "no_virus_cards": ("No virus cards.", "无病毒卡片。"),
    "mode_dir_title": ("Transmission modes", "传播方式目录 →"),
    "mode_dir_kind": ("Transmission modes", "传播方式"),
    "merged_into_explorer": (
        "This directory has been merged into the four-axis evidence search. Definitions, counts and filters now live in the <a href=\"/relations/#explorer\">Explorer 'Transmission modes' block</a>; this page remains an index of 15 entries, each linking to entity pages with definition, virus/vector/host distribution and evidence DOIs.",
        "本页已并入四维证据检索。三层的定义、计数与筛选现在都在 <a href=\"/relations/#explorer\">Explorer 的「三层传播方式」区块</a>；本页保留为 15 个词条的索引，每个词条仍可点进实体页看定义、病毒/媒介/宿主分布与证据 DOI。"),
    "click_mode_entry": (
        "Click any label to open its mode page: definition, virus/vector/host distribution, co-occurring modes and evidence DOIs.",
        "点击任一标签进入该传播方式的实体页：定义、病毒/媒介/宿主分布、共现标签与证据 DOI。"),
    "co_note": (
        "Co-occurrence comes from the same assertion row, not causal inference. Persistence, mechanism and route are three orthogonal layers; this page only uses the current label as an entry point.",
        "共现来自同一行断言，不是因果推断。持久性、机制、途径是三层正交标签；本页只把当前标签作为入口。"),
    "ev_note": (
        "The full evidence table and TSV export live in the <a href=\"{explorer}\">Explorer</a>; the {m} rows here are a static-page summary. \"—\" means the field is not recorded for that assertion (blank is not zero); route-only assertions usually come from the literature-description layer and often record only virus + route ± vector group (e.g. Aphid), so host/persistence/mechanism may be blank.",
        "完整证据表与 TSV 导出在 <a href=\"{explorer}\">Explorer</a>；这里的 {m} 条只是静态页摘要。「—」说明该字段未记录（空白≠为零）；途径类断言多来自文献描述层，常只记到病毒 + 途径 ± 媒介群组（如 Aphid），宿主/持久性/机制可能整列留空。"),
    "how_to_read_entity": (
        "<b>How to read.</b> Each row is one virus record linked to this {kind}. The three transmission columns are orthogonal: <b>persistence</b> (how long), <b>mechanism</b> (how the virus interacts with the vector) and <b>route</b> (how it moves between plants). A record can carry labels in more than one column; they are not synonyms. The hosts/vectors KPI counts partners on records that actually involve this entity. Evidence DOIs are de-duplicated. Use the <a href=\"{explorer}\">Explorer</a> for live filtering, network/Sankey/matrix views and TSV export.",
        "<b>怎么看这张表。</b> 每行是一条关联到该{kind_zh}的病毒记录。三个传播列相互独立：<b>持久性</b>（多久）、<b>机制</b>（病毒与媒介的相互作用）与 <b>途径</b>（病毒如何在植物间移动）。一条记录可以同时带多个列的标签，它们不是同义词。宿主/媒介 KPI 统计实际涉及该实体的记录上的伙伴。证据 DOI 去重后计数。用 <a href=\"{explorer}\">Explorer</a> 进行实时筛选、网络/桑基/矩阵视图与 TSV 导出。"),
    "hero_p_host": (
        "Virus evidence records linked to this host. Persistence, mechanism and route are shown in separate columns; open the four-axis Explorer for network, Sankey and matrix views.",
        "关联到该宿主的病毒证据记录。持久性、机制、途径分列展示；打开四维 Explorer 可看网络、桑基与矩阵视图。"),
    "hero_p_vector": (
        "Virus evidence records linked to this vector. Persistence, mechanism and route are shown in separate columns; open the four-axis Explorer for network, Sankey and matrix views.",
        "关联到该媒介的病毒证据记录。持久性、机制、途径分列展示；打开四维 Explorer 可看网络、桑基与矩阵视图。"),
    "footer_entity": (
        "Generated from the unified relations evidence layer (snapshot {dv}). Counts are evidence records, not GenBank accession counts. · <a href=\"/relations/\">Relations hub</a> · <a href=\"/methods.html\">Methods &amp; limits</a>",
        "由统一关系证据层生成（快照 {dv}）。计数为证据记录数，不是 GenBank 收录数。 · <a href=\"/relations/\">Relations hub</a> · <a href=\"/methods.html\">方法与边界</a>"),
    "footer_mode": (
        "Generated from the same assertion table as the Relations Explorer. Counts are evidence records, not GenBank accessions. · <a href=\"/relations/\">Relations hub</a> · <a href=\"/relations/explorer/\">Four-axis Explorer</a> · <a href=\"/methods.html\">Methods &amp; limits</a>",
        "与 Relations Explorer 同一张断言表生成。计数为证据记录数，不是 GenBank 收录数。 · <a href=\"/relations/\">Relations hub</a> · <a href=\"/relations/explorer/\">四维 Explorer</a> · <a href=\"/methods.html\">方法与边界</a>"),
    "dir_p_host": (
        "Entity pages for the host layer, with virus evidence records, partner axes and separated persistence / mechanism / route labels. Type-level vector labels (aphid, whitefly, …) and hosts absent from the host tree remain Explorer-only; this directory does not claim to cover every free-text label.",
        "宿主层的实体页：病毒证据记录、伙伴轴与持久性/机制/途径分列标签。类型级媒介标签（aphid、whitefly 等）与宿主树之外的宿主仅在 Explorer 中提供；本目录不声称覆盖全部自由文本标签。"),
    "dir_p_vector": (
        "Entity pages for the vector layer, with virus evidence records, partner axes and separated persistence / mechanism / route labels. Type-level vector labels (aphid, whitefly, …) and hosts absent from the host tree remain Explorer SPA states; this directory does not claim to cover every free-text label.",
        "媒介层的实体页：病毒证据记录、伙伴轴与持久性/机制/途径分列标签。类型级媒介标签（aphid、whitefly 等）与宿主树之外的宿主仅存在于 Explorer SPA；本目录不声称覆盖全部自由文本标签。"),
    "dir_entity_pages": ("{label} entity pages", "{label}实体页"),
    "dir_count": ("{n} {label}", "{n} 个{label}"),
    "dir_name_col": ("Name", "名称"),
    "dir_virus_cards": ("Virus cards", "病毒卡片"),
    "crumb_plant_virus_db": ("Plant Virus DB", "Plant Virus DB"),
    "crumb_relations": ("Relations", "关系层"),
    "crumb_modes": ("Modes", "传播方式"),
    "kind_badge_host": ("Host", "宿主"),
    "kind_badge_vector": ("Vector", "媒介"),
    "additional_lit": ("Additional literature evidence ({n})", "其他文献证据（{n}）"),
    "audit_p": (
        "These records are included in the evidence-record and DOI KPIs above; they are shown separately because they are pair-level claims without a host.",
        "这些记录已计入上方证据记录与 DOI KPI；因是成对声明（无宿主）而单独展示。"),
}

# regex-backed entries: key -> (regex_pattern, en_fmt, zh_fmt)
LBL_RE = {
    "records_first": (r'evidence \((\d+) records, first (\d+) shown\)',
                      "evidence ({n} records, first {m} shown)",
                      "证据（{n} 条，显示前 {m} 条）"),
    "additional_lit": (r'Additional literature evidence \((\d+)\)',
                       "Additional literature evidence ({n})",
                       "其他文献证据（{n}）"),
    "virus_records_n": (r'Virus records \((\d+)\)', "Virus records ({n})", "病毒记录（{n}）"),
}

_ZH_SUB = {"Host": "宿主", "Vector": "媒介"}

def _attr(en, zh):
    en2 = _attr_val(en)
    zh2 = _attr_val(zh)
    return f'data-i18n="{en2}|{zh2}"'

def _attr_val(v):
    return v.replace(chr(34), '&quot;')

def ATTRV(en, zh):
    """Return just the escaped "en|zh" pair value (no attribute prefix)."""
    return _attr_val(en) + '|' + _attr_val(zh)

def LBLK(key):
    """Render a bilingual inline span: <span data-i18n="en|zh">en</span>."""
    en, zh = LBL[key]
    return '<span %s>%s</span>' % (_attr(en, zh), en)

def LBLA(key, en=None, zh=None):
    """Render just the data-i18n attribute for a label key (caller supplies tag)."""
    e, z = LBL[key]
    return _attr(en or e, zh or z)

LBL.update({
    "explorer_by_kind": ("4-axis Explorer (by ", "按层次四维 Explorer"),
    "host_col": ("Host", "宿主"),
    "in_explorer": ("Open in Explorer (table) →", "在 Explorer 中打开（表格）→"),
    "back_all_modes": ("← All modes", "← 全部传播方式"),
    "layer_meta": ("Layer: {layer} · {n} evidence records · {d} DOIs",
                   "层：{layer_zh} · {n} 条证据记录 · {d} 个 DOI"),
    "why_note": (
        "Not recorded · None of these {n} assertions carries {desc_en}; blank means “not recorded in the literature”, not “absent”.",
        "未记录 · 这 {n} 条断言均未携带{desc_zh}；空白表示「文献未记录」，不是「不存在」。"),
    "how_to_read_mode": (
        "<b>How to read.</b> This page is one canonical label in the <b>{layer}</b> layer. A single virus–vector record can carry a persistence, a mechanism and a route label at the same time; the three layers are not synonyms and this page does not merge them. Within the mechanism layer, <b>Circulative</b> is a parent of <b>Propagative</b> / <b>Non-propagative</b>; mechanism label counts are therefore not additive. A triplet means the virus was recorded in that vector and host, not that the vector feeds on the host. Counts are evidence records; DOI counts are de-duplicated. Snapshot: {gen} · {dv}.",
        "<b>怎么看这张页。</b> 本页是 <b>{layer_zh}</b> 层的一个规范标签。同一条病毒–媒介记录可同时携带持久性、机制与途径标签；三层不是同义词，本页不合并它们。机制层内 <b>Circulative</b> 是 <b>Propagative</b> / <b>Non-propagative</b> 的父标签，因此机制标签计数不可加和。三元组表示病毒被记录于该媒介与宿主，不代表媒介取食该宿主。计数为证据记录数；DOI 去重。快照：{gen} · {dv}。"),
    "dir_p_mode": (
        "Canonical persistence / mechanism / route labels used by the relations layer. The three layers are orthogonal and are never collapsed into one “transmission” field: persistence says how long, mechanism says how the virus interacts with the vector, route says how it moves between plants.",
        "关系层使用的持久性/机制/途径规范标签。三层相互正交、从不合并为单一「传播」字段：持久性回答多久，机制回答病毒与媒介如何相互作用，途径回答病毒如何在植物间移动。"),
    "mode_h1": ("Transmission modes", "传播方式目录 →"),
    "dir_badge_mode": ("Transmission modes", "传播方式"),
    "explorer_by_mode": ("4-axis evidence search (by mode) →", "四维证据检索（按传播方式）"),
    "normalisation_note": (
        "<b>Normalisation note.</b> Labels come from <code>query_api.classification_labels</code>, which maps raw source strings (“Circulative, Persistent-Propagative Transmission”, “not seed borne; sap transmissible”…) to this fixed vocabulary. A record can carry several labels; a row with two mechanisms appears under both mechanism pages.",
        "<b>归一化说明。</b> 标签来自 <code>query_api.classification_labels</code>，它把原始来源字符串（如 “Circulative, Persistent-Propagative Transmission”、“not seed borne; sap transmissible”…）映射到这套固定词汇。一条记录可携带多个标签；带两种机制的行会同时出现在两个机制页。"),
})

def LBLAH(key, **kw):
    """Render data-i18n-html="en|zh" attribute string for a label key."""
    en, zh = LBL[key]
    if kw:
        en = en.format(**kw)
        zh = zh.format(**kw)
    return 'data-i18n-html="' + _attr_val(en) + '|' + _attr_val(zh) + '"'
