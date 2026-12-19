#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_r2_completeness.py — R2 完整度双向矫正规则回归

覆盖：
  1. partial + 标题 complete sequence            → complete
  2. partial + 标题 nearly complete               → 保持 partial
  3. complete + 标题 nearly complete              → partial
  4. complete + 基因级 CDS_Fragment (非 NC_)      → ""（片段）
  5. complete + NC_ 基因级标题                     → 保持 complete（RefSeq 护栏）
  6. complete + 无节段标签 + 长度远低于组中位数    → 不改，只进 review（多组分误伤护栏）
  7. complete + 有节段标签 + 长度远低于组中位数    → partial
  8. 基因级标题升级必须长度匹配                     → 900/5000 不升，4900/5000 升
  9. 连续两次运行 → 第二次零改动（幂等）

运行：python tests/test_r2_completeness.py -v
"""
import importlib.util
import os
import unittest

import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
R2_PATH = os.path.join(MOD, "R2_repair_completeness.py")


def load_r2():
    spec = importlib.util.spec_from_file_location("r2_under_test", R2_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def row(acc, taxid, title, status, length, cat="NonSegmented_Complete", seg=""):
    return {
        "Accession": acc,
        "Taxid": taxid,
        "Species_ICTV": "Test virus " + taxid,
        "Segment_std": seg,
        "Category": cat,
        "Length": str(length),
        "GenBank_Title": title,
        "Nuc_Completeness": status,
    }


def build_df():
    rows = [
        # 1. 标题 complete sequence，字段 partial → 升
        row("A1", "T1", "Alpha virus genomic RNA, complete sequence", "partial", 8000),
        # 2. 标题 nearly complete，字段 partial → 保持
        row("A2", "T2", "Beta virus genomic RNA, nearly complete sequence", "partial", 8000),
        # 3. 标题 nearly complete，字段 complete → 降
        row("A3", "T3", "Gamma virus genomic RNA, nearly complete genome", "complete", 8000),
        # 4. 基因级 CDS fragment，字段 complete，非 NC_ → ""
        row("A4", "T4", "Delta virus coat protein gene, complete cds", "complete", 900,
            cat="NonSegmented_CDS_Fragment"),
        # 5. 同样的基因级标题，但是 RefSeq NC_ → 保持 complete
        row("NC_000001.1", "T5", "Epsilon virus coat protein gene, complete cds", "complete", 900,
            cat="NonSegmented_CDS_Fragment"),
        # 6. 无节段标签 + 长度 500 vs 组中位数 5000 → 只进 review
        row("A6", "T6", "Zeta virus complete genome", "complete", 500),
        row("S6a", "T6", "Zeta virus isolate a complete genome", "complete", 5000),
        row("S6b", "T6", "Zeta virus isolate b complete genome", "complete", 5000),
        row("S6c", "T6", "Zeta virus isolate c complete genome", "complete", 5000),
        # 7. 有节段标签 + 长度 500 vs 组中位数 5000 → 降
        row("A7", "T7", "Eta virus segment RNA1, complete sequence", "complete", 500, seg="RNA1"),
        row("S7a", "T7", "Eta virus isolate a segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
        row("S7b", "T7", "Eta virus isolate b segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
        row("S7c", "T7", "Eta virus isolate c segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
        # 8a. 基因级标题，长度 900 vs 基因组中位数 5000 → 保持 partial
        row("A8", "T8", "Theta virus Rep gene, complete sequence", "partial", 900, seg="RNA1"),
        # 8b. 基因级标题，长度 4900 vs 5000 → 升 complete
        row("A9", "T8", "Theta virus isolate b Rep gene, complete sequence", "partial", 4900, seg="RNA1"),
        row("G8a", "T8", "Theta virus segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
        row("G8b", "T8", "Theta virus isolate b segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
        row("G8c", "T8", "Theta virus isolate c segment RNA1, complete sequence", "complete", 5000, seg="RNA1"),
    ]
    return pl.DataFrame(rows)


class R2CompletenessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_r2()
        cls.df = build_df()
        cls.work, cls.stats = cls.m.compute_repair(cls.df)
        cls.final = {
            r["Accession"]: r["_final"]
            for r in cls.work.select(["Accession", "_final"]).iter_rows(named=True)
        }
        cls.review = {
            r["Accession"]: r["_review"]
            for r in cls.work.select(["Accession", "_review"]).iter_rows(named=True)
        }

    def test_promote_partial_complete_title(self):
        self.assertEqual(self.final["A1"], "complete")

    def test_keep_partial_nearly_title(self):
        self.assertEqual(self.final["A2"], "partial")

    def test_demote_complete_nearly_title(self):
        self.assertEqual(self.final["A3"], "partial")

    def test_demote_gene_level_non_refseq(self):
        self.assertEqual(self.final["A4"], "")

    def test_refseq_gene_level_guard(self):
        self.assertEqual(self.final["NC_000001.1"], "complete")

    def test_unlabeled_length_outlier_review_only(self):
        self.assertEqual(self.final["A6"], "complete")
        self.assertTrue(self.review["A6"])

    def test_labeled_length_outlier_demoted(self):
        self.assertEqual(self.final["A7"], "partial")

    def test_gene_only_promotion_requires_length_match(self):
        self.assertEqual(self.final["A8"], "partial")
        self.assertEqual(self.final["A9"], "complete")

    def test_idempotent(self):
        df2 = self.df.with_columns(
            pl.Series("Nuc_Completeness", [self.final[a] for a in self.df["Accession"].to_list()])
        )
        _, stats2 = self.m.compute_repair(df2)
        self.assertEqual(stats2["changed"], 0)

    def test_keep_nearly_only_affects_demotion(self):
        # keep_nearly 只保留 complete+nearly 不降级；partial+nearly 仍不得升级
        work, _ = self.m.compute_repair(build_df(), keep_nearly=True)
        final = {
            r["Accession"]: r["_final"]
            for r in work.select(["Accession", "_final"]).iter_rows(named=True)
        }
        self.assertEqual(final["A2"], "partial")   # nearly + partial 不升级
        self.assertEqual(final["A3"], "complete")  # nearly + complete 不降级

    def test_demote_unlabeled_opt_in(self):
        # 默认护栏下 A6 只进 review；显式放宽后按长度降级
        work, _ = self.m.compute_repair(build_df(), demote_unlabeled=True)
        final = {
            r["Accession"]: r["_final"]
            for r in work.select(["Accession", "_final"]).iter_rows(named=True)
        }
        self.assertEqual(final["A6"], "partial")

    def test_exclusions_lock_status(self):
        # BLAST/人工复核结论优先：force_partial 阻止升级，force_complete 阻止降级
        work, stats = self.m.compute_repair(
            build_df(), exclusions={"A1": "force_partial", "A3": "force_complete"}
        )
        final = {
            r["Accession"]: r["_final"]
            for r in work.select(["Accession", "_final"]).iter_rows(named=True)
        }
        self.assertEqual(final["A1"], "partial")    # 标题 complete，但被锁定 partial
        self.assertEqual(final["A3"], "complete")   # 标题 nearly，但被锁定 complete
        self.assertGreaterEqual(stats["force_partial"], 1)
        self.assertGreaterEqual(stats["force_complete"], 1)

    def test_old_column_inserted_after_nuc(self):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".tsv")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write("Accession\tNuc_Completeness\tCategory\n")
                fh.write("X1\tpartial\tNonSegmented_Complete\n")
                fh.write("X2\tcomplete\tNonSegmented_Complete\n")
            self.m.write_line_preserving(
                path,
                ["complete", "partial"],
                extra={"Nuc_Completeness_Old": ["partial", "complete"]},
            )
            with open(path, encoding="utf-8", newline="") as fh:
                lines = fh.read().splitlines()
            self.assertEqual(
                lines[0], "Accession\tNuc_Completeness\tNuc_Completeness_Old\tCategory"
            )
            self.assertEqual(lines[1], "X1\tcomplete\tpartial\tNonSegmented_Complete")
            self.assertEqual(lines[2], "X2\tpartial\tcomplete\tNonSegmented_Complete")
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
