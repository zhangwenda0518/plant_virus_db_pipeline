# -*- coding: utf-8 -*-
"""中文版框架图 deck（与英文版同一套几何/配色，仅换文案）。

Run:  python -I publication/nar-compare/build_framework_ppt_zh.py
Out:  publication/nar-compare/figures/plant_virus_framework_zh_20261129.pptx
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_framework_ppt as B  # noqa: E402

from pptx.enum.text import PP_ALIGN  # noqa: E402
from pptx.util import Inches  # noqa: E402

OUT = HERE / "figures"
DECK = OUT / "plant_virus_framework_zh_20261129.pptx"

tb, rect, box, chip = B.tb, B.rect, B.box, B.chip
header, footer, kpi = B.header, B.footer, B.kpi
GREEN, GREEN_L, TEAL, TEAL_L = B.GREEN, B.GREEN_L, B.TEAL, B.TEAL_L
AMBER, AMBER_L, GRAY, LINE, PANEL, WHITE = B.AMBER, B.AMBER_L, B.GRAY, B.LINE, B.PANEL, B.WHITE
INK = B.INK
W, H, M = B.W, B.H, B.M


def s_title(prs):
    s = B.blank(prs)
    rect(s, 0, 0, W, H, fill=B.RGBColor(0x0E, 0x1F, 0x17), line=None, radius=0)
    rect(s, 0, 0, 0.16, H, fill=GREEN, line=None, radius=0)
    tb(s, 1.05, 1.55, 11.2, 0.3, "论文框架图 · 讨论稿", size=11,
       color=B.RGBColor(0x9F, 0xC4, 0xB1), bold=True)
    tb(s, 1.05, 2.0, 11.4, 1.5,
       "植物病毒数据库\n从序列到防控决策",
       size=40, color=WHITE, bold=True, spacing=1.08)
    tb(s, 1.05, 3.85, 10.9, 0.9,
       "六层框架：序列 → 档案 → 防治监管 → 鉴定与注释 → 文献与智能问答 → 平台质量",
       size=14, color=B.RGBColor(0xC9, 0xD9, 0xD0), spacing=1.3)
    rect(s, 1.05, 4.95, 4.2, 0.02, fill=GREEN, line=None, radius=0)
    tb(s, 1.05, 5.15, 10.5, 0.9,
       "图 1–5 · 总览与框架图\n数字冻结于 2026-12-07 数据版本",
       size=10.5, color=B.RGBColor(0x8F, 0xA8, 0x9B), spacing=1.35)
    tb(s, W - 2.2, 6.85, 1.65, 0.25, "2026-12-07", size=9,
       color=B.RGBColor(0x8F, 0xA8, 0x9B), align=PP_ALIGN.RIGHT)


def s_overview(prs, page):
    s = B.blank(prs)
    header(s, "图 1 · 总览", "一个平台，四步流转：来源 → 整编 → 能力 → 交付",
           "把 21 万条 GenBank 记录整编为 45+ 个可查询模块，落到六组功能层")

    x1, y1, w1 = M, 1.62, 2.45
    rect(s, x1, y1, w1, 4.52, fill=PANEL, line=LINE)
    tb(s, x1 + 0.14, y1 + 0.12, w1 - 0.28, 0.22, "数据来源", size=9, color=GREEN, bold=True)
    srcs = ["NCBI GenBank\n213,112 条记录", "ICTV MSL41\n2,607 个参考种",
            "EPPO · DPV\n925 + 1,230 张照片", "文献\n33,325 篇",
            "SRA · 1KP\n1,341 个 1KP 样本", "法规文本\n926 份"]
    for i, t in enumerate(srcs):
        chip(s, x1 + 0.14, y1 + 0.45 + i * 0.65, w1 - 0.28, 0.56, t,
             fill=WHITE, size=8.8)
    B.arrow(s, x1 + w1 + 0.03, y1 + 2.2, x1 + w1 + 0.30, y1 + 2.2)

    x2, w2 = x1 + w1 + 0.33, 3.05
    rect(s, x2, y1, w2, 4.52, fill=WHITE, line=LINE)
    tb(s, x2 + 0.14, y1 + 0.12, w2 - 0.28, 0.22, "整编管线", size=9, color=GREEN, bold=True)
    steps = [("213,112", "植物宿主过滤后的\nGenBank 记录"),
             ("8,575", "非冗余参考序列\n8,787 簇 · 98% ANI"),
             ("2,607", "MSL41 种\n2,603 个植物宿主（93.6%）"),
             ("4,726", "有本地注释的物种\n6,293 张基因组图")]
    for i, (num, lab) in enumerate(steps):
        by = y1 + 0.45 + i * 1.02
        rect(s, x2 + 0.14, by, w2 - 0.28, 0.88, fill=GREEN_L, line=GREEN)
        tb(s, x2 + 0.26, by + 0.10, 0.98, 0.30, num, size=14, color=GREEN, bold=True)
        tb(s, x2 + 1.20, by + 0.08, w2 - 1.40, 0.74, lab, size=8.6, color=INK, spacing=1.1)
        if i < 3:
            B.arrow(s, x2 + w2 / 2, by + 0.88, x2 + w2 / 2, by + 1.02, color=GREEN, width=1.1)
    B.arrow(s, x2 + w2 + 0.03, y1 + 2.2, x2 + w2 + 0.30, y1 + 2.2)

    x3 = x2 + w2 + 0.33
    w3 = W - M - x3
    rect(s, x3, y1, w3, 4.52, fill=WHITE, line=LINE)
    tb(s, x3 + 0.14, y1 + 0.12, w3 - 0.28, 0.22, "能力层", size=9, color=GREEN, bold=True)
    layers = [
        ("① 序列与结构", "8,575 参考 · 48,795 结构 · 6,293 基因组图"),
        ("② 病毒档案", "5,098 物种 · 379 病害 · 7,122 照片"),
        ("③ 防治监管", "1,954 条 / 33 辖区 · 568 个病毒名"),
        ("④ 鉴定与注释", "17 个分类器库 · 4,726 注释物种 · GenBank 导出"),
        ("⑤ 文献与智能问答", "33,325 篇 · 137,227 段落 · R@10 0.9362"),
        ("⑥ 平台与质量", "45+ 模块 · 5,098×10 覆盖 · REST + MCP"),
    ]
    for i, (t, sub) in enumerate(layers):
        col, row = i % 2, i // 2
        bw = (w3 - 0.28 - 0.10) / 2
        bx = x3 + 0.14 + col * (bw + 0.10)
        by = y1 + 0.45 + row * 1.30
        rect(s, bx, by, bw, 1.14, fill=GREEN_L, line=LINE)
        tb(s, bx + 0.10, by + 0.10, bw - 0.20, 0.26, t, size=9.6, color=GREEN, bold=True)
        tb(s, bx + 0.10, by + 0.46, bw - 0.20, 0.60, sub, size=8.2, color=INK, spacing=1.12)

    strip_y = 6.30
    rect(s, M, strip_y, W - 2 * M, 0.68, fill=B.RGBColor(0x0E, 0x1F, 0x17), line=None)
    vals = [("8,575", "参考序列"), ("5,098", "病毒全档"),
            ("48,795", "蛋白结构"), ("83,830", "引物对"),
            ("7,122", "症状照片"), ("33,325", "文献")]
    cw = (W - 2 * M) / len(vals)
    for i, (v, lab) in enumerate(vals):
        kpi(s, M + i * cw, strip_y + 0.08, cw, v, lab, color=B.RGBColor(0x9F, 0xC4, 0xB1))
    footer(s, "来源：data/site/NUMBERS.md；src/web/api_gateway/registry.py；各模块 README。"
              "统计为本库记录数，不代表全球分布。", page)


def s_layers(prs, page):
    s = B.blank(prs)
    header(s, "图 2 · 功能框架", "五条用户动线，每一步都有页面",
           "每层是一条步骤链；每一步对应一个在线页面，多数同时对应一个 REST 数据集")

    rows = [
        ("①", "序列与结构", GREEN, GREEN_L,
         ["参考序列", "结构", "趋势（时空）", "变异"],
         "8,575 参考 · 48,795 结构 · 6,293 基因组图 · 4,726 注释物种"),
        ("②", "病毒档案", GREEN, GREEN_L,
         ["病害", "传播", "媒介", "宿主", "症状", "照片"],
         "379 病害 · 1,910 病毒 · 2,092 三元组 · 3,260 宿主 · 7,122 照片"),
        ("③", "防治监管", AMBER, AMBER_L,
         ["各国监管", "事件", "防治措施", "抗性基因·化合物", "引物"],
         "1,954 条规则 / 33 辖区 · 3,048 措施 · 1,697 化合物 · 83,830 引物"),
        ("④", "鉴定与注释", TEAL, TEAL_L,
         ["鉴定", "注释", "上传"],
         "17 个分类器库 · 4,726 注释物种 · table2asn / BankIt 包"),
        ("⑤", "文献与智能问答", TEAL, TEAL_L,
         ["文献", "知识库", "AI 问答"],
         "33,325 篇文献 · 137,227 段落 · 4 个结构化工具 · 引文校验后可拒答"),
    ]
    y, rh = 1.52, 0.86
    for i, (num, name, col, fill, steps, note) in enumerate(rows):
        rect(s, M, y, W - 2 * M, rh, fill=fill, line=LINE)
        tb(s, M + 0.14, y + 0.12, 0.42, 0.34, num, size=16, color=col, bold=True)
        tb(s, M + 0.52, y + 0.12, 2.20, 0.30, name, size=10.8, color=INK, bold=True)
        sx = M + 2.78
        avail = W - M - 0.20 - sx
        gap = 0.10
        wid = min(1.62, (avail - gap * (len(steps) - 1)) / len(steps))
        for j, st in enumerate(steps):
            chip(s, sx + j * (wid + gap), y + 0.14, wid, 0.38, st,
                 fill=WHITE, line=col, color=INK, size=8.4)
        tb(s, M + 0.52, y + 0.58, W - 2 * M - 0.72, 0.24, note, size=7.8, color=GRAY)
        y += rh + 0.08

    tb(s, M, 6.34, W - 2 * M, 0.30,
       "第 ⑥ 层（质量、监测、工具）横跨五条动线，在图 4–5 中展开。",
       size=8.2, color=GRAY, italic=True)
    footer(s, "步骤顺序即数据流；页面路由见附表 1。", page)


def s_quadrants(prs, page):
    s = B.blank(prs)
    header(s, "图 3 · 数据与模块", "每一层由什么数据支撑",
           "四个数据平面供养 45+ 个模块；同一实体在页面、API 与 AI 工具中复用")

    quads = [
        ("序列平面", GREEN, GREEN_L, [
            ("213,112", "植物宿主过滤后的 GenBank 记录"),
            ("8,575", "非冗余参考序列（8,787 簇）"),
            ("48,795", "蛋白结构 / 4,224 个物种"),
            ("6,293", "基因组图 / 4,726 注释物种"),
        ]),
        ("关系平面", GREEN, GREEN_L, [
            ("1,910", "有媒介关系的病毒（VH ∪ WUR）"),
            ("2,092", "病毒 × 媒介 × 宿主三元组"),
            ("1,768", "唯一病毒 × 媒介 × 宿主三元组"),
            ("6", "传播方式（归为 5 个大类）"),
        ]),
        ("病害与监管平面", AMBER, AMBER_L, [
            ("379", "策展病害实体（512 条证据链）"),
            ("12", "防治策略类别（3,048 条关系）"),
            ("1,954", "检疫规则 / 568 病毒 / 33 辖区"),
            ("684", "实质防控引文（7,649 条记录中）"),
        ]),
        ("知识平面", TEAL, TEAL_L, [
            ("33,325", "追踪文献（13 字段 AI 摘要）"),
            ("137,227", "RAG 段落（ICTV、DPV、法规、摘要）"),
            ("4", "可在回答中调用的结构化工具"),
            ("0.9362", "596 题基准的 Recall@10"),
        ]),
    ]
    cw, ch = (W - 2 * M - 0.22) / 2, 2.34
    for i, (title, col, fill, rows) in enumerate(quads):
        cx = M + (i % 2) * (cw + 0.22)
        cy = 1.60 + (i // 2) * (ch + 0.22)
        rect(s, cx, cy, cw, ch, fill=WHITE, line=LINE)
        rect(s, cx, cy, 0.09, ch, fill=col, line=None, radius=0)
        tb(s, cx + 0.24, cy + 0.12, cw - 0.44, 0.26, title, size=10.8, color=col, bold=True)
        for j, (num, lab) in enumerate(rows):
            ry = cy + 0.48 + j * 0.45
            tb(s, cx + 0.24, ry, 1.30, 0.26, num, size=11, color=INK, bold=True)
            tb(s, cx + 1.58, ry + 0.02, cw - 1.80, 0.40, lab, size=8.0, color=GRAY, spacing=1.06)

    tb(s, M, 6.62, W - 2 * M, 0.30,
       "平面规模冻结于 2026-12-07 版本；媒介/宿主只按合并后的口径报告。",
       size=8.2, color=GRAY, italic=True)
    footer(s, "各平面逐物种覆盖见 5,098 × 10 审计矩阵（图 5）。", page)


def s_arch(prs, page):
    s = B.blank(prs)
    header(s, "图 4 · 系统架构", "静态页面、十一个服务、一个只读网关",
           "站点是静态外壳加独立服务；所有数据都通过同一份目录寻址")

    bands = [
        ("客户端", 1.52, [
            ("浏览器", "90+ 静态页面\n25 张首页卡片"),
            ("Dash 应用", "1KP 病毒组\n旧版 Explorer"),
            ("API 客户端", "curl / R / Python\n/api/v1"),
            ("LLM 客户端", "MCP · 10 个工具\nagent 计划 → 执行"),
        ], TEAL, TEAL_L),
        ("接口层", 2.64, [
            ("REST /api/v1", "72 数据集 · 53 条自定义路由\nOpenAPI 3 · ETag · CORS"),
            ("RAG", "/query · /query/stream\n引文校验 + 弱证据拒答"),
            ("Agent", "确定性计划\naudit JSONL"),
            ("下载", "FASTA / TSV / GFF3\nBankIt / table2asn"),
        ], GREEN, GREEN_L),
        ("服务层", 3.76, [
            (":5000 引物", ":5002 RAG · :5003 文献"),
            (":5004 metabuli", ":5005 媒介 · :5007 SRA"),
            (":5010 网关", ":8050 旧版 · :8051 1KP"),
            (":8160 ORF 注释", ":8170 NCBI 提交"),
        ], AMBER, AMBER_L),
        ("数据与运维", 4.88, [
            ("data/site", "TSV / JSON · 2.4 GB\n冻结版本 + NUMBERS.md"),
            ("缓存", "按数据集懒构建\nSQLite"),
            ("向量 / 图", "可选 PostgreSQL\n+ Qdrant（pv_rag）"),
            ("运维", "nginx + gzip_static\n120 rpm/IP · systemd"),
        ], GRAY, PANEL),
    ]
    for title, y, items, col, fill in bands:
        tb(s, M, y + 0.06, 1.05, 0.28, title, size=8.6, color=col, bold=True)
        cw = (W - 2 * M - 1.10 - 0.18 * 3) / 4
        for i, (t, sub) in enumerate(items):
            bx = M + 1.10 + i * (cw + 0.18)
            rect(s, bx, y, cw, 1.00, fill=fill, line=LINE)
            tb(s, bx + 0.12, y + 0.10, cw - 0.24, 0.26, t, size=9.0, color=INK, bold=True)
            tb(s, bx + 0.12, y + 0.38, cw - 0.24, 0.58, sub, size=7.8, color=GRAY, spacing=1.12)

    tb(s, M, 6.10, W - 2 * M, 0.42,
       "每个服务可独立重启；服务不可用时页面退化为静态数据。\n"
       "所有数据集经同一只读目录暴露，因此页面、API 客户端与 LLM 工具看到同一组数字。",
       size=8.4, color=GRAY, italic=True)
    footer(s, "端口与 systemd 单元于 2026-11-27 对照 plant-virus.conf 核验。", page)


def s_evidence(prs, page):
    s = B.blank(prs)
    header(s, "图 5 · 证据与质控", "每条结论都保留原文、来源与证据等级",
           "抽取从不改写原文；只有通过规则门与人工复核的结论才升级")

    steps = [
        ("1", "采集", "EPPO、DPV、NCBI、\n法规文本、论文"),
        ("2", "断言", "原文句 + DOI/URL\n+ 物种 + 日期"),
        ("3", "规则门", "物种匹配、否定、\nG1–G7 精度门"),
        ("4", "分级", "supported / candidate\n/ weak / rejected"),
        ("5", "审计", "5,098 × 10 覆盖\n+ 88.9% 复核一致"),
        ("6", "呈现", "页面证据徽标、\nAPI 返回等级"),
    ]
    y = 1.72
    bw, gap = 1.86, 0.20
    for i, (n, t, sub) in enumerate(steps):
        x = M + i * (bw + gap)
        fill = GREEN_L if i < 4 else TEAL_L
        col = GREEN if i < 4 else TEAL
        rect(s, x, y, bw, 1.30, fill=fill, line=col)
        tb(s, x + 0.12, y + 0.08, 0.30, 0.26, n, size=13, color=col, bold=True)
        tb(s, x + 0.42, y + 0.10, bw - 0.54, 0.26, t, size=10.2, color=INK, bold=True)
        tb(s, x + 0.12, y + 0.46, bw - 0.24, 0.72, sub, size=7.8, color=GRAY, spacing=1.12)
        if i < len(steps) - 1:
            B.arrow(s, x + bw + 0.02, y + 0.65, x + bw + gap - 0.02, y + 0.65,
                    color=col, width=1.1)

    ly = 3.42
    rect(s, M, ly, W - 2 * M, 1.22, fill=WHITE, line=LINE)
    tb(s, M + 0.18, ly + 0.12, 2.2, 0.24, "证据等级", size=9, color=GREEN, bold=True)
    tiers = [("supported 支持", "逐字原文 + 直接归属", GREEN, GREEN_L),
             ("candidate 候选", "共享句或泛称媒介", TEAL, TEAL_L),
             ("weak 弱", "仅检测到，无传播断言", AMBER, AMBER_L),
             ("rejected 拒绝", "否定、比较或名称被掩蔽", GRAY, PANEL)]
    tw = (W - 2 * M - 2.40 - 0.18 * 3) / 4
    for i, (name, desc, col, fill) in enumerate(tiers):
        x = M + 2.40 + i * (tw + 0.18)
        rect(s, x, ly + 0.14, tw, 0.92, fill=fill, line=col)
        tb(s, x + 0.10, ly + 0.22, tw - 0.20, 0.24, name, size=8.8, color=col, bold=True)
        tb(s, x + 0.10, ly + 0.50, tw - 0.20, 0.50, desc, size=7.4, color=GRAY, spacing=1.08)

    qy = 4.92
    stats = [("5,098", "物种 × 10 维度审计"),
             ("93.6%", "MSL41 植物宿主覆盖"),
             ("793", "证据记录（beta）"),
             ("130", "未匹配监管条目仍可见")]
    cw = (W - 2 * M - 0.18 * 3) / 4
    for i, (v, lab) in enumerate(stats):
        x = M + i * (cw + 0.18)
        rect(s, x, qy, cw, 0.92, fill=PANEL, line=LINE)
        tb(s, x + 0.12, qy + 0.10, cw - 0.24, 0.30, v, size=14, color=INK, bold=True)
        tb(s, x + 0.12, qy + 0.44, cw - 0.24, 0.42, lab, size=8.0, color=GRAY, spacing=1.08)

    tb(s, M, 6.08, W - 2 * M, 0.42,
       "设计原则：数据缺失就显示缺失，绝不插补。同一原则贯穿覆盖矩阵、API 证据等级与页面徽标。",
       size=8.6, color=INK, italic=True)
    footer(s, "门控与审计数字：src/knowledge/disease_entities（G1–G7）、src/tools/coverage_audit、src/tools/plant_insect 证据分层。", page)


def s_plan(prs, page):
    s = B.blank(prs)
    header(s, "图件计划", "五张图与论文章节的对应关系",
           "一张图只回答一个问题；所有面板都可由冻结的数据版本复现")

    cols = [("图", 1.05), ("回答的问题", 2.55), ("数据 / 产物", 2.55),
            ("章节", 2.35), ("状态", 1.9)]
    x, ty = M, 1.58
    for name, w in cols:
        tb(s, x, ty, w, 0.24, name, size=8.2, color=GRAY, bold=True)
        x += w
    rect(s, M, ty + 0.26, W - 2 * M, 0.012, fill=LINE, line=None, radius=0)

    rows = [
        ("图 1", "平台是什么、规模多大？",
         "NUMBERS.md · registry.py · 25 张首页卡", "引言", "本稿"),
        ("图 2", "用户如何从序列走到决策？",
         "五层路由；各模块入口页", "结果 1", "已成图"),
        ("图 3", "哪些数据平面支撑哪些模块？",
         "序列 / 关系 / 病害 / 知识计数", "结果 2", "已成图"),
        ("图 4", "如何部署、如何保持可复现？",
         "11 个服务 · REST 72 数据集 · MCP 10 工具", "方法", "已成图"),
        ("图 5", "每条结论有多可信？",
         "G1–G7 门控 · 证据分层 · 5,098 × 10 审计", "结果 3", "已成图"),
    ]
    ry = ty + 0.40
    for i, (fig, q, data, sec, st) in enumerate(rows):
        if i % 2 == 0:
            rect(s, M, ry - 0.03, W - 2 * M, 0.70, fill=PANEL, line=None, radius=0.02)
        x = M
        tb(s, x, ry + 0.10, 1.05, 0.26, fig, size=9.8, color=GREEN, bold=True)
        x += 1.05
        tb(s, x, ry + 0.08, 2.55, 0.46, q, size=8.6, color=INK, spacing=1.05)
        x += 2.55
        tb(s, x, ry + 0.08, 2.55, 0.46, data, size=8.0, color=GRAY, spacing=1.06)
        x += 2.55
        tb(s, x, ry + 0.10, 2.35, 0.26, sec, size=8.6, color=INK)
        x += 2.35
        tb(s, x, ry + 0.10, 1.9, 0.26, st, size=8.4,
           color=(GREEN if st == "本稿" else GRAY), bold=(st == "本稿"))
        ry += 0.70

    tb(s, M, 5.55, W - 2 * M, 0.72,
       "附表：表 1 模块清单（27 模块 × 数据集 × 行数），表 2 来源登记（来源 · 版本 · 许可 · 检索日期），"
       "表 3 基准评测（596 题，R@10 / MRR / 引文有效性）。",
       size=8.6, color=INK, spacing=1.2)

    oy = 6.18
    rect(s, M, oy, W - 2 * M, 0.72, fill=AMBER_L, line=AMBER)
    tb(s, M + 0.16, oy + 0.10, 1.9, 0.22, "投稿前待办", size=8.2, color=AMBER, bold=True)
    items = ["冻结数据版本，重渲染全部数字", "补齐图 2 背后的路由表", "在来源登记中补许可与检索日期"]
    for i, t in enumerate(items):
        tb(s, M + 2.05 + i * 3.55, oy + 0.12, 3.35, 0.46, "· " + t, size=8.4, color=INK,
           spacing=1.08)
    footer(s, "本 deck 由 data/site 与各模块 README 生成；重跑 publication/nar-compare/build_framework_ppt_zh.py 即可更新。", page)


def main() -> int:
    prs = B.new_deck()
    s_title(prs)
    s_overview(prs, 2)
    s_layers(prs, 3)
    s_quadrants(prs, 4)
    s_arch(prs, 5)
    s_evidence(prs, 6)
    s_plan(prs, 7)
    notes = [
        "目的：在画正式插图前，先把论文的图件逻辑定下来。七页依次是：总览、五条动线、四个数据平面、部署架构、证据分层、图件计划。",
        "从左到右读：来源 → 四步整编 → 六条能力层 → 底部头条数字。所有计数来自 2026-11 冻结版本，是本库记录数，不代表全球分布。",
        "这是论文的功能性主张：五条用户动线，每一步都有在线页面。第 ⑥ 层（质量、监测、工具）横跨五条线，在下一张图单独展开。",
        "四个数据平面。注意媒介/宿主只按合并后的口径报告，不出现分源数字。",
        "静态外壳 + 十一个独立服务。目录是契约：页面、API 客户端、LLM 工具看到同一组数字。",
        "可信度主张：每条断言保留原文、来源与等级；缺失就显示缺失，绝不插补。",
        "图与章节的对应关系，外加三张附表。琥珀色条列出投稿前必须关闭的三件事。",
    ]
    for i, slide in enumerate(prs.slides):
        slide.notes_slide.notes_text_frame.text = notes[i]
    prs.save(str(DECK))
    print("saved", DECK, os.path.getsize(DECK), "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
