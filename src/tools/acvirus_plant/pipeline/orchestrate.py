#!/usr/bin/env python3
"""植物病毒分类/新病毒识别流水线编排器。

按阶段执行，带产物检查、日志、状态记录；重活（建库、全量比对）默认跳过，需显式指定。

用法：
  python src/tools/acvirus_plant/pipeline/orchestrate.py --list
  python src/tools/acvirus_plant/pipeline/orchestrate.py --profile thresholds        # 网络/阈值/评估/校准
  python src/tools/acvirus_plant/pipeline/orchestrate.py --profile models            # HMM/多聚蛋白
  python src/tools/acvirus_plant/pipeline/orchestrate.py --stage evaluate --force    # 单阶段强制重跑
  python src/tools/acvirus_plant/pipeline/orchestrate.py --from species_cutoffs      # 从某阶段往后
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
AP = os.path.join(ROOT, "data/analysis", "acvirus_plant")
MOD = os.path.join(ROOT, "src/tools/acvirus_plant")
DB = os.path.join(AP, "db")
PY = sys.executable

ENV = dict(os.environ)
ENV["PATH"] = "D:/tmp/tools/diamond;D:/tmp/tools/seqkit;" + ENV.get("PATH", "")
ENV["ACVIRUS_PRODIGAL_SHIM"] = "D:/tmp/acvirus_db/prodigal_shim.py"

# id, 描述, 命令, 产物, 是否重活, 输入依赖
STAGES = [
    ("prepare_db", "生成 ACVirus custom 库输入（taxa/fna）",
     [PY, os.path.join(MOD, "prepare_plant_db.py"), "--outdir", "D:/tmp/acvirus_db"],
     ["D:/tmp/acvirus_db/taxa.txt", "D:/tmp/acvirus_db/all_virus.fna"], False, []),
    ("acvirus_db", "ACVirus 建库（约 24 分钟）",
     [PY, "-u", os.path.join(MOD, "upstream", "cli.py"), "create_db",
      "--dbtaxa", "D:/tmp/acvirus_db/taxa.txt", "--dbfna", "D:/tmp/acvirus_db/all_virus.fna",
      "--dbpath", "D:/tmp/acvirus_db/db", "-t", "16"],
     ["D:/tmp/acvirus_db/db/database_network.tsv", "D:/tmp/acvirus_db/db/taxon_min_coverage.csv"],
     True, ["prepare_db"]),
    ("allvsall", "参考蛋白全量比对（BLASTP/DIAMOND，约 40 分钟）",
     [PY, "-u", "-c", "print('请手动运行 all-vs-all，产物 D:/tmp/acvirus_plant/allvsall.tsv')"],
     ["D:/tmp/acvirus_plant/allvsall.tsv"], True, []),
    ("network", "基因组网络 + 类群覆盖度阈值",
     [PY, os.path.join(AP, "build_network.py"), "--hits", "D:/tmp/acvirus_plant/allvsall.tsv"],
     [os.path.join(DB, "database_network.tsv"), os.path.join(DB, "taxon_min_coverage.csv")],
     False, ["allvsall"]),
    ("multi_metric", "科/属/种多指标切点",
     [PY, os.path.join(AP, "derive_multi_metric_cutoffs.py"), "--hits", "D:/tmp/acvirus_plant/allvsall.tsv"],
     [os.path.join(DB, "multi_metric_cutoffs.tsv")], False, ["allvsall"]),
    ("species_cutoffs", "196 属种界（含补株版优先）",
     [PY, os.path.join(AP, "derive_species_cutoffs.py"), "--hits", "D:/tmp/acvirus_plant/allvsall.tsv"],
     [os.path.join(DB, "species_cutoffs.tsv")], False, ["allvsall"]),
    ("label_quality", "近重复 + ICTV 标签质量审计（约 15 分钟）",
     [PY, os.path.join(AP, "build_label_quality.py")],
     [os.path.join(DB, "label_quality", "label_fix_proposal.tsv")], True, ["allvsall"]),
    ("apply_fixes", "应用 AUTO 标签修复（生成 *_fixed 副本）",
     [PY, os.path.join(AP, "apply_label_fixes.py")],
     [os.path.join(DB, "label_quality", "taxa_genome_fixed.tsv")], False, ["label_quality"]),
    ("evaluate", "5 折按种留出（有真值口径）",
     [PY, os.path.join(AP, "evaluate.py"), "--hits", "D:/tmp/acvirus_plant/allvsall.tsv", "--folds", "5"],
     [os.path.join(DB, "eval_calls.tsv")], False, ["allvsall"]),
    ("calibrate", "identity isotonic 校准",
     [PY, os.path.join(AP, "confidence_v2.py")],
     [os.path.join(DB, "confidence_v2_model.json")], False, ["evaluate"]),
    ("genus_hmm", "属特异 motif HMM（90 属）",
     [PY, os.path.join(AP, "build_taxon_motifs.py")],
     [os.path.join(DB, "taxon_hmm_cutoffs.tsv")], False, []),
    ("species_hmm", "种级 HMM 试点（16 属/28 种）",
     [PY, os.path.join(AP, "build_species_motifs.py")],
     [os.path.join(DB, "species_hmm_cutoffs.tsv")], False, []),
    ("mature_hmm", "成熟蛋白 HMM（60 组）",
     [PY, os.path.join(AP, "build_mature_motifs.py")],
     [os.path.join(DB, "mature_hmm_cutoffs.tsv")], False, ["polyprotein"]),
    ("polyprotein", "多聚蛋白切分",
     [PY, os.path.join(AP, "split_polyprotein.py")],
     [os.path.join(DB, "polyprotein_segments.tsv")], False, []),
    ("hmm_scores", "全基因组 × 90 HMM 打分",
     [PY, os.path.join(AP, "score_genomes_hmm.py")],
     [os.path.join(DB, "hmm_genome_scores_all.tsv")], False, ["genus_hmm"]),
    ("identify", "新病毒识别（回填/新种/新属）",
     [PY, os.path.join(AP, "identify.py"), "--unassigned",
      "--hits", os.path.join(DB, "novelty_hits.tsv"),
      "--self-hits", "D:/tmp/acvirus_plant/novelty_self.tsv"],
     [os.path.join(DB, "novelty_result.tsv"), os.path.join(DB, "novelty_report.md")], False, []),
    ("merge_tables", "三层分界表合并",
     [PY, os.path.join(AP, "merge_multi_level_cutoffs.py")],
     [os.path.join(DB, "multi_level_cutoffs.tsv")], False, []),
    ("benchmark", "固定 benchmark（a/b/c，约 6 分钟）",
     [PY, os.path.join(AP, "benchmark.py"), "--conditions", "a,b,c"],
     [os.path.join(DB, "benchmark_results.tsv")], True, ["allvsall", "evaluate"]),
    ("arbitrate", "冲突仲裁单元测试（50 条）",
     [PY, os.path.join(AP, "arbitrate.py")],
     [os.path.join(DB, "arbitration_test.tsv")], False, []),
    ("resolve", "冲突解决器评估（200 条）",
     [PY, os.path.join(AP, "resolve_conflicts.py")],
     [os.path.join(DB, "conflict_resolution.tsv")], False, ["hmm_scores", "combine_eval"]),
    ("combine_eval", "互补后性能复算（200 条）",
     [PY, os.path.join(AP, "combine_eval.py")],
     [os.path.join(DB, "combine_eval.tsv")], False, []),
]

PROFILES = {
    "thresholds": ["network", "multi_metric", "species_cutoffs", "evaluate", "calibrate"],
    "labels": ["label_quality", "apply_fixes"],
    "models": ["genus_hmm", "species_hmm", "polyprotein", "mature_hmm", "hmm_scores"],
    "novelty": ["identify", "merge_tables"],
    "eval": ["evaluate", "calibrate", "benchmark", "arbitrate", "combine_eval", "resolve"],
    "full": [s[0] for s in STAGES if not s[4]],
}


def status_path():
    return os.path.join(ROOT, "pipeline", "status.json")


def load_status():
    p = status_path()
    if os.path.isfile(p):
        return json.load(open(p, encoding="utf-8"))
    return {}


def save_status(st):
    os.makedirs(os.path.dirname(status_path()), exist_ok=True)
    json.dump(st, open(status_path(), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def outputs_ok(stage):
    return all(os.path.exists(p) for p in stage[3])


def run_stage(stage, force=False, dry=False):
    sid, desc, cmd, outs, heavy, deps = stage
    if not force and outputs_ok(stage):
        print(f"[skip] {sid}: outputs exist")
        return True
    if dry:
        print(f"[dry] {sid}: {' '.join(cmd)}")
        return True
    os.makedirs(os.path.join(ROOT, "pipeline", "logs"), exist_ok=True)
    log = os.path.join(ROOT, "pipeline", "logs", f"{sid}.log")
    t0 = time.time()
    print(f"[run ] {sid}: {desc}")
    with open(log, "w", encoding="utf-8") as fh:
        fh.write(" ".join(cmd) + "\n\n")
        fh.flush()
        rc = subprocess.run(cmd, cwd=ROOT, env=ENV, stdout=fh, stderr=subprocess.STDOUT).returncode
    ok = rc == 0 and outputs_ok(stage)
    st = load_status()
    st[sid] = {"ok": ok, "rc": rc, "seconds": round(time.time() - t0, 1),
               "time": time.strftime("%Y-%m-%d %H:%M:%S"), "log": log}
    save_status(st)
    print(f"[{' ok ' if ok else 'fail'}] {sid}  {time.time() - t0:.0f}s  log={log}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--stage", action="append", default=[])
    ap.add_argument("--profile")
    ap.add_argument("--from", dest="from_stage")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    order = [s[0] for s in STAGES]
    by_id = {s[0]: s for s in STAGES}

    if args.list:
        st = load_status()
        for s in STAGES:
            mark = "heavy" if s[4] else "     "
            stat = st.get(s[0], {}).get("ok")
            print(f"{s[0]:<16} {mark}  {s[1]:<38} outputs={len(s[3])} "
                  f"status={'ok' if stat else ('fail' if stat is False else '-')}")
        return

    if args.stage:
        chosen = args.stage
    elif args.profile:
        chosen = PROFILES[args.profile]
    elif args.from_stage:
        chosen = order[order.index(args.from_stage):]
    else:
        chosen = PROFILES["thresholds"]

    for sid in chosen:
        if sid not in by_id:
            sys.exit(f"unknown stage: {sid}")
        for dep in by_id[sid][5]:
            if dep not in chosen and not outputs_ok(by_id[dep]):
                print(f"[warn] {sid} depends on {dep}, which has no outputs")

    ok = True
    for sid in chosen:
        ok = run_stage(by_id[sid], force=args.force, dry=args.dry_run) and ok
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
