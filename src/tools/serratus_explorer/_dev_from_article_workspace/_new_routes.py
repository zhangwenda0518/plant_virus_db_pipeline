"""Archived UI fragment. Importing this module must not register routes.

The draft originally relied on names supplied by an enclosing web module.
Keep those dependencies explicit and leave the draft disconnected from the site.
"""


def _route_draft(*, app, request, rows, one, fmt, esc, render, page_links, PER_PAGE):
    @app.route("/serratus/taxonomy")
    def taxonomy_page():
        """科 · 属：左侧分类树（科 → 属），右侧明细。"""
        fam = (request.args.get("family") or "").strip()
        gen = (request.args.get("genus") or "").strip()

        fams = rows("""SELECT f.family, f.category,
                          COALESCE(g.otus,0) otus, COALESCE(g.genera,0) genera
                   FROM sv_family f
                   LEFT JOIN (SELECT family, SUM(otus) otus, COUNT(*) genera
                              FROM sv_genus_merged GROUP BY family) g
                     ON g.family = f.family
                   WHERE f.category != ''
                   ORDER BY f.v4_contigs DESC, f.family""")
        genera = []
        if fam:
            genera = rows("SELECT * FROM sv_genus_merged WHERE family=? ORDER BY otus DESC", [fam])

        tree = []
        for f in fams:
            sel = " sel" if f["family"] == fam else ""
            tree.append('<a class="trow%s" href="?family=%s">%s'
                    '<span class="tc">%s 属 / %s OTU</span></a>'
                        % (sel, esc(f["family"]), esc(f["family"]),
                           fmt(f["genera"]), fmt(f["otus"])))
            if f["family"] == fam:
                tree.append('<div class="tkids">')
                for g in genera:
                    gsel = " sel" if g["genus"] == gen else ""
                    tree.append('<a class="trow lv2%s" href="?family=%s&genus=%s">%s'
                            '<span class="tc">%s</span></a>'
                                % (gsel, esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["otus"])))
                tree.append("</div>")

        body = ['<div class="page-split"><aside class="side-pane"><div class="card tree-card">'
            '<h2>植物病毒科 · 属</h2><div class="ttree">', "".join(tree), "</div>",
                '<div class="tree-note">点击科展开属；点击属查看 OTU 明细。</div></div></aside>',
                '<div class="page-main">']

        if gen:
            g = one("SELECT * FROM sv_genus_merged WHERE genus=? AND family=?", [gen, fam])
            otus = rows("SELECT otu, best_len, best_depth, n_contigs, n_runs, host_labels, "
                    "genus_merged_n FROM sv_otu WHERE genus_merged=? AND consensus_family=? "
                    "ORDER BY best_len DESC LIMIT 200", [gen, fam])
            body.append('<div class="grid g4" style="margin-bottom:14px">')
            body.append('<div class="stat"><div class="k">属</div><div class="v">%s</div>'
                    '<div class="s">%s</div></div>' % (esc(gen), esc(fam)))
            body.append('<div class="stat"><div class="k">OTU</div><div class="v">%s</div>'
                    '<div class="s">≥2 工具 %s</div></div>'
                        % (fmt((g or {}).get("otus") or 0), fmt((g or {}).get("n_multi") or 0)))
            body.append('<div class="stat"><div class="k">Contig</div><div class="v">%s</div>'
                    '<div class="s">run %s</div></div>'
                        % (fmt((g or {}).get("contigs") or 0), fmt((g or {}).get("runs") or 0)))
            body.append('<div class="stat"><div class="k">最长 contig</div><div class="v">%s</div>'
                    '<div class="s">平均 %s bp</div></div>'
                        % (fmt((g or {}).get("max_len") or 0), fmt((g or {}).get("avg_len") or 0)))
            body.append("</div>")
            body.append('<div class="card"><h2>%s · OTU <span class="n">%s 个</span></h2>'
                        % (esc(gen), fmt(len(otus))))
            body.append('<div class="scroll"><table><thead><tr><th>OTU</th><th class="num">长度</th>'
                    '<th class="num">深度</th><th class="num">contigs</th><th class="num">runs</th>'
                    '<th>宿主</th><th class="num">工具数</th><th>序列</th></tr></thead><tbody>')
            for o in otus:
                body.append('<tr><td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td><td class="ext">%s</td>'
                        '<td class="num">%s</td>'
                        '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                            % (fmt(o["otu"]), fmt(o["best_len"]), esc(o["best_depth"]),
                               fmt(o["n_contigs"]), fmt(o["n_runs"]), esc(o["host_labels"]),
                               fmt(o["genus_merged_n"]), fmt(o["otu"])))
            body.append("</tbody></table></div></div>")
        elif fam:
            body.append('<div class="card"><h2>%s · 属 <span class="n">%s 个</span></h2>'
                        % (esc(fam), fmt(len(genera))))
            body.append('<table><thead><tr><th>属</th><th class="num">OTU</th>'
                    '<th class="num">≥2 工具</th><th class="num">contigs</th>'
                    '<th class="num">runs</th><th class="num">最长</th></tr></thead><tbody>')
            for g in genera:
                body.append('<tr><td><a class="dl" href="?family=%s&genus=%s"><i>%s</i></a></td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td></tr>'
                            % (esc(fam), esc(g["genus"]), esc(g["genus"]), fmt(g["otus"]),
                               fmt(g["n_multi"]), fmt(g["contigs"]), fmt(g["runs"]),
                               fmt(g["max_len"])))
            body.append("</tbody></table></div>")
        else:
            body.append('<div class="card"><h2>选择左侧的科开始</h2>'
                    '<div class="note">左侧为 42 个植物病毒科的属级注释汇总'
                    '（三工具合并、VMR 一致口径）。选择科后展示属列表，选择属后展示 OTU 与代表序列。</div></div>')
        body.append("</div></div>")

        extra = """<style>
.page-split{display:grid;grid-template-columns:340px minmax(0,1fr);gap:16px;align-items:start}
.side-pane{position:sticky;top:12px;max-height:calc(100vh - 30px)}
.tree-card{padding:14px}
.ttree{max-height:calc(100vh - 190px);overflow:auto;font-size:13px;line-height:1.5}
.trow{display:flex;gap:6px;padding:5px 8px;border-radius:6px;color:#12324a;text-decoration:none}
.trow:hover{background:#eef5fa}
.trow.sel{background:#e3f0fa;font-weight:600}
.trow .tc{margin-left:auto;color:#7b8c9c;font-size:10.5px}
.trow.lv2{padding-left:22px}
.tkids{border-left:1px dotted #d3e2ee;margin-left:10px;padding-left:3px}
.tree-note{font-size:11px;color:#7b8c9c;margin-top:8px}
@media(max-width:1000px){.page-split{grid-template-columns:1fr}}
</style>"""
        return render("科 · 属", "42 个植物病毒科 → 属 → OTU（左侧树导航）",
                      "/serratus/taxonomy", "".join(body), extra)


    @app.route("/serratus/samples")
    def samples_page():
        """样本列表：每个 run 的 contig / OTU / 候选计数。"""
        q = (request.args.get("q") or "").strip()
        fam = (request.args.get("family") or "").strip()
        page = max(1, request.args.get("page", 1, type=int))
        w, p = [], []
        if q:
            w.append("(s.acc LIKE ? OR s.organism LIKE ? OR s.country LIKE ?)")
            p.extend(["%" + q + "%"] * 3)
        if fam:
            w.append("EXISTS (SELECT 1 FROM candidates c WHERE c.run_id=s.acc AND c.family=?)")
            p.append(fam)
        where = (" WHERE " + " AND ".join(w)) if w else ""
        total = one("SELECT COUNT(*) c FROM sv_sample s" + where, p)["c"]
        data = rows("SELECT s.* FROM sv_sample s" + where +
                    " ORDER BY s.contigs DESC LIMIT ? OFFSET ?",
                    p + [PER_PAGE, (page - 1) * PER_PAGE])
        fams = [r["family"] for r in rows("SELECT DISTINCT family FROM candidates ORDER BY 1")]
        qs = "q=%s&family=%s" % (esc(q), esc(fam))

        body = ['<div class="card"><h2>样本 <span class="n">%s 个</span></h2>' % fmt(total)]
        body.append('<form class="f"><select name="family"><option value="">全部科</option>')
        for f in fams:
            body.append('<option%s>%s</option>' % (' selected' if f == fam else "", esc(f)))
        body.append('</select><input name="q" placeholder="Run / 物种 / 国家" value="%s">' % esc(q))
        body.append('<button>筛选</button></form>')
        body.append('<div class="scroll"><table><thead><tr><th>Run</th><th>物种</th><th>国家</th>'
                '<th>日期</th><th class="num">contigs</th><th class="num">OTU</th>'
                '<th class="num">候选</th><th>Logan</th></tr></thead><tbody>')
        for r in data:
            a = esc(r["acc"])
            body.append('<tr><td class="mono"><a class="dl" href="/serratus/sample/%s">%s</a></td>'
                    '<td><i>%s</i></td><td>%s</td><td class="ext">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td>%s</td></tr>'
                        % (a, a, esc(r["organism"]), esc(r["country"]),
                           esc((r["sdate"] or "")[:10]), fmt(r["contigs"]), fmt(r["otus"]),
                           fmt(r["cands"]),
                           '<span class="tag tRNA">有</span>' if r["logan"]
                           else '<span class="tag tNo">无</span>'))
        body.append("</tbody></table></div>")
        body.append(page_links(qs, page, total))
        body.append('<div class="note">样本 = 门3 明确植物样本的 run。点击 Run 进入详情：'
                '候选命中、contig 清单与 OTU（原 OTU / Contig 两页已并入）。</div></div>')
        return render("样本", "门3 植物样本 run · contig / OTU / 候选汇总",
                      "/serratus/samples", "".join(body))


    @app.route("/serratus/sample/<acc>")
    def sample_detail(acc):
        s0 = one("SELECT * FROM sv_sample WHERE acc=?", [acc])
        cands = rows("SELECT family, window, identity, score, n_reads, depth, host_label "
                 "FROM candidates WHERE run_id=? ORDER BY score DESC LIMIT 200", [acc])
        contigs = rows("SELECT p.contig, p.length, p.depth, p.family, p.gclass, "
                   "(SELECT s.otu FROM sv_otu_seq s WHERE s.contig=p.contig) otu "
                   "FROM sv_plant_contig p WHERE p.run=? ORDER BY p.length DESC LIMIT 300", [acc])
        otus = rows("SELECT otu, consensus_family, genus_merged, best_len, n_contigs, n_runs "
                "FROM sv_otu WHERE best_run=? ORDER BY best_len DESC", [acc])
        if not s0 and not cands and not contigs:
            return render("样本详情", "未找到该样本", "/serratus/samples",
                          '<div class="card"><h2>未找到 %s</h2>'
                      '<p>该 run 不在门3 植物样本或候选库中。</p></div>' % esc(acc))

        body = ['<div class="grid g4" style="margin-bottom:14px">']
        body.append('<div class="stat"><div class="k">Run</div>'
                '<div class="v" style="font-size:17px">%s</div>'
                '<div class="s">%s · %s</div></div>'
                    % (esc(acc), esc((s0 or {}).get("organism") or "—"),
                       esc((s0 or {}).get("country") or "—")))
        body.append('<div class="stat"><div class="k">Contig</div><div class="v">%s</div>'
                '<div class="s">门3 植物样本</div></div>' % fmt(len(contigs)))
        body.append('<div class="stat"><div class="k">OTU（代表 run）</div><div class="v">%s</div>'
                '<div class="s">聚类代表为本 run</div></div>' % fmt(len(otus)))
        body.append('<div class="stat"><div class="k">Logan</div><div class="v">%s</div>'
                '<div class="s">候选命中 %s 条</div></div>'
                    % ("有" if (s0 or {}).get("logan") else "无", fmt(len(cands))))
        body.append("</div>")

        body.append('<div class="card"><h2>候选命中 <span class="n">科 × 窗口</span></h2>')
        if cands:
            body.append('<div class="scroll"><table><thead><tr><th>科</th><th>窗口</th>'
                    '<th class="num">identity</th><th class="num">score</th>'
                    '<th class="num">reads</th><th class="num">depth</th><th>宿主类</th>'
                    '</tr></thead><tbody>')
            for c in cands:
                body.append('<tr><td>%s</td><td>%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td class="num">%s</td>'
                        '<td class="num">%s</td><td>%s</td></tr>'
                            % (esc(c["family"]), esc(c["window"]), esc(c["identity"]),
                               esc(c["score"]), fmt(c["n_reads"]), esc(c["depth"]),
                               esc(c["host_label"])))
            body.append("</tbody></table></div>")
        else:
            body.append('<div class="note">该 run 无候选命中。</div>')
        body.append("</div>")

        body.append('<div class="card"><h2>Contig <span class="n">%s 条</span></h2>'
                    % fmt(len(contigs)))
        body.append('<div class="scroll"><table><thead><tr><th>Contig</th><th class="num">长度</th>'
                '<th class="num">深度</th><th>科</th><th>gclass</th><th class="num">OTU</th>'
                '<th>序列</th></tr></thead><tbody>')
        for c in contigs:
            body.append('<tr><td class="mono">%s</td><td class="num">%s</td><td class="num">%s</td>'
                    '<td>%s</td><td>%s</td><td class="num">%s</td><td>%s</td></tr>'
                        % (esc(c["contig"]), fmt(c["length"]), esc(c["depth"]), esc(c["family"]),
                           esc(c["gclass"]), fmt(c["otu"] or ""),
                           ('<a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a>' % fmt(c["otu"]))
                           if c["otu"] else "—"))
        body.append("</tbody></table></div>")
        body.append('<div class="note">Contig 来自门3 植物样本层；'
                '若该 contig 是某个 OTU 的代表序列，可直接下载 FASTA。</div></div>')

        body.append('<div class="card"><h2>OTU <span class="n">代表 run 为本样本</span></h2>')
        if otus:
            body.append('<div class="scroll"><table><thead><tr><th>OTU</th><th>科</th><th>属</th>'
                    '<th class="num">长度</th><th class="num">contigs</th>'
                    '<th class="num">runs</th><th>序列</th></tr></thead><tbody>')
            for o in otus:
                body.append('<tr><td class="num">%s</td><td>%s</td><td><i>%s</i></td>'
                        '<td class="num">%s</td><td class="num">%s</td><td class="num">%s</td>'
                        '<td><a class="dl" href="/serratus/api/otu_seq/%s">FASTA</a></td></tr>'
                            % (fmt(o["otu"]), esc(o["consensus_family"]),
                               esc(o["genus_merged"] or "—"), fmt(o["best_len"]),
                               fmt(o["n_contigs"]), fmt(o["n_runs"]), fmt(o["otu"])))
            body.append("</tbody></table></div>")
        else:
            body.append('<div class="note">本样本不是任何 OTU 的代表 run；'
                    '其 contig 仍可在上方清单查看。</div>')
        body.append("</div>")
        return render("样本 " + acc, "候选命中 · contig · OTU", "/serratus/samples", "".join(body))


