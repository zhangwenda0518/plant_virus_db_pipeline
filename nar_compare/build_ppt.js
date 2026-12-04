"use strict";
const pptxgen = require("pptxgenjs");
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "植物病毒数据库赛道竞品分析与NAR投稿可行性";
pres.author = "PVD Pipeline";

const C = { ink:"0B2E22", green:"1F6B4A", greenLt:"E8F3EC", teal:"1C7293", tealLt:"E7F1F7",
  orange:"C05A2E", bg:"F6F8F4", text:"13271D", body:"3D4F45", muted:"74837A",
  amber:"B7791F", red:"B3402E", gold:"D9A441" };
const FONT = "Microsoft YaHei";
const W = 13.333, MX = 0.6, CW = 12.133;
const shadow = () => ({ type:"outer", color:"0B2E22", blur:7, offset:2, angle:135, opacity:0.14 });
const RECT = pres.shapes.RECTANGLE, ROUND = pres.shapes.ROUNDED_RECTANGLE, OVAL = pres.shapes.OVAL;

function card(s, x, y, w, h, fill) {
  s.addShape(RECT, { x, y, w, h, fill:{ color: fill || "FFFFFF" },
    line:{ color:"E3E9E2", width:0.75 }, shadow: shadow() });
}
function chip(s, x, y, w, color, label, opts) {
  opts = opts || {};
  s.addShape(ROUND, { x, y, w, h:0.34, fill:{ color: opts.fill || color },
    rectRadius:0.17, line:{ color, width:1 } });
  s.addText(label, { x, y, w, h:0.34, fontSize:10.5, fontFace:FONT,
    color: opts.textColor || "FFFFFF", align:"center", valign:"middle",
    margin:0, bold: !!opts.bold });
}
function dot(s, x, y, color, size) {
  size = size || 0.11;
  s.addShape(OVAL, { x, y, w:size, h:size, fill:{ color }, line:{ color, width:0 } });
}
function kickerTitle(s, kicker, title, sub) {
  s.addText(kicker, { x:MX, y:0.42, w:CW, h:0.3, fontSize:12, fontFace:FONT,
    color:C.green, bold:true, charSpacing:3, margin:0 });
  s.addText(title, { x:MX, y:0.72, w:CW, h:0.58, fontSize:26, fontFace:FONT,
    color:C.text, bold:true, margin:0 });
  if (sub) s.addText(sub, { x:MX, y:1.34, w:CW, h:0.3, fontSize:12,
    fontFace:FONT, color:C.muted, margin:0 });
}
function footer(s, n) {
  s.addText("竞品对比 · 内部参考 · 2026-11", { x:MX, y:7.14, w:6, h:0.24,
    fontSize:9, fontFace:FONT, color:C.muted, margin:0 });
  s.addText(String(n).padStart(2, "0"), { x:W-1.0, y:7.14, w:0.4, h:0.24,
    fontSize:10, fontFace:FONT, color:C.muted, align:"right", margin:0 });
}
function statTile(s, x, y, w, h, num, label, color, bgFill) {
  card(s, x, y, w, h, bgFill || "FFFFFF");
  s.addText(num, { x:x+0.14, y:y+0.14, w:w-0.28, h:0.52, fontSize:19, fontFace:FONT,
    color, bold:true, margin:0, valign:"middle" });
  s.addText(label, { x:x+0.14, y:y+0.66, w:w-0.28, h:0.4, fontSize:9.5, fontFace:FONT,
    color:C.body, margin:0, valign:"top" });
}
function pointRow(s, x, y, w, title, desc, color, opts) {
  opts = opts || {};
  dot(s, x, y+0.08, color, 0.11);
  s.addText([
    { text:title, options:{ bold:true, color:C.text } },
    { text:"\u3000" + desc, options:{ color:C.body } }
  ], { x:x+0.26, y, w:w-0.26, h:opts.h || 0.8, fontSize:opts.size || 11.5,
    fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:0 });
}

/* ---------- S1 Cover ---------- */
const s1 = pres.addSlide();
s1.background = { color:C.ink };
s1.addText("内部参考 · 竞品全景分析 · 2026-11-16", { x:MX, y:0.55, w:CW, h:0.3,
  fontSize:12, fontFace:FONT, color:C.gold, bold:true, charSpacing:3, margin:0 });
s1.addText("植物病毒数据库赛道：我们 vs 两篇新 NAR", { x:MX, y:1.15, w:10.4, h:1.7,
  fontSize:36, fontFace:FONT, color:"FFFFFF", bold:true, valign:"top", margin:0 });
s1.addText("PVDive（DSMZ，2026-11-14 上线）与 PVDCDB（华中师范大学，2026-11-02 上线）先后进入 NAR 2027 数据库专刊 advance articles —— 本片全景对比三方数据与功能，并评估我们还能否、以何种方式再发 NAR。",
  { x:MX, y:2.95, w:8.9, h:1.25, fontSize:13, fontFace:FONT, color:"B9C6BA", margin:0 });
const coverChips = [
  ["PVDive · DSMZ 毒株馆为轴", C.teal],
  ["PVDCDB · 病害-化学-防控知识链", C.orange],
  ["我们 · 多组学基础设施", C.green]
];
coverChips.forEach((it, i) => {
  const y = 4.5 + i * 0.62;
  s1.addShape(ROUND, { x:0.9, y, w:4.4, h:0.44, fill:{ color:C.ink },
    rectRadius:0.22, line:{ color:it[1], width:1.5 } });
  dot(s1, 1.12, y + 0.165, it[1], 0.11);
  s1.addText(it[0], { x:1.34, y, w:3.8, h:0.44, fontSize:12.5, fontFace:FONT,
    color:"FFFFFF", valign:"middle", margin:0 });
});
const coverBars = [
  [9.8, 3.0, C.teal, "Isolate-centric"],
  [10.9, 3.9, C.orange, "Disease·Chem·\nControl"],
  [12.0, 4.6, C.green, "Multi-omics +\nTools"]
];
coverBars.forEach(b => {
  const bx = b[0], bh = b[1], by = 6.55 - bh;
  s1.addShape(RECT, { x:bx, y:by, w:0.78, h:bh, fill:{ color:b[2] }, line:{ color:b[2], width:0 } });
  s1.addText(b[3], { x:bx - 0.11, y:6.63, w:1.0, h:0.32, fontSize:8.5,
    fontFace:FONT, color:"9FB3A4", align:"center", margin:0 });
});
s1.addText("Nucleic Acids Research · gkag1085 & gkag1094 · Database Issue 2027",
  { x:MX, y:6.98, w:9, h:0.26, fontSize:10, fontFace:FONT, color:"6E8478", margin:0 });

/* ---------- S2 Situation ---------- */
const s2 = pres.addSlide();
s2.background = { color:C.bg };
kickerTitle(s2, "TL;DR", "结论先行：能发——但不能以「又一个植物病毒数据库」的身份投");
card(s2, MX, 1.72, 5.85, 1.66);
s2.addShape(RECT, { x:MX, y:1.72, w:0.09, h:1.66, fill:{ color:C.green }, line:{ color:C.green, width:0 } });
s2.addText([
  { text:"赛道没有关门，但门槛抬高了", options:{ bold:true, fontSize:15.5, color:C.text, breakLine:true } },
  { text:"2026 专刊 899 投 182 录（约20%）；2027 期已闭卷，PVDive 与 PVDCDB 都在 2027 期；下一窗口是 2028 期。", options:{ fontSize:11.5, color:C.body } }
], { x:MX + 0.3, y:1.9, w:5.3, h:1.35, fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:6 });
card(s2, 6.75, 1.72, 5.98, 1.66);
s2.addShape(RECT, { x:6.75, y:1.72, w:0.09, h:1.66, fill:{ color:C.amber }, line:{ color:C.amber, width:0 } });
s2.addText([
  { text:"差异化 = 生存条件", options:{ bold:true, fontSize:15.5, color:C.text, breakLine:true } },
  { text:"同期刊出两篇植物病毒库后，审稿人必然追问「与 PVDive / PVDCDB 的明确差异」。我们的差异化本钱是组学工具链与可审计证据，不是「又一个序列库」。", options:{ fontSize:11.5, color:C.body } }
], { x:7.05, y:1.9, w:5.45, h:1.35, fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:6 });
s2.addText("三条投稿路径", { x:MX, y:3.6, w:6, h:0.3, fontSize:14, fontFace:FONT,
  color:C.text, bold:true, margin:0 });
const paths = [
  { x:MX, fill:C.greenLt, c:C.green, tag:"A · 主攻（推荐）", title:"2028 数据库专刊",
    lines:["提案约 2027-07，全稿约 2027-08", "时间充裕：完成整改 + 补验证", "专刊聚光灯 + 同行引用锚点"] },
  { x:4.74, fill:C.tealLt, c:C.teal, tag:"B · 快线备选", title:"NAR 常规刊期",
    lines:["Database 栏目全年接受投稿", "整改完成即可投（如 2027-03）", "快，但失去专刊聚光灯"] },
  { x:8.88, fill:"F8F1E3", c:C.amber, tag:"C · 保守路线", title:"先补差异化再投",
    lines:["bioRxiv 预印本先行占位", "补 20-50 对引物湿验证", "适合内部对差异化存疑时"] }
];
paths.forEach(p => {
  card(s2, p.x, 4.02, 3.85, 2.3, p.fill);
  chip(s2, p.x + 0.22, 4.24, 1.95, p.c, p.tag, { bold:true });
  s2.addText(p.title, { x:p.x + 0.22, y:4.72, w:3.4, h:0.34, fontSize:15,
    fontFace:FONT, color:C.text, bold:true, margin:0 });
  s2.addText(p.lines.map((t, i) => ({ text:t, options:{ fontSize:10.5, color:C.body,
    bullet:{ code:"2022" }, breakLine:i < p.lines.length - 1 } })),
    { x:p.x + 0.22, y:5.2, w:3.42, h:1.0, fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:4 });
});
s2.addShape(RECT, { x:MX, y:6.56, w:CW, h:0.44, fill:{ color:"EAF2EC" }, line:{ color:"CBDCCF", width:1 } });
s2.addText("窗口期：2027 专刊已闭卷（两篇新文即 2027 期 advance articles）；2028 期提案约 2027-07、全稿约 2027-08，以 NAR 官网最终日期为准。",
  { x:MX + 0.2, y:6.56, w:CW - 0.4, h:0.44, fontSize:11, fontFace:FONT, color:C.text, valign:"middle", margin:0 });
footer(s2, 2);

/* ---------- S3 Competitor overview ---------- */
const s3 = pres.addSlide();
s3.background = { color:C.bg };
kickerTitle(s3, "THE FIELD", "两篇新文速览：同一期专刊，两种相反的打法", "均为 NAR 数据库专刊 2027 期 advance article · 间隔 12 天先后上线");
const comps = [
  { x:MX, c:C.teal, name:"PVDive", sub:"Plant Virus Diversity Database",
    meta:"Leibniz Institute DSMZ（德国）· doi:10.1093/nar/gkag1085 · 2026-11-14",
    pos:"毒株/样品级「多样性数据库」：以 DSMZ 植物病毒收藏馆的 isolates & samples 为轴，整合公共物种与宿主数据；强调 FAIR、可被 digital agents 检索。",
    nums:[["馆藏毒株/样品","数据轴心"],["高级检索","多维度"],["序列查看器","在线浏览"],
          ["宿主图库","可视化"],["RESTful API","程序接口"],["早期原型","2026-03 自述"]],
    note:"数据总量未公开——不与其比总量，比「资源属性」" },
  { x:6.85, c:C.orange, name:"PVDCDB", sub:"PlantVirDisConDB",
    meta:"华中师范大学（武汉）· doi:10.1093/nar/gkag1094 · 2026-11-02",
    pos:"关系型知识库：病毒→宿主→病害→靶标→抗病毒化合物全链关联，外加 AI 活性预测模块；实验/预测、实测/建模分层标注，免登录。",
    nums:[["≈5,000","病毒/亚病毒记录"],["38,272","序列 accession"],["≈1,900","宿主"],
          ["4,800","病害名"],["≈5,000","结构记录"],["25,380","小分子"]],
    note:"另含 74,726 活性行（4,592 植物 + 70,134 背景）与 QSAR 模块" }
];
comps.forEach(cd => {
  card(s3, cd.x, 1.78, 5.88, 4.72);
  s3.addShape(RECT, { x:cd.x, y:1.78, w:5.88, h:0.14, fill:{ color:cd.c }, line:{ color:cd.c, width:0 } });
  s3.addText(cd.name, { x:cd.x + 0.3, y:2.08, w:1.9, h:0.42, fontSize:21,
    fontFace:FONT, color:cd.c, bold:true, margin:0 });
  s3.addText(cd.sub, { x:cd.x + 2.15, y:2.16, w:3.4, h:0.3, fontSize:10.5,
    fontFace:FONT, color:C.muted, italic:true, margin:0 });
  s3.addText(cd.meta, { x:cd.x + 0.3, y:2.56, w:5.28, h:0.36, fontSize:10,
    fontFace:FONT, color:C.muted, margin:0 });
  s3.addText(cd.pos, { x:cd.x + 0.3, y:3.0, w:5.28, h:1.1, fontSize:11.5,
    fontFace:FONT, color:C.body, valign:"top", margin:0 });
  cd.nums.forEach((n, i) => {
    const gx = cd.x + 0.3 + (i % 3) * 1.78;
    const gy = 4.2 + Math.floor(i / 3) * 0.92;
    s3.addText(n[0], { x:gx, y:gy, w:1.7, h:0.3, fontSize:14, fontFace:FONT,
      color:cd.c, bold:true, margin:0 });
    s3.addText(n[1], { x:gx, y:gy + 0.3, w:1.7, h:0.24, fontSize:9, fontFace:FONT,
      color:C.muted, margin:0 });
  });
  s3.addText(cd.note, { x:cd.x + 0.3, y:6.1, w:5.28, h:0.3, fontSize:9.5,
    fontFace:FONT, color:C.muted, italic:true, margin:0 });
});
s3.addShape(RECT, { x:MX, y:6.68, w:CW, h:0.36, fill:{ color:"EAF2EC" }, line:{ color:"CBDCCF", width:1 } });
s3.addText("信号：植物病毒库「专刊槽位」出现同题竞争——但 NAR 愿意连收两篇，说明题材本身没有关门。",
  { x:MX + 0.2, y:6.68, w:CW - 0.4, h:0.36, fontSize:10.5, fontFace:FONT, color:C.text, valign:"middle", margin:0 });
footer(s3, 3);

/* ---------- S4 PVDive deep dive ---------- */
const s4 = pres.addSlide();
s4.background = { color:C.bg };
kickerTitle(s4, "COMPETITOR 1", "PVDive：DSMZ 毒株馆为轴的「多样性数据库」",
  "gkag1085 · NAR 2027 期 · Leibniz Institute DSMZ");
card(s4, MX, 1.8, 6.0, 4.9);
s4.addShape(RECT, { x:MX, y:1.8, w:0.09, h:4.9, fill:{ color:C.teal }, line:{ color:C.teal, width:0 } });
s4.addText("定位与背景", { x:MX + 0.3, y:2.0, w:5.4, h:0.34, fontSize:15,
  fontFace:FONT, color:C.teal, bold:true, margin:0 });
const pvRows = [
  ["DSMZ 植物病毒收藏馆", "以馆藏 isolates & samples 的标准化数据为轴心，整合公共物种/宿主信息"],
  ["DigiDive 家族框架", "与 PhageDive、TYGS、LPSN 同族技术栈，DSMZ Digital Diversity Hub 门户成员"],
  ["早期原型", "2026-03 官网新闻自述 early prototype；论文未公开全库序列总量"],
  ["FAIR + Agent 友好", "摘要原话：让数据「not easily searchable by scientists or digital agents」成为过去"],
  ["独特资产", "实体毒株、抗血清等实物资源背书——纯线上库没有的资源型护城河"]
];
pvRows.forEach((r, i) => {
  pointRow(s4, MX + 0.3, 2.5 + i * 0.84, 5.55, r[0], r[1], C.teal, { size:11.5, h:0.8 });
});
card(s4, 6.9, 1.8, 5.83, 2.4);
s4.addText("已见功能面板", { x:7.2, y:2.0, w:5.2, h:0.34, fontSize:15,
  fontFace:FONT, color:C.text, bold:true, margin:0 });
const pvFeat = ["高级检索", "序列查看器", "宿主图库", "交互式数据视图", "RESTful API"];
pvFeat.forEach((f, i) => {
  const fx = 7.2 + (i % 3) * 1.78, fy = 2.5 + Math.floor(i / 3) * 0.5;
  chip(s4, fx, fy, 1.66, C.teal, f, { fill:"FFFFFF", textColor:C.teal });
});
s4.addText("未见：组学分析工具、AI 问答、批量下载声明", { x:7.2, y:3.66, w:5.3, h:0.3,
  fontSize:10.5, fontFace:FONT, color:C.muted, italic:true, margin:0 });
card(s4, 6.9, 4.5, 5.83, 2.2, "EFF5EF");
s4.addText("对我们的启示", { x:7.2, y:4.7, w:5.2, h:0.34, fontSize:15,
  fontFace:FONT, color:C.green, bold:true, margin:0 });
const pvLessons = [
  "竞品讲「标准化+可检索性」；我们讲「组学工具链+可审计证据」。",
  "正面对比时不在「标准化检索」维度纠缠，引用其作为 complementary resource。",
  "对比表中其数据总量标「未公开」，避免编造竞品数字。"
];
s4.addText(pvLessons.map((t, i) => ({ text:t, options:{ fontSize:12, color:C.body,
  bullet:{ code:"2022" }, breakLine:i < pvLessons.length - 1 } })),
  { x:7.2, y:5.12, w:5.35, h:1.45, fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:9 });
footer(s4, 4);

/* ---------- S5 PVDCDB deep dive ---------- */
const s5 = pres.addSlide();
s5.background = { color:C.bg };
kickerTitle(s5, "COMPETITOR 2", "PVDCDB：病害-化学-防控关系库 + AI 活性预测",
  "gkag1094 · NAR 2027 期 · 华中师范大学 · 数据截至 2026-07");
const pvcdbStats = [
  ["≈5,000", "病毒/亚病毒记录"], ["38,272", "序列 accession"],
  ["≈1,900", "宿主"], ["≈9,000", "病毒-宿主关联"],
  ["4,800", "病害名"], ["4,870", "病害-症状关系"],
  ["≈5,000", "结构（AFDB 4,668+PDB 294）"], ["25,380", "小分子（1,251 植物+24,595 通用）"],
  ["74,726", "活性行（4,592 植物+70,134 背景）"], ["38,480", "化合物-靶标关系"],
  ["12 类×2,156", "防控记录 + EPPO 455"], ["QSAR", "6 模型投票 × 15 病毒"]
];
pvcdbStats.forEach((d, i) => {
  const gx = MX + (i % 4) * 3.07;
  const gy = 1.82 + Math.floor(i / 4) * 1.3;
  statTile(s5, gx, gy, 2.92, 1.18, d[0], d[1], C.orange, "FFFFFF");
});
s5.addShape(RECT, { x:MX, y:5.82, w:CW, h:1.05, fill:{ color:"F8EFE7" }, line:{ color:"E8D5C5", width:1 } });
s5.addText("方法学卖点：分层标注", { x:MX + 0.25, y:5.95, w:6, h:0.3, fontSize:13,
  fontFace:FONT, color:C.orange, bold:true, margin:0 });
s5.addText("实验结构 vs 预测结构分开标；实测活性 vs 建模活性分开标；QSAR 排序附适用域（applicability domain）警示，明示「排序 ≠ 田间药效」。",
  { x:MX + 0.25, y:6.25, w:CW - 0.5, h:0.5, fontSize:11.5, fontFace:FONT, color:C.body, margin:0 });
footer(s5, 5);

/* ---------- S6 Data scale table ---------- */
const s6 = pres.addSlide();
s6.background = { color:C.bg };
kickerTitle(s6, "HEAD-TO-HEAD · 数据规模", "数据规模对比：三个库各占了哪些山头",
  "「—」= 未覆盖；「未公开」= 未发布总量；竞品数字为论文摘要/官网口径");
const data6 = [
  ["全量序列记录", "213,112 条", "未公开（馆藏样品级为轴）", "≈38,272 accessions"],
  ["非冗余参考 / ICTV 覆盖", "8,787 参考；2,612/2,782 植物种（93.9%）", "—", "—"],
  ["3D 结构", "53,240 模型 · 4,252 种", "未公开", "≈5,000 条"],
  ["引物", "83,830 对 · 4,789 种 · 50 科", "无", "无"],
  ["抗病毒基因 & sRNA", "16,191 基因 + 83,166 miRNA + 322,214 vsiRNA", "无", "无"],
  ["EVE 内源性病毒元件", "150,136 位点 · 1,527 基因组", "无", "无"],
  ["化合物", "1,697（全文献句级溯源）", "—", "≈25,380"],
  ["活性行", "1,010（文献句级，unverified）", "—", "≈74,726（4,592 植物）"],
  ["防控/检测记录", "7,649 条 · 12/12 类", "—", "≈2,156 + EPPO 455"],
  ["文献层", "33,325 追踪/6,525 AI 精读", "—", "—"],
  ["更新机制", "月度增量 + DATA_VERSION 版本化", "DSMZ 馆藏持续维护", "快照（截至 2026-07）"],
  ["程序接口", "66 数据集 REST + OpenAPI + MCP", "RESTful API", "开放 JSON（无正式文档）"]
];
const hdrFill6 = [C.ink, C.green, C.teal, C.orange];
const t6 = [["维度", "我们（PVD Pipeline）", "PVDive", "PVDCDB"].map((t, i) => ({
  text:t, options:{ fill:{ color:hdrFill6[i] }, color:"FFFFFF", bold:true, fontSize:11.5, align:"center", valign:"middle" }
}))];
data6.forEach(r => {
  t6.push(r.map((t, i) => ({
    text:t,
    options: i === 0 ? { fill:{ color:"EFF3EC" }, color:C.body, bold:true, fontSize:10 }
      : i === 1 ? { fill:{ color:C.greenLt }, color:"0E4A33", bold:true, fontSize:10 }
      : { fill:{ color:"FFFFFF" }, color:C.body, fontSize:10 }
  })));
});
s6.addTable(t6, { x:MX, y:1.76, w:CW, colW:[2.45, 3.6, 2.85, 3.23], rowH:0.34,
  margin:0.05, valign:"middle", border:{ pt:0.75, color:"D5DED5" }, fontFace:FONT });
s6.addText("注：我们 = docs/data/DATA_VERSION（2026-11-12 冻结快照，实测 8,787/213,112）；竞品 = 论文摘要/官网（含仓库 PVDCDB 吸收文档实测）。",
  { x:MX, y:7.1, w:10.9, h:0.26, fontSize:9, fontFace:FONT, color:C.muted, margin:0 });
s6.addText("06", { x:W - 1.0, y:7.1, w:0.4, h:0.26, fontSize:10, fontFace:FONT,
  color:C.muted, align:"right", margin:0 });

/* ---------- S7 Capability table ---------- */
const s7 = pres.addSlide();
s7.background = { color:C.bg };
kickerTitle(s7, "HEAD-TO-HEAD · 能力", "能力对比：工具链与开放层是我们的主场",
  "「未见」= 论文/官网未见该能力描述；竞品能力以论文所述为准");
const data7 = [
  ["统一门户", "✓ 25 卡门户聚合 25 个模块", "✓ DigiDive 单库门户", "✓ 关联记录检索"],
  ["跨模块检索", "✓ 全站搜索 + Explorer 8 面板联动筛选", "✓ 高级检索", "✓ 实体关联检索"],
  ["结构查看器", "✓ Mol* + 3Dmol · 53,240 模型", "未见", "✓ ≈5,000 条 · 实验/预测分层"],
  ["序列浏览", "✓ MSA 热图 + 变异率 + 多格式下载", "✓ sequence viewer", "✓ 序列获取"],
  ["在线分析工具", "✓ 引物在线设计 + Metabuli 分类 + ORF 注释 + NCBI 提交包", "未见", "✓ 相似性搜索 + QSAR"],
  ["AI 问答 / 知识库", "✓ RAG（129,401 段落）+ 文献 AI 精读 6,525 篇", "未见", "未见"],
  ["程序化 API", "✓ 66 数据集 + OpenAPI + MCP", "✓ RESTful API", "✓ 开放 JSON（无正式文档）"],
  ["Agent 接口", "✓ MCP：10 个 LLM 工具", "未见", "未见"],
  ["批量下载", "✓ FASTA/TSV/JSON/SQLite", "未公开", "△ 实体 CSV 链接 404（实测）"],
  ["免登录访问", "✓ 全站免登录", "✓", "✓"],
  ["更新承诺", "✓ 月度增量 + 版本号", "✓ 馆藏持续维护", "△ 快照式（as of 2026-07）"]
];
const hdrFill7 = [C.ink, C.green, C.teal, C.orange];
const t7 = [["维度", "我们（PVD Pipeline）", "PVDive", "PVDCDB"].map((t, i) => ({
  text:t, options:{ fill:{ color:hdrFill7[i] }, color:"FFFFFF", bold:true, fontSize:11.5, align:"center", valign:"middle" }
}))];
data7.forEach(r => {
  t7.push(r.map((t, i) => ({
    text:t,
    options: i === 0 ? { fill:{ color:"EFF3EC" }, color:C.body, bold:true, fontSize:10 }
      : i === 1 ? { fill:{ color:C.greenLt }, color:"0E4A33", bold:true, fontSize:10 }
      : { fill:{ color:"FFFFFF" }, color:C.body, fontSize:10 }
  })));
});
s7.addTable(t7, { x:MX, y:1.76, w:CW, colW:[2.1, 4.3, 2.7, 3.03], rowH:0.36,
  margin:0.05, valign:"middle", border:{ pt:0.75, color:"D5DED5" }, fontFace:FONT });
s7.addText("差异化重心：竞品「只读」为主，我们把数据库做成「可执行」的工作台——鉴定→注释→结构→引物→NCBI 提交全链闭环。",
  { x:MX, y:7.1, w:10.9, h:0.26, fontSize:9, fontFace:FONT, color:C.muted, margin:0 });
s7.addText("07", { x:W - 1.0, y:7.1, w:0.4, h:0.26, fontSize:10, fontFace:FONT,
  color:C.muted, align:"right", margin:0 });

/* ---------- S8 Positioning map ---------- */
const s8 = pres.addSlide();
s8.background = { color:C.bg };
kickerTitle(s8, "POSITIONING", "定位地图：三者互补，而非同质竞争",
  "差异化本身就是 NAR 投稿的叙事空间——论文中把两篇作为 complementary resources 引用");
const maps = [
  { x:MX, w:3.88, fill:"F3F8FA", c:C.teal, name:"PVDive", rows:[
    ["轴心", "毒株 / 样品（馆藏实体）"],
    ["故事", "标准化 + FAIR 可检索性（对人和对 digital agents）"],
    ["用户", "分类学家、检疫机构、馆藏资源使用者"],
    ["护城河", "实体毒株/抗血清资源；DSMZ 国家资源中心背书"] ] },
  { x:4.72, w:3.88, fill:"FBF4EE", c:C.orange, name:"PVDCDB", rows:[
    ["轴心", "病害 → 化学 → 防控知识链"],
    ["故事", "知识整合 + AI 活性排序（附适用域）"],
    ["用户", "抗病毒筛选、植保与防控决策"],
    ["护城河", "QSAR 模块 + 实测/建模分层标注体系"] ] },
  { x:8.85, w:3.88, fill:"F0F7F2", c:C.green, name:"我们", rows:[
    ["轴心", "序列 → 结构 → 工具"],
    ["故事", "多组学基础设施 + 证据可审计"],
    ["用户", "病毒学家、诊断开发、组学研究者"],
    ["护城河", "唯一「鉴定→注释→结构→引物→提交」全链闭环；66 数据集 API + MCP"] ] }
];
maps.forEach(m => {
  card(s8, m.x, 1.8, m.w, 4.4, m.fill);
  s8.addShape(RECT, { x:m.x, y:1.8, w:m.w, h:0.12, fill:{ color:m.c }, line:{ color:m.c, width:0 } });
  s8.addText(m.name, { x:m.x + 0.28, y:2.05, w:3.2, h:0.36, fontSize:17,
    fontFace:FONT, color:m.c, bold:true, margin:0 });
  m.rows.forEach((r, i) => {
    const ry = 2.62 + i * 0.9;
    dot(s8, m.x + 0.28, ry + 0.07, m.c, 0.11);
    s8.addText([{ text:r[0], options:{ bold:true, color:m.c } },
      { text:"\u3000" + r[1], options:{ color:C.body } }],
      { x:m.x + 0.48, y:ry, w:3.25, h:0.88, fontSize:10.5, fontFace:FONT, valign:"top", margin:0 });
  });
});
s8.addShape(RECT, { x:MX, y:6.45, w:CW, h:0.5, fill:{ color:"EAF2EC" }, line:{ color:"CBDCCF", width:1 } });
s8.addText("结论：三个库的轴心互不重叠 → 投稿叙事不是「替代谁」，而是「在两者之间补上组学基础设施这一层」。",
  { x:MX + 0.2, y:6.45, w:CW - 0.4, h:0.5, fontSize:11.5, fontFace:FONT, color:C.text, bold:true, valign:"middle", margin:0 });
footer(s8, 8);

/* ---------- S9 Strengths ---------- */
const s9 = pres.addSlide();
s9.background = { color:C.bg };
kickerTitle(s9, "STRENGTHS", "我们的六张底牌（全部可验证，全部有工件支撑）", null);
const cards9 = [
  ["序列规模", "213,112 全量 / 8,787 参考", "93.9% ICTV MSL41 植物宿主种覆盖（2,612/2,782），月度增量更新"],
  ["结构覆盖", "53,240 模型 · 4,252 种", "RVPSD+vpSAT+AFDB+BFVD+VAD+自折叠；Mol* 内嵌查看器；UniProt 口径 95.4% 有结构"],
  ["工具链闭环", "83,830 引物对 + 4 个在线工具", "引物在线设计、Metabuli 宏基因组分类、ORF/蛋白注释、NCBI 提交包生成"],
  ["证据可审计", "379 病害 88.9% supported 复核", "文献挖掘精度 82.5–92.5%；5,098×10 维覆盖矩阵；防控 12 类证据分层"],
  ["开放层", "66 数据集 REST API + MCP", "OpenAPI 文档 + 10 个 LLM 工具；AI RAG 问答（129,401 段落索引）"],
  ["持续性", "月度增量 + DATA_VERSION", "竞品多为一次性快照或馆藏维护；我们是流水线级持续运营"]
];
cards9.forEach((c, i) => {
  const gx = MX + (i % 3) * 4.13;
  const gy = 1.8 + Math.floor(i / 3) * 2.42;
  card(s9, gx, gy, 3.95, 2.25);
  s9.addShape(RECT, { x:gx, y:gy, w:0.09, h:2.25, fill:{ color:C.green }, line:{ color:C.green, width:0 } });
  s9.addText(c[0], { x:gx + 0.28, y:gy + 0.16, w:3.5, h:0.3, fontSize:14.5,
    fontFace:FONT, color:C.text, bold:true, margin:0 });
  s9.addText(c[1], { x:gx + 0.28, y:gy + 0.55, w:3.5, h:0.6, fontSize:13.5,
    fontFace:FONT, color:C.green, bold:true, margin:0, valign:"top" });
  s9.addText(c[2], { x:gx + 0.28, y:gy + 1.25, w:3.5, h:0.9, fontSize:10.5,
    fontFace:FONT, color:C.body, margin:0, valign:"top" });
});
footer(s9, 9);

/* ---------- S10 Gaps ---------- */
const s10 = pres.addSlide();
s10.background = { color:C.bg };
kickerTitle(s10, "GAPS", "差距与硬伤：投稿前必须直面的清单",
  "左栏是「数字短板」（部分无解，如实呈现）；右栏是「审稿风险」（必须整改）");
card(s10, MX, 1.8, 5.95, 4.9);
s10.addShape(RECT, { x:MX, y:1.8, w:0.09, h:4.9, fill:{ color:C.orange }, line:{ color:C.orange, width:0 } });
s10.addText("对竞品的数字短板（vs PVDCDB）", { x:MX + 0.3, y:2.0, w:5.4, h:0.34,
  fontSize:14.5, fontFace:FONT, color:C.orange, bold:true, margin:0 });
const gapsL = [
  ["化合物总量", "1,697 vs ≈25,380（后者 24,595 为通用背景，植物向 1,251）"],
  ["活性行", "1,010 vs ≈74,726（后者 70,134 为背景库）"],
  ["病害实体", "379 vs ≈4,831"],
  ["PVDive 护城河", "实体毒株/抗血清资源背书——纯线上库没有的资源型护城河"]
];
gapsL.forEach((r, i) => {
  pointRow(s10, MX + 0.3, 2.58 + i * 1.0, 5.4, r[0], r[1], C.orange, { size:11.5, h:0.92 });
});
card(s10, 6.85, 1.8, 5.88, 4.9);
s10.addShape(RECT, { x:6.85, y:1.8, w:0.09, h:4.9, fill:{ color:C.red }, line:{ color:C.red, width:0 } });
s10.addText("方法学与叙事风险（NAR 审稿视角）", { x:7.15, y:2.0, w:5.35, h:0.34,
  fontSize:14.5, fontFace:FONT, color:C.red, bold:true, margin:0 });
const gapsR = [
  ["验证缺口", "引物 in silico、活性 unverified、RAG 无 ground truth、宿主无 held-out"],
  ["数字口径漂移", "参考序列 9,022/9,183/8,782 三套并存；全量 199K/211K/213K/218K 多套——自审报告称 desk-reject 级"],
  ["PAmiRDB 文案旧口径", "门户仍写「三算法共识」，实际为自研 SW + 启发式复核"],
  ["叙事风险", "以「植物病毒数据库」身份投，审稿人第一问：为何还需要第三个？"]
];
gapsR.forEach((r, i) => {
  pointRow(s10, 7.15, 2.58 + i * 1.0, 5.35, r[0], r[1], C.red, { size:11.5, h:0.92 });
});
footer(s10, 10);

/* ---------- S11 NAR logic ---------- */
const s11 = pres.addSlide();
s11.background = { color:C.bg };
kickerTitle(s11, "NAR LOGIC", "NAR 的录用逻辑与赛道信号", "Database Issue 录用四要件 + 2026 专刊数据点");
card(s11, MX, 1.8, 4.6, 4.85);
s11.addShape(RECT, { x:MX, y:1.8, w:0.09, h:4.85, fill:{ color:C.green }, line:{ color:C.green, width:0 } });
s11.addText("2026 专刊数据点", { x:MX + 0.28, y:2.0, w:4.1, h:0.34, fontSize:14.5,
  fontFace:FONT, color:C.green, bold:true, margin:0 });
s11.addText("899 → 182", { x:MX + 0.28, y:2.55, w:4.0, h:0.8, fontSize:42,
  fontFace:FONT, color:C.green, bold:true, margin:0 });
s11.addText("投稿 → 录用（84 新库 + 86 更新）", { x:MX + 0.28, y:3.45, w:4.1, h:0.3,
  fontSize:12, fontFace:FONT, color:C.body, margin:0 });
s11.addText("≈20% 录取率", { x:MX + 0.28, y:3.95, w:4.0, h:0.5, fontSize:24,
  fontFace:FONT, color:C.amber, bold:true, margin:0 });
s11.addText("更新库占 2026 专刊录用近半（86/182）→ NAR 极度看重「持续维护的存量库」；更新型投稿是更稳的入场方式。",
  { x:MX + 0.28, y:4.62, w:4.0, h:0.95, fontSize:11.5, fontFace:FONT, color:C.body, margin:0, valign:"top" });
s11.addText("录用构成：新库 vs 更新库（篇数）", { x:MX + 0.28, y:5.62, w:3.9, h:0.26, fontSize:10.5,
  fontFace:FONT, color:C.body, bold:true, margin:0 });
s11.addText("84 新库", { x:MX + 0.3, y:5.94, w:0.8, h:0.22, fontSize:10.5,
  fontFace:FONT, color:C.green, bold:true, margin:0, valign:"middle" });
s11.addShape(RECT, { x:MX + 1.15, y:5.98, w:1.83, h:0.22, fill:{ color:C.green }, line:{ color:C.green, width:0 } });
s11.addText("86 更新库", { x:MX + 0.3, y:6.24, w:0.9, h:0.2, fontSize:10.5,
  fontFace:FONT, color:C.amber, bold:true, margin:0, valign:"middle" });
s11.addShape(RECT, { x:MX + 1.15, y:6.28, w:1.87, h:0.22, fill:{ color:C.amber }, line:{ color:C.amber, width:0 } });
const reqs = [
  ["① 免费开放", "无登录、稳定 URL、可批量下载——NAR 硬性门槛"],
  ["② 领域价值", "审稿人第一问「为何还需要一个库」——差异化故事必须先于数据"],
  ["③ FAIR 与可引用版本", "版本号 + 数据可用性声明与实物对齐；提供版本引用页"],
  ["④ 维护承诺", "更新历史与持续运营证据——我们已具备月度增量 + DATA_VERSION"]
];
reqs.forEach((r, i) => {
  const ry = 1.8 + i * 1.2;
  card(s11, 5.5, ry, 7.11, 1.02);
  s11.addShape(RECT, { x:5.5, y:ry, w:0.09, h:1.02, fill:{ color:C.green }, line:{ color:C.green, width:0 } });
  s11.addText(r[0], { x:5.8, y:ry + 0.10, w:6.6, h:0.3, fontSize:13.5,
    fontFace:FONT, color:C.text, bold:true, margin:0 });
  s11.addText(r[1], { x:5.8, y:ry + 0.46, w:6.7, h:0.5, fontSize:11,
    fontFace:FONT, color:C.body, margin:0, valign:"top" });
});
s11.addShape(RECT, { x:MX, y:6.62, w:CW, h:0.4, fill:{ color:"EAF2EC" }, line:{ color:"CBDCCF", width:1 } });
s11.addText("信号解读：NAR 连收两篇植物病毒库 → 题材没有关门；2028 期的入场券 = 差异化故事 + 整改后的数字纪律。",
  { x:MX + 0.2, y:6.62, w:CW - 0.4, h:0.4, fontSize:10.5, fontFace:FONT, color:C.text, valign:"middle", margin:0 });
footer(s11, 11);

/* ---------- S12 Decision ---------- */
const s12 = pres.addSlide();
s12.background = { color:C.bg };
kickerTitle(s12, "DECISION", "三条路径怎么选：A 主攻、B 快线、C 保守",
  "推荐 A 为主攻、B 为快线备选——先整改再决定，决策点在 2027-06 前完成");
const decid = [
  { x:MX, fill:C.greenLt, c:C.green, tag:"A · 主攻（推荐）", title:"2028 数据库专刊", rows:[
    ["时间", "提案约 2027-07，全稿约 2027-08"],
    ["动作", "完成整改清单 + 补验证，以平台级叙事投"],
    ["优点", "专刊聚光灯；数据库领域最高可见度"],
    ["风险", "2028 期再出新的植物病毒库（中低）"] ] },
  { x:4.73, fill:C.tealLt, c:C.teal, tag:"B · 快线备选", title:"NAR 常规刊期", rows:[
    ["时间", "整改完成即可投（如 2027-03）"],
    ["动作", "Database 栏目全年接受投稿"],
    ["优点", "快、无专刊截稿压力"],
    ["风险", "常规池竞争更大，失去专刊聚光灯"] ] },
  { x:8.86, fill:"F8F1E3", c:C.amber, tag:"C · 保守路线", title:"先补差异化再投", rows:[
    ["时间", "视补强进度，2027 年内"],
    ["动作", "bioRxiv 预印本先行 + 补引物湿验证"],
    ["代价", "占用主线时间；预印本消耗部分首发权"],
    ["风险", "若差异化仍存疑，周期更长"] ] }
];
decid.forEach(d => {
  card(s12, d.x, 1.8, 3.88, 4.55, d.fill);
  chip(s12, d.x + 0.22, 2.02, 1.95, d.c, d.tag, { bold:true });
  s12.addText(d.title, { x:d.x + 0.22, y:2.5, w:3.45, h:0.36, fontSize:15.5,
    fontFace:FONT, color:C.text, bold:true, margin:0 });
  d.rows.forEach((r, i) => {
    s12.addText([{ text:r[0], options:{ bold:true, color:d.c } },
      { text:"\u3000" + r[1], options:{ color:C.body } }],
      { x:d.x + 0.22, y:3.05 + i * 0.82, w:3.45, h:0.8, fontSize:10.5,
        fontFace:FONT, valign:"top", margin:0 });
  });
});
s12.addShape(RECT, { x:MX, y:6.58, w:CW, h:0.44, fill:{ color:"EAF2EC" }, line:{ color:"CBDCCF", width:1 } });
s12.addText("并行策略：整改期间先挂 bioRxiv 占位（C 的第一步）→ 主投 A；若 2027-06 前差异化证据仍不足，转 B 快线。",
  { x:MX + 0.2, y:6.58, w:CW - 0.4, h:0.44, fontSize:11, fontFace:FONT, color:C.text, valign:"middle", margin:0 });
footer(s12, 12);

/* ---------- S13 Action list ---------- */
const s13 = pres.addSlide();
s13.background = { color:C.bg };
kickerTitle(s13, "ACTION LIST", "投稿前整改清单：12 项，按组推进",
  "全部可由现有流水线工件支撑；完成度可用 /coverage/ 的审计机制追踪");
const groups13 = [
  { c:C.green, title:"① 数字一致性", items:[
    "冻结 DATA_VERSION 快照，论文/门户/API 数字单一来源",
    "口径表注：designs vs dedup、records vs species、merged vs triplets",
    "门户卡片旧口径刷新（疾病 459/351 → v5 379/512 等）" ] },
  { c:C.amber, title:"② 方法学表述", items:[
    "PAmiRDB：删「三算法共识」→ 改「自研 SW + 启发式」",
    "引物/活性页面与论文标注 in silico / literature snippet",
    "EVE 写「integration sites」，不写「150,136 病毒」" ] },
  { c:C.teal, title:"③ 验证补强", items:[
    "20–50 对引物湿验证（RT-PCR/qPCR）",
    "活性层：补全文化抽取或明示「literature-only」定位声明",
    "宿主分类 held-out 评估（已有 14.7M 记录可复用）" ] },
  { c:C.orange, title:"④ 竞品与站点", items:[
    "论文对比表正面引用 PVDive 与 PVDCDB（互补定位）",
    "化合物-靶标闭环缺口如实声明（0 挂接 PVDB-T 是数据事实）",
    "稳定 URL / 版本页 / 数据可用性声明与实物对齐" ] }
];
groups13.forEach((g, gi) => {
  const gx = MX + (gi % 2) * 6.25;
  const gy = 1.8 + Math.floor(gi / 2) * 2.28;
  card(s13, gx, gy, 5.9, 2.1);
  s13.addShape(RECT, { x:gx, y:gy, w:0.09, h:2.1, fill:{ color:g.c }, line:{ color:g.c, width:0 } });
  s13.addText(g.title, { x:gx + 0.28, y:gy + 0.15, w:5.3, h:0.3, fontSize:13.5,
    fontFace:FONT, color:g.c, bold:true, margin:0 });
  s13.addText(g.items.map((t, i) => ({ text:t, options:{ fontSize:12, color:C.body,
    bullet:{ code:"2610" }, breakLine:i < g.items.length - 1 } })),
    { x:gx + 0.28, y:gy + 0.55, w:5.35, h:1.5, fontFace:FONT, valign:"top", margin:0, paraSpaceAfter:14 });
});
footer(s13, 13);

/* ---------- S14 Timeline ---------- */
const s14 = pres.addSlide();
s14.background = { color:C.bg };
kickerTitle(s14, "TIMELINE", "行动时间表：从整改到投稿的 10 个月",
  "快线（B 路径）并行选项：2027-03 前投 NAR 常规刊期");
s14.addShape(RECT, { x:1.75, y:2.35, w:8.8, h:0.035, fill:{ color:"B9C6BA" }, line:{ color:"B9C6BA", width:0 } });
const nodes14 = [
  [1.75, C.green, "2026-11 ~ 12", "数字冻结 + 方法学文案整改（2–4 周）"],
  [3.95, C.green, "2027-01 ~ 03", "引物湿验证 20–50 对 + 竞品对比表定稿"],
  [6.15, C.teal, "2027-04 ~ 06", "活性层补强或定位声明；\n站点合规"],
  [8.35, C.amber, "2027-07", "NAR 2028 期提案提交"],
  [10.55, C.red, "2027-08", "全稿提交（NAR Database Issue 2028）"]
];
nodes14.forEach((n, i) => {
  s14.addText(n[2], { x:n[0] - 0.85, y:1.72, w:1.7, h:0.3, fontSize:11.5, fontFace:FONT,
    color:n[1], bold:true, align:"center", margin:0 });
  dot(s14, n[0] - 0.09, 2.26, n[1], 0.18);
  const cy = 2.62 + (i % 2) * 1.5;
  card(s14, n[0] - 1.05, cy, 2.1, 1.05);
  s14.addText(n[3], { x:n[0] - 0.92, y:cy + 0.14, w:1.85, h:0.85, fontSize:9.5,
    fontFace:FONT, color:C.body, margin:0, valign:"top" });
});
card(s14, MX, 5.75, 5.95, 1.05, "F0F7F2");
s14.addText([{ text:"关键决策点 2027-06：", options:{ bold:true, color:C.green } },
  { text:"整改 + 验证证据是否足以支撑 A 路径？是 → 2027-07 提案；否 → 转 B 快线投常规刊期。", options:{ color:C.body } }],
  { x:MX + 0.25, y:5.88, w:5.45, h:0.75, fontSize:11.5, fontFace:FONT, valign:"top", margin:0 });
card(s14, 6.85, 5.75, 5.88, 1.05, "F3F8FA");
s14.addText([{ text:"数据截止口径：", options:{ bold:true, color:C.teal } },
  { text:"投稿用 DATA_VERSION 快照（如 2027-06 重跑后的数字），论文 v1 数字与站点实时数字解耦。", options:{ color:C.body } }],
  { x:7.1, y:5.88, w:5.4, h:0.75, fontSize:11.5, fontFace:FONT, valign:"top", margin:0 });
footer(s14, 14);

/* ---------- S15 Closing ---------- */
const s15 = pres.addSlide();
s15.background = { color:C.ink };
s15.addText("ONE-LINE POSITIONING", { x:MX, y:0.75, w:CW, h:0.3, fontSize:12,
  fontFace:FONT, color:C.gold, bold:true, charSpacing:3, margin:0 });
s15.addText([
  { text:"「从 277 GB 公共 GenBank 到可执行诊断与结构洞察：", options:{ breakLine:true } },
  { text:"一个证据可审计的植物病毒组学基础设施。」", options:{} }
],
  { x:MX, y:1.3, w:11.9, h:1.3, fontSize:22, fontSize2: 0, fontFace:FONT, color:"FFFFFF", bold:true,
    valign:"top", margin:0 });
const stats15 = [["213,112", "全量序列记录"], ["53,240", "3D 结构模型"],
  ["83,830", "诊断引物对"], ["66", "API 数据集"]];
stats15.forEach((st, i) => {
  const gx = MX + i * 3.05;
  s15.addText(st[0], { x:gx, y:3.15, w:2.8, h:0.7, fontSize:33, fontFace:FONT,
    color:C.gold, bold:true, margin:0, valign:"middle" });
  s15.addText(st[1], { x:gx, y:3.9, w:2.8, h:0.3, fontSize:12, fontFace:FONT,
    color:"9FB3A4", margin:0 });
});
s15.addShape(RECT, { x:MX, y:4.75, w:CW, h:1.25, fill:{ color:"0F3A2B" }, line:{ color:"1D523B", width:1 } });
s15.addText([{ text:"决策点：", options:{ bold:true, color:C.gold } },
  { text:"是否启动整改（S13 清单 12 项）→ 2027-06 决策 → 2027-07 提案 → 2028 期投稿？若走快线，整改完成即可转常规刊期。",
    options:{ color:"C9DACB" } }],
  { x:MX + 0.3, y:4.95, w:11.5, h:0.85, fontSize:12.5, fontFace:FONT, valign:"middle", margin:0 });
s15.addText("数据来源：NAR gkag1085 / gkag1094 advance articles · EuropePMC · PVDive 官网 · 仓库 DATA_VERSION / PVDCDB 吸收文档 / 自审报告",
  { x:MX, y:6.6, w:12.1, h:0.28, fontSize:10, fontFace:FONT, color:"6E8478", margin:0 });

pres.writeFile({ fileName:"植物病毒数据库竞品分析与NAR可行性.pptx" })
  .then(f => console.log("PPTX_WRITTEN:", f))
  .catch(e => { console.error("BUILD_FAILED:", e); process.exit(1); });
