from __future__ import annotations

from Bio import Entrez
from collections import defaultdict
from openpyxl import load_workbook
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime
import argparse
import csv
import gc
import hashlib
import json
import os
import pandas as pd
import re
import shlex
import shutil
import subprocess
import sys
import time
from statistics import median
from typing import Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence, Set, Tuple
try:  # graph-tool 在 Windows 上不可用；只有 draw 命令需要它
    import graph_tool.all as gt
except Exception:  # pragma: no cover
    gt = None
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.colors import rgb2hex
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
from distinctipy import distinctipy
import colorsys
from matplotlib import patches
from matplotlib.colors import LinearSegmentedColormap, Normalize
from Bio import SeqIO
import math
import networkx as nx
import igraph as ig
import leidenalg
from collections import Counter

def check_folder(file_name):
    folder = Path(file_name).expanduser()
    resolved = folder.resolve()
    if resolved == Path(resolved.anchor) or resolved == Path.cwd().resolve():
        raise ValueError(f"Refusing to clean unsafe output directory: {resolved}")
    if folder.exists() and not folder.is_dir():
        raise NotADirectoryError(f"Output path is not a directory: {folder}")
    if folder.exists():
        print("folder {0} exist... cleaning dictionary".format(folder))
        shutil.rmtree(folder)
        print("Dictionary cleaned")
    folder.mkdir(parents=True, exist_ok=True)

def run_diamond(contigs_path: str, data_path: str, out: str, threads: int = 32):
    db_path = Path(data_path)
    out_path = Path(out)
    out_path.mkdir(parents=True, exist_ok=True)
    diamond = find_executable(["diamond"])
    dmnd_db = db_path / "database.dmnd"

    if not dmnd_db.exists():
        run_command(
            [
                diamond,
                "makedb",
                "--in",
                str(db_path / "all_virus.faa"),
                "-d",
                str(dmnd_db),
                "--threads",
                str(max(1, int(threads))),
            ],
            "DIAMOND database construction",
            log_path=out_path / COMMAND_LOG_NAME,
        )

    run_command(
        [
            diamond,
            "blastp",
            "-d",
            str(dmnd_db),
            "-q",
            str(contigs_path),
            "--outfmt",
            "6",
            "qseqid",
            "sseqid",
            "qlen",
            "qstart",
            "qend",
            "mismatch",
            "pident",
            "-o",
            str(out_path / "diamond_result.tsv"),
            "--evalue",
            DIAMOND_EVALUE,
            "--threads",
            str(max(1, int(threads))),
        ],
        "DIAMOND protein alignment",
        log_path=out_path / COMMAND_LOG_NAME,
    )

def run_self_diamond(contigs_path: str, output_dir: str, threads: int = 32):
    contigs_path = Path(contigs_path)
    output_dir = Path(output_dir)
    faa_path = output_dir / "contigs.faa"
    dmnd_db = output_dir / "sample.dmnd"
    out_file = output_dir / "sample_self.tsv"

    if not nonempty_file(faa_path):
        run_prodigal(contigs_path, faa_path)

    diamond = find_executable(["diamond"])
    run_command(
        [
            diamond,
            "makedb",
            "--in",
            str(faa_path),
            "-d",
            str(dmnd_db),
            "--threads",
            str(max(1, int(threads))),
        ],
        "DIAMOND self-database construction",
        log_path=output_dir / COMMAND_LOG_NAME,
    )

    run_command(
        [
            diamond,
            "blastp",
            "-q",
            str(faa_path),
            "-d",
            str(dmnd_db),
            "--outfmt",
            "6",
            "qseqid",
            "sseqid",
            "qlen",
            "qstart",
            "qend",
            "mismatch",
            "pident",
            "-o",
            str(out_file),
            "--evalue",
            DIAMOND_EVALUE,
            "--threads",
            str(max(1, int(threads))),
        ],
        "DIAMOND self-alignment",
        log_path=output_dir / COMMAND_LOG_NAME,
    )

    length_file = output_dir / "contigs_Length.txt"
    if not length_file.exists():
        raise FileNotFoundError(
            f"ORF length file required for Test-Test coverage: {length_file}"
        )

    predeal_file = output_dir / "sample_self_pre_deal.tsv"
    result_file = output_dir / "sample_self_result_pre.txt"
    network_file = output_dir / "network_self.tsv"

    predeal(str(out_file), str(predeal_file), str(length_file))
    assembly(predeal_file, result_file, network_output_path=network_file)

def predeal(input_file, output_file, orf_length_file):
    contig_lengths = defaultdict(int)
    with open(orf_length_file, 'r') as f:
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) < 2:
                continue
            orf_id = parts[0].split()[0]
            try:
                orf_len = int(parts[1])
            except ValueError:
                continue
            contig_id = re.sub(r'_\d+$', '', orf_id)
            contig_lengths[contig_id] += orf_len

    def parse_row_fields(row):
        raw_q = row[0].strip().split()[0]
        raw_s = row[1].strip().split()[0]
        query = re.sub(r'_\d+$', '', raw_q)
        subject = raw_s
        return query, subject

    def alignment_len(row):
        try:
            return abs(int(row[4]) - int(row[3])) + 1
        except Exception:
            return -1

    def is_better(new_row, old_row):
        try:
            new_p = float(new_row[6])
        except Exception:
            new_p = -1.0
        try:
            old_p = float(old_row[6])
        except Exception:
            old_p = -1.0

        if new_p != old_p:
            return new_p > old_p

        new_aln = alignment_len(new_row)
        old_aln = alignment_len(old_row)
        if new_aln != old_aln:
            return new_aln > old_aln

        try:
            new_mm = int(new_row[5])
        except Exception:
            new_mm = 10**9
        try:
            old_mm = int(old_row[5])
        except Exception:
            old_mm = 10**9
        return new_mm < old_mm

    best_hits = defaultdict(list)

    with open(input_file, 'r') as f:
        reader = csv.reader(f, delimiter='\t')
        for row in reader:
            if len(row) < 7:
                continue

            query, subject = parse_row_fields(row)
            key = (query, subject)

            if not best_hits[key] or is_better(row, best_hits[key]):
                kept = list(row)
                kept[0] = query
                contig_len_val = contig_lengths.get(query, "NA")
                while len(kept) < 3:
                    kept.append('')
                kept[2] = str(contig_len_val)
                best_hits[key] = kept

    sorted_results = sorted(best_hits.values(), key=lambda x: (x[0], x[1]))
    with open(output_file, 'w', newline='') as f:
        writer = csv.writer(f, delimiter='\t')
        writer.writerows(sorted_results)

def parse_contig(name):
    return re.split(r'_\d+$', name)[0]

def process_contig_group(contig_data, nucl_id):
    results = []
    contigs = defaultdict(list)

    for (contig, start, end, mm, seq_len) in contig_data:
        contigs[contig].append((start, end, mm))

    seq_length = contig_data[0][4]
    for contig, regions in contigs.items():
        total_effective = 0
        for start, end, mm in regions:
            start, end = sorted([start, end])
            start = max(1, min(start, seq_length))
            end = max(1, min(end, seq_length))

            region_length = end - start + 1
            effective = max(region_length - mm, 0)
            total_effective += effective

        coverage_pct = (total_effective / seq_length) * 100
        results.append((contig, coverage_pct))

    if not results:
        return None, []

    high_coverage = [x for x in results if 90 <= x[1] <= 100]
    low_coverage = [x for x in results if x not in high_coverage]

    best = max(high_coverage or low_coverage,
               key=lambda x: (x[1], x[0]),
               default=None)

    del contigs
    gc.collect()

    return best, results

def assembly_main(input_path, output_path):
    input_file = Path(input_path)
    output_file = Path(output_path)

    if not input_file.exists():
        raise FileNotFoundError(f"Input file {input_file} does not exist")

    output_file.parent.mkdir(parents=True, exist_ok=True)

    with input_file.open('r') as f_in, output_file.open('w') as f_out:
        for line in f_in:
            line = line.strip()
            if not line or line.startswith("#"):
                continue

            parts = line.split('\t')
            if len(parts) < 7:
                continue

            f_out.write(f"{line}\n")

def assembly(input_path: Path, output_path: Path, network_output_path: Path = None):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if network_output_path is None:
        network_output_path = output_path.parent / "network.tsv"
    else:
        network_output_path = Path(network_output_path)
    network_output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open('w') as best_output, \
         network_output_path.open('w') as other_output:

        best_output.write("Nucleotide\tBest_Contig\tMax_Coverage(%)\n")
        other_output.write("Nucleotide\tContig\tCoverage(%)\n")

        current_nucl = None
        contig_buffer = []

        with input_path.open('r') as f_in:
            for line in f_in:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                parts = line.split('\t')
                if len(parts) < 7:
                    continue

                nucl_id = parts[0]
                contig_full = parts[1]
                nucl_length = int(parts[2])
                start = int(parts[3])
                end = int(parts[4])
                mismatches = int(parts[5])
                pct_identity = float(parts[6])

                if current_nucl and nucl_id != current_nucl:
                    best, all_results = process_contig_group(contig_buffer, current_nucl)
                    if best:
                        best_line = f"{current_nucl}\t{best[0]}\t{min(best[1], 100):.2f}%\n"
                        best_output.write(best_line)

                        for contig, pct in all_results:
                                other_line = f"{current_nucl}\t{contig}\t{pct:.2f}%\n"
                                other_output.write(other_line)

                    contig_buffer = []

                current_nucl = nucl_id
                contig_base = parse_contig(contig_full)
                contig_buffer.append((contig_base, start, end, mismatches, nucl_length))

        if current_nucl:
            best, all_results = process_contig_group(contig_buffer, current_nucl)
            if best:
                best_line = f"{current_nucl}\t{best[0]}\t{min(best[1], 100):.2f}%\n"
                best_output.write(best_line)

                for contig, pct in all_results:
                        other_line = f"{current_nucl}\t{contig}\t{pct:.2f}%\n"
                        other_output.write(other_line)

def extract_taxonomy_excel(input_excel, output_txt):
    target_columns = [
        'Realm', 'Kingdom',
        'Phylum',  'Class',
        'Order', 'Suborder', 'Family', 'Subfamily',
        'Genus', 'Subgenus', 'Species',
        'Virus GENBANK accession'
    ]
    wb = load_workbook(input_excel, read_only=True)
    vmr_sheets = [sheet for sheet in wb.sheetnames if 'VMR' in sheet.upper()]
    wb.close()
    if not vmr_sheets:
        raise ValueError("Cannot find VMR sheet.")

    with open(output_txt, 'w', encoding='utf-8') as fout:
        fout.write(','.join(target_columns) + '\n')

    for sheet_name in vmr_sheets:
        df = pd.read_excel(
            input_excel,
            sheet_name=sheet_name,
            usecols=lambda x: x in target_columns,
            dtype=str
        )
        missing = set(target_columns) - set(df.columns)

        df = df.applymap(lambda x: x.strip() if isinstance(x, str) else x)
        df = df.replace({'': pd.NA}).dropna(how='all')

        if 'Virus GENBANK accession' in df.columns:
            sequences_expanded = []
            for index, row in df.iterrows():
                row_data = row[target_columns[:-1]].values
                acc_col = row['Virus GENBANK accession']

                if pd.notna(acc_col):
                    for accession in acc_col.split(';'):
                        stripped_accession = re.sub(r'.*?:\s*', '', accession.strip())
                        sequences_expanded.append(list(row_data) + [stripped_accession])

            expanded_df = pd.DataFrame(sequences_expanded, columns=target_columns)
            expanded_df.to_csv(output_txt, sep=',', index=False, mode='a', header=False)

def parse_taxa_file(taxa_file):
    accessions = []
    acc_pattern = re.compile(r'^[A-Z]{1,2}\d{5,9}$')

    with open(taxa_file, 'r') as f:
        lines = [line for line in f if not line.startswith("Realm,Kingdom") and line.strip()]

        for line in lines:
            last_col = line.strip().split(',')[-1]
            if acc_pattern.match(normalize_acc(last_col)):
                accessions.append(last_col)
    return list(set(accessions))

def parse_existing_accessions(file_path):
    existing = set()
    try:
        with open(file_path, 'r') as f:
            for line in f:
                if line.startswith(">"):
                    acc = line[1:].split('.')[0].split()[0]
                    existing.add(normalize_acc(acc))
    except FileNotFoundError:
        pass
    return existing

def download_sequences(accessions, output_file="all_virus.fna", restart=False):
    Entrez.email = "your_email@example.com"

    output_path = Path(output_file).resolve()
    temp_path = output_path.with_suffix(".tmp")
    print(temp_path, output_path)

    existing_accessions = set()
    if restart and temp_path.exists():
        temp_path.replace(output_path)
        shutil.copy2(output_path, temp_path)
        existing_accessions = parse_existing_accessions(temp_path)
        print(f"◼ Restart mode activated, loaded {len(existing_accessions)} records")
    elif restart and output_path.exists():
        with open(output_path, 'r') as src, open(temp_path, 'w') as dst:
            dst.write(src.read())
        existing_accessions = parse_existing_accessions(temp_path)
    else:
        if output_path.exists():
            output_path.unlink()
        if temp_path.exists():
            temp_path.unlink()

    remaining = [acc for acc in accessions if acc not in existing_accessions]
    if not remaining:
        print("✔ All data already exists, no need to download")
        return

    total_count = len(remaining)
    start_time = time.time()

    try:
        with open(temp_path, 'a' if temp_path.exists() else 'w', encoding='utf-8') as file_handle:
            for idx, acc in enumerate(remaining, 1):
                try:
                    entrez_handle = Entrez.efetch(
                        db="nucleotide",
                        id=acc,
                        rettype="fasta",
                        retmode="text"
                    )
                    data = entrez_handle.read()
                    entrez_handle.close()

                    if not data.startswith(f">{acc}") or len(data) < 20:
                        raise ValueError(f"Invalid FASTA data, length: {len(data)}")

                    file_handle.write(data)
                    file_handle.flush()
                    os.fsync(file_handle.fileno())

                    elapsed = time.time() - start_time
                    avg_time = elapsed / idx
                    remaining_time = avg_time * (total_count - idx)
                    print(
                        f"\r▶ Progress: {idx}/{total_count} "
                        f"Remaining: {remaining_time:.1f}s "
                        f"Current: {acc.ljust(12)}",
                        end="",
                        flush=True
                    )

                    time.sleep(0.1)

                except Exception as e:
                    print(f"\n⚠ Download failed {acc}: {str(e)}")
                    with open("download_errors.log", "a") as f:
                        f.write(f"{time.ctime()}\t{acc}\t{str(e)}\n")

        if temp_path.exists():
            if output_path.exists():
                output_path.unlink()
            temp_path.rename(output_path)
            print(f"\n✔ File saved to: {output_path}")

    except Exception as e:
        print(f"\n‼ Fatal error: {str(e)}")
        if temp_path.exists():
            print(f"Temporary file retained at: {temp_path}")
        exit(1)

def run_prodigal(input_fasta, output_protein):
    input_fasta = Path(input_fasta)
    output_protein = Path(output_protein)
    run_command(
        [
            *prodigal_command(),
            "-i",
            str(input_fasta),
            "-a",
            str(output_protein),
            *PRODIGAL_ARGUMENTS,
        ],
        "Prodigal protein prediction",
        log_path=output_protein.parent / COMMAND_LOG_NAME,
    )

def calculate_min_coverage_final_robust(classify_csv, coverage_tsv, output_file):
    df_taxa = pd.read_csv(classify_csv)
    df_network = pd.read_csv(coverage_tsv, sep="\t")

    id_column = df_taxa.columns[-1]
    taxon_levels = df_taxa.columns[:-1].tolist()

    df_taxa[id_column] = df_taxa[id_column].str.strip()

    # 补丁 5：taxa.txt 的 accession 带版本号（AB000842.1），network 里的 ID 也带版本；
    # 统一用 normalize_acc 归一化后再比较，否则 custom 库的 min coverage 全为空。
    df_network["Nuc_ID"] = df_network["Nucleotide"].map(normalize_acc)
    df_network["Cont_ID"] = df_network["Contig"].map(normalize_acc)

    df_network["Coverage(%)"] = pd.to_numeric(
        df_network["Coverage(%)"].astype(str).str.replace('%', ''),
        errors='coerce'
    )
    df_network.dropna(subset=["Coverage(%)"], inplace=True)

    all_results = {}

    for level in taxon_levels:
        level_results = {}

        unique_taxa = df_taxa[level].dropna().unique()

        for taxon in unique_taxa:
            # 补丁 5（续）：归一化 accession 后再匹配
            ids_in_taxon = [normalize_acc(x) for x in df_taxa[df_taxa[level] == taxon][id_column].tolist()]

            if not ids_in_taxon:
                continue

            mask = (df_network["Nuc_ID"].isin(ids_in_taxon) &
                    df_network["Cont_ID"].isin(ids_in_taxon))

            relevant_coverages = df_network.loc[mask, "Coverage(%)"]

            if not relevant_coverages.empty:
                min_cov = relevant_coverages.min()
                level_results[taxon] = min_cov

        all_results[level] = level_results

    dfs_to_concat = []
    for level in taxon_levels:
        taxon_names = list(all_results[level].keys())
        min_coverages = list(all_results[level].values())

        df_level = pd.DataFrame({
            level: taxon_names,
            f"{level}(Min_Coverage(%))": min_coverages
        })
        dfs_to_concat.append(df_level)

    if dfs_to_concat:
        result_df = pd.concat(dfs_to_concat, axis=1)
    else:
        result_df = pd.DataFrame()

    result_df.to_csv(output_file, index=False)
    print(f"Result saved to {output_file}")

def download(
    vmr_file: Path,
    dbpath: Path,
    restart=False,
    dbtaxa: Path = None,
    dbfna: Path = None,
    threads: int = 32,
):
    data_path = dbpath.resolve()
    data_path.mkdir(parents=True, exist_ok=True)

    taxa_file = data_path / "taxa.txt"
    output_fna = data_path / "all_virus.fna"

    if dbtaxa and dbfna:

        if not dbtaxa.exists():
            raise FileNotFoundError(f"Custom taxa file does not exist: {dbtaxa}")
        if not dbfna.exists():
            raise FileNotFoundError(f"Custom FNA file does not exist: {dbfna}")

        shutil.copy2(dbtaxa, taxa_file)
        shutil.copy2(dbfna, output_fna)
        print(f"[INFO] Copied custom files to the database directory:")
        print(f"  - taxa.txt: {dbtaxa} -> {taxa_file}")
        print(f"  - all_virus.fna: {dbfna} -> {output_fna}")

        accessions = parse_taxa_file(taxa_file)

    else:
        if not restart or not taxa_file.exists():
            extract_taxonomy_excel(vmr_file, taxa_file)

        accessions = parse_taxa_file(taxa_file)

        download_sequences(
            accessions=accessions,
            output_file=output_fna,
            restart=restart
        )

    existing = parse_existing_accessions(output_fna)
    if {normalize_acc(a) for a in accessions} == existing:
        print("Running Prodigal...")
        run_prodigal(output_fna, data_path / "all_virus.faa")

        try:
            print("Building network file...")
            classification_output = data_path / "output"
            check_folder(classification_output)
            run_classification(
                output_fna,
                data_path,
                classification_output,
                threads=threads,
                assign_confidence=False,
            )
        except Exception as e:
            print(f"The classify subcommand failed; stopping subsequent processing: {e}")
            raise
    else:
        print(f"Warning: Missing {len(accessions)-len(existing)} records, skipping subsequent processing")

    network_source = data_path / "output" / "network.tsv"
    network_target = data_path / "database_network.tsv"
    if not network_source.is_file():
        raise FileNotFoundError(f"Classification did not create: {network_source}")
    network_source.replace(network_target)
    shutil.rmtree(data_path / "output", ignore_errors=True)

    calculate_min_coverage_final_robust(
        f"{dbpath}/taxa.txt",
        f"{dbpath}/database_network.tsv",
        f"{dbpath}/taxon_min_coverage.csv"
    )

def merge(result_file, taxa_file, output_file):
    taxa_dict = {}
    with open(taxa_file, 'r') as f:
        reader = csv.reader(f)
        taxa_headers = next(reader)
        # 补丁 4（custom 模式）：taxa.txt 可能只有 Family/Genus/Species/Accession 4 列，
        # 不再硬编码 11 个分类层级；除最后一列外的都是层级，最后一列是 accession。
        taxon_columns = taxa_headers[:-1]

        for row in reader:
            if len(row) < len(taxa_headers):
                continue

            full_accession = row[-1].strip()
            main_accession = normalize_acc(full_accession)

            taxa_data = [row[i].strip() for i in range(len(taxon_columns))]
            taxa_dict[main_accession] = taxa_data

    with open(result_file, 'r') as fin, open(output_file, 'w', newline='') as fout:
        reader = csv.reader(fin, delimiter='\t')
        writer = csv.writer(fout, delimiter='\t')

        headers = next(reader)
        writer.writerow(headers + taxon_columns)

        for row in reader:
            if len(row) < 3:
                continue

            best_contig = row[1].strip()
            main_contig = normalize_acc(best_contig)

            taxa_values = taxa_dict.get(main_contig, ["Unknown"] * len(taxon_columns))
            writer.writerow(row + taxa_values)


def load_taxa_table(taxa_file):
    """taxa.txt -> (main_accession -> [rank values], rank column names)."""
    taxa_dict = {}
    with open(taxa_file, 'r') as f:
        reader = csv.reader(f)
        taxa_headers = next(reader)
        taxon_columns = taxa_headers[:-1]
        for row in reader:
            if len(row) < len(taxa_headers):
                continue
            taxa_dict[normalize_acc(row[-1].strip())] = [row[i].strip() for i in range(len(taxon_columns))]
    return taxa_dict, taxon_columns


def _pct(value):
    try:
        return float(str(value).strip().rstrip('%'))
    except ValueError:
        return 0.0


def merge_knn(network_file, taxa_file, output_file, k=3):
    """k-NN 版本的结果合并（替代 merge 的 1-NN）。

    merge() 只取每个 query 覆盖度最高的那条 contig，单条噪声邻居即可决定归属。
    这里取前 k 条（按覆盖度）、用覆盖度加权投票，投票键为 (Family, Genus)。

    network.tsv 列：Nucleotide / Contig / Coverage(%)。
    输出与 merge() 同格式，下游 final_result.tsv 不受影响。

    注意：k>1 只在邻居密集（库中有同属近缘序列）时收益为正；
    时间留出（真新病毒）上 3-NN 为 -1.2pp，所以默认仍是 1-NN，需显式开启。
    """
    taxa_dict, taxon_columns = load_taxa_table(taxa_file)
    fam_idx = taxon_columns.index('Family') if 'Family' in taxon_columns else None
    gen_idx = taxon_columns.index('Genus') if 'Genus' in taxon_columns else None

    per_query = {}
    with open(network_file, 'r') as fin:
        reader = csv.reader(fin, delimiter='\t')
        next(reader, None)
        for row in reader:
            if len(row) < 3:
                continue
            query, contig = row[0].strip(), row[1].strip()
            if not query or not contig:
                continue
            per_query.setdefault(query, []).append((_pct(row[2]), contig))

    unknown = ["Unknown"] * len(taxon_columns)
    with open(output_file, 'w', newline='') as fout:
        writer = csv.writer(fout, delimiter='\t')
        writer.writerow(["Nucleotide", "Best_Contig", "Max_Coverage(%)"] + taxon_columns)
        for query, hits in per_query.items():
            # 与 process_contig_group 同一排序：覆盖度落在 90–100% 的优先，
            # 再按 (覆盖度, contig id) 降序；否则 k=1 会与原 merge 不一致。
            hits.sort(key=lambda h: h[1], reverse=True)
            hits.sort(key=lambda h: (0 if 90.0 <= h[0] <= 100.0 else 1, -h[0]))
            best_cov = hits[0][0]

            votes = {}
            for cov, contig in hits[:max(1, int(k))]:
                taxa = taxa_dict.get(normalize_acc(contig), unknown)
                fam = taxa[fam_idx] if fam_idx is not None else ""
                gen = taxa[gen_idx] if gen_idx is not None else ""
                key = (fam, gen)
                votes.setdefault(key, [0.0, taxa, cov, contig])
                votes[key][0] += cov

            # 合计覆盖度相同时按 (族, 属) 字典序，保证可复现
            win_key = max(votes, key=lambda kk: (votes[kk][0], kk))
            win = votes[win_key]
            writer.writerow([query, win[3], "%.2f%%" % best_cov] + win[1])


def filter_and_merge(file1_path, file2_path, output_path, sample_internal_path=None):
    print(file1_path, file2_path)

    file1_rows = []
    contig_set = set()
    with open(file1_path, 'r', encoding='utf-8') as f:
        reader = csv.reader(f, delimiter='\t')
        next(reader)
        for row in reader:
            if len(row) >= 2:
                source = row[0].strip()
                target = row[1].strip()

                coverage = row[2].strip() if len(row) > 2 else ""

                target_clean = target.split('.')[0]
                if source.split('.')[0] != target_clean:

                    file1_rows.append([source, target, coverage])
                    contig_set.add(target_clean)
    print(f"[INFO] Sample-database edges: {len(file1_rows)}")

    matched_rows = []
    if Path(file2_path).exists():
        with open(file2_path, 'r', encoding='utf-8') as f:
            reader = csv.reader(f, delimiter='\t')
            next(reader)
            for row in reader:
                if len(row) < 2:
                    continue
                col1 = row[0].split('.')[0].strip()
                col2 = row[1].split('.')[0].strip()

                coverage = row[2].strip() if len(row) > 2 else ""

                if col1 != col2 and col1 in contig_set and col2 in contig_set:

                    matched_rows.append([col1, col2, coverage])
        print(f"[INFO] Database-database edges: {len(matched_rows)}")
    else:
        print(f"[WARNING] {file2_path} not found. Skipping database-database edge processing.")

    internal_edges = []
    if sample_internal_path and Path(sample_internal_path).exists():
        with open(sample_internal_path, 'r', encoding='utf-8') as f:
            reader = csv.reader(f, delimiter='\t')
            next(reader)
            for row in reader:
                if len(row) >= 2:

                    coverage = row[2].strip() if len(row) > 2 else ""

                    internal_edges.append([row[0].strip(), row[1].strip(), coverage])
        print(f"[INFO] Sample-sample edges: {len(internal_edges)}")

    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, delimiter=',')

        writer.writerow(['source', 'target', 'Coverage(%)'])

        if internal_edges:
            writer.writerows(internal_edges)
        if file1_rows:

            writer.writerows([
                [row[0].strip(), row[1].split('.')[0].strip(), row[2]]
                for row in file1_rows
            ])
        if matched_rows:
            writer.writerows(matched_rows)

    print(f"[INFO] Final network written to {output_path}")

def clean_network_self(input_path, output_path):
    dedup_edges = {}
    with open(input_path, 'r', encoding='utf-8') as fin:
        reader = csv.reader(fin, delimiter='\t')
        next(reader, None)

        for row in reader:
            if len(row) < 3:
                continue

            node1 = row[0].strip()
            node2 = row[1].strip()
            if not node1 or not node2 or node1 == node2:
                continue

            try:
                coverage = float(row[2].strip().rstrip('%'))
            except ValueError:
                continue

            edge = tuple(sorted((node1, node2)))

            dedup_edges[edge] = max(coverage, dedup_edges.get(edge, 0.0))

    with open(output_path, 'w', encoding='utf-8', newline='') as fout:
        writer = csv.writer(fout, delimiter='\t')
        writer.writerow(['source', 'target', 'Coverage(%)'])
        for (node1, node2), coverage in sorted(dedup_edges.items()):
            writer.writerow([node1, node2, f"{coverage:.2f}%"])

    print(f"[INFO] Cleaned and deduplicated sample network written to {output_path}")

def process_data(contig_file, taxa_file, result_file, output_file):
    contigs = set()
    with open(contig_file, 'r') as f:
        reader = csv.reader(f, delimiter='\t')
        next(reader)
        for row in reader:
            contigs.add(row[1].strip())

    taxa_dict = {}
    with open(taxa_file, 'r', encoding='utf-8') as f:
        reader = csv.reader(f)
        headers = next(reader)
        # 补丁 4（续）：同 merge()，按表头决定分类层级列，兼容 4 列 custom taxa。
        taxon_columns = headers[:-1]

        for row in reader:
            if len(row) < len(headers):
                continue

            accession = normalize_acc(row[-1])

            taxonomy = [row[i].strip() for i in range(len(taxon_columns))]

            taxa_dict[accession] = taxonomy

    database_results = []
    for contig in contigs:
        contig = normalize_acc(contig)
        attribute = 'database'
        taxa = taxa_dict.get(contig, ['Unknown'] * len(taxon_columns))
        database_results.append([contig, attribute] + taxa)

    test_results = []
    taxa_dict2 = {}
    with open(result_file, 'r') as f:
        reader = csv.reader(f, delimiter='\t')
        next(reader)
        for row in reader:
            if len(row) >= 3:
                seqid = row[0].strip()
                main_id = normalize_acc(seqid)
                taxa_dict2[main_id] = row[1:]
                taxonomy = taxa_dict2.get(main_id, [""]*10)
                test_results.append([seqid, 'test'] + taxonomy)

    with open(output_file, 'w', newline='') as f:
        writer = csv.writer(f, delimiter=',')
        writer.writerow(['seqid', 'Attribute'] + taxon_columns)

        writer.writerows(database_results)

        writer.writerows(test_results)

def assign_confidence_scores_dynamic(final_result_tsv, result_pre_txt, taxon_min_coverage_csv, output_tsv):
    print("Reading and integrating data...")
    df_final = pd.read_csv(final_result_tsv, sep="\t")
    df_pre = pd.read_csv(result_pre_txt, sep="\t")

    print("Cleaning Max_Coverage(%) data...")
    df_pre["Max_Coverage(%)"] = pd.to_numeric(
        df_pre["Max_Coverage(%)"].astype(str).str.replace('%', ''),
        errors='coerce'
    )

    df_merged = pd.merge(df_final, df_pre[["Nucleotide", "Max_Coverage(%)"]], on="Nucleotide", how="left")

    print("Preparing minimum coverage reference data...")
    df_min_cov = pd.read_csv(taxon_min_coverage_csv)

    min_cov_dict = {}
    for col in df_min_cov.columns:
        if "(Min_Coverage(%))" in col:
            level = col.replace("(Min_Coverage(%))", "")
            df_min_cov[col] = pd.to_numeric(df_min_cov[col], errors='coerce')
            taxon_min_cov = df_min_cov.set_index(level)[col].dropna().to_dict()
            min_cov_dict[level] = taxon_min_cov

    all_possible_taxon_levels = df_final.columns.drop("Nucleotide").tolist()

    print("Scoring confidence...")

    def score_row_dynamic(row):
        max_cov = row["Max_Coverage(%)"]
        scores = {}

        if pd.isna(max_cov):
            return scores

        for level in all_possible_taxon_levels:
            taxon = row[level]

            if pd.notna(taxon):
                min_cov_for_taxon = min_cov_dict.get(level, {}).get(taxon)

                if min_cov_for_taxon is None or min_cov_for_taxon <= 0:
                    scores[f"{level}_Confidence"] = "Low-confidence"
                else:
                    if max_cov >= min_cov_for_taxon:
                        scores[f"{level}_Confidence"] = "High-confidence"
                    else:
                        scores[f"{level}_Confidence"] = "Low-confidence"
        return scores

    confidence_scores_df = df_merged.apply(score_row_dynamic, axis=1, result_type='expand')

    df_final_with_scores = pd.concat([df_merged.drop(columns=["Max_Coverage(%)"]), confidence_scores_df], axis=1)

    print("Adjusting column order...")

    all_columns_present = df_final_with_scores.columns.tolist()

    ideal_column_order = ['Nucleotide']
    for level in all_possible_taxon_levels:
        if level in all_columns_present:
            ideal_column_order.append(level)
            confidence_col = f"{level}_Confidence"
            if confidence_col in all_columns_present:
                ideal_column_order.append(confidence_col)

    df_final_with_scores = df_final_with_scores[ideal_column_order]

    print(f"Scoring complete, saving result to {output_tsv}...")
    df_final_with_scores.to_csv(output_tsv, sep="\t", index=False)
    print("All done!")

def draw_network(
    node_file,
    edge_file,
    out,
    degree_threshold=1,
    top_n=1,
    taxa_color='Family',
    threads: int = 32,
):
    _require_graph_tool()
    if hasattr(gt, "openmp_set_num_threads"):
        gt.openmp_set_num_threads(max(1, int(threads)))
    print("Reading input files...")
    edges_df = pd.read_csv(edge_file, memory_map=True)
    nodes_df = pd.read_csv(node_file, sep=",")

    if not {'source', 'target'}.issubset(edges_df.columns):
        raise ValueError("CSV file must contain 'source' and 'target' columns.")

    num_edges = len(edges_df)
    print(f"Detected {num_edges} edges, adjusting parameters...")
    for edge_limit, parameters in NETWORK_LAYOUT_PARAMETERS:
        if edge_limit is None or num_edges < edge_limit:
            C, gamma, p, theta, epsilon, max_iter = parameters
            break

    def filter_low_degree_nodes(edges_df, degree_threshold):
        while True:
            node_degrees = edges_df['source'].value_counts().add(edges_df['target'].value_counts(), fill_value=0)
            valid_nodes = set(node_degrees[node_degrees >= degree_threshold].index)
            before_count = len(edges_df)
            edges_df = edges_df[edges_df['source'].isin(valid_nodes) & edges_df['target'].isin(valid_nodes)]
            after_count = len(edges_df)
            if before_count == after_count:
                break
        return edges_df, valid_nodes

    edges_df, valid_nodes = filter_low_degree_nodes(edges_df, degree_threshold)
    print(f"Remaining edges: {len(edges_df)}, nodes: {len(valid_nodes)}")

    print(f"Color mapping for {taxa_color}...")
    taxa = taxa_color
    default_color = "#c0c0c0"
    counts = nodes_df[taxa].value_counts()
    top_categories = counts.nlargest(top_n).index
    candidate_colors = distinctipy.get_colors(top_n * 2)

    def is_not_gray(color):
        h, s, v = colorsys.rgb_to_hsv(*color)
        return s > 0.2 and v > 0.2

    filtered_colors = [c for c in candidate_colors if is_not_gray(c)]
    if len(filtered_colors) < top_n:
        raise ValueError(f"Not enough usable colors after filtering, got {len(filtered_colors)}")

    palette = [rgb2hex(c) for c in filtered_colors[:top_n]]
    color_map = {category: palette[i] for i, category in enumerate(top_categories)}
    nodes_df["Mapped Color"] = nodes_df[taxa].apply(lambda x: color_map.get(x, default_color))
    node_colors = dict(zip(nodes_df["seqid"], nodes_df["Mapped Color"]))

    print("Building graph...")
    G = gt.Graph(directed=False)
    vertex_map = {}
    color_prop = G.new_vertex_property("string")
    for node_id in valid_nodes:
        v = G.add_vertex()
        vertex_map[node_id] = v
        color_prop[v] = node_colors.get(node_id, default_color)

    edges_df['weight'] = 1
    weight_prop = G.new_edge_property("float")
    for _, row in edges_df.iterrows():
        e = G.add_edge(vertex_map[row['source']], vertex_map[row['target']])
        weight_prop[e] = row['weight']
    G.ep["weight"] = weight_prop

    print("Computing layout and resolving overlap...")
    comp, _ = gt.label_components(G)
    pos = gt.sfdp_layout(G, C=C, gamma=gamma, p=p, theta=theta, eweight=G.ep["weight"], epsilon=epsilon, max_iter=max_iter)

    subgraph_bounds = {}
    for comp_id in np.unique(comp.a):
        sub_coords = np.array([pos[v] for v in G.vertices() if comp[v] == comp_id])
        min_x, min_y = sub_coords.min(axis=0)
        max_x, max_y = sub_coords.max(axis=0)
        subgraph_bounds[comp_id] = {"coords": sub_coords, "bbox": [min_x, max_x, min_y, max_y], "shift": np.array([0.0, 0.0])}

    for _ in range(1000):
        overlap = False
        for i, (id_i, box_i) in enumerate(subgraph_bounds.items()):
            for j, (id_j, box_j) in enumerate(subgraph_bounds.items()):
                if i >= j:
                    continue
                min_x1, max_x1, min_y1, max_y1 = box_i["bbox"]
                min_x2, max_x2, min_y2, max_y2 = box_j["bbox"]
                if not (max_x1 < min_x2 or max_x2 < min_x1 or max_y1 < min_y2 or max_y2 < min_y1):
                    overlap = True
                    direction = np.mean(box_i["coords"], axis=0) - np.mean(box_j["coords"], axis=0)
                    norm = np.linalg.norm(direction)
                    direction = direction / norm if norm > 0 else np.array([1.0, 0.0])
                    box_i["shift"] += 0.7 * direction
                    box_j["shift"] -= 0.7 * direction

        for comp_id, box in subgraph_bounds.items():
            shift = box["shift"]
            if np.linalg.norm(shift) > 0:
                for v in G.vertices():
                    if comp[v] == comp_id:
                        pos[v] = (pos[v][0] + shift[0], pos[v][1] + shift[1])
                new_coords = np.array([pos[v] for v in G.vertices() if comp[v] == comp_id])
                min_x, min_y = new_coords.min(axis=0)
                max_x, max_y = new_coords.max(axis=0)
                subgraph_bounds[comp_id]["coords"] = new_coords
                subgraph_bounds[comp_id]["bbox"] = [min_x, max_x, min_y, max_y]
                subgraph_bounds[comp_id]["shift"] = np.array([0.0, 0.0])
        if not overlap:
            break

    print("Drawing network by taxa_color...")
    output_path = os.path.join(out, "optimized_network_graph_compact.pdf")
    with PdfPages(output_path) as pdf:
        fig, ax = plt.subplots(figsize=(14, 12), dpi=500)
        gt.graph_draw(G, pos=pos, vertex_fill_color=color_prop, edge_color="lightgray", mplfig=ax)
        ax.set_title("Optimized Network Graph (Compact Layout)", fontsize=16)
        legend_elements = [plt.Line2D([0], [0], marker='o', color='w',
                                      markerfacecolor=color, markersize=8, label=cat)
                           for cat, color in color_map.items()]
        ax.legend(handles=legend_elements, loc='upper left', bbox_to_anchor=(1, 1),
                  fontsize=8, title="Taxa Categories", title_fontsize=10, frameon=True)
        pdf.savefig(fig, bbox_inches="tight")
        plt.close(fig)

    print("Drawing network by Attribute...")
    attribute = "Attribute"
    top_attribute = 30
    attribute_counts = nodes_df[attribute].value_counts()
    top_attribute_categories = attribute_counts.nlargest(top_attribute).index
    attribute_palette = sns.color_palette("Set2", n_colors=len(top_attribute_categories))
    attribute_color_map = {cat: rgb2hex(attribute_palette[i]) for i, cat in enumerate(top_attribute_categories)}
    nodes_df["Attribute Color"] = nodes_df[attribute].apply(lambda x: attribute_color_map.get(x, default_color))
    attribute_node_colors = dict(zip(nodes_df["seqid"], nodes_df["Attribute Color"]))
    attribute_color_prop = G.new_vertex_property("string")
    for node_id in valid_nodes:
        v = vertex_map[node_id]
        attribute_color_prop[v] = attribute_node_colors.get(node_id, default_color)

    output_path_attr = os.path.join(out, "optimized_network_graph_attribute_colored.pdf")
    with PdfPages(output_path_attr) as pdf:
        fig, ax = plt.subplots(figsize=(14, 12), dpi=500)
        gt.graph_draw(G, pos=pos, vertex_fill_color=attribute_color_prop, edge_color="lightgray", mplfig=ax)
        ax.set_title("Network Graph with Attribute Coloring", fontsize=16)
        legend_elements = [plt.Line2D([0], [0], marker='o', color='w',
                                      markerfacecolor=color, markersize=8, label=cat)
                           for cat, color in attribute_color_map.items()]
        ax.legend(handles=legend_elements, loc='upper left', bbox_to_anchor=(1, 1),
                  fontsize=8, title="Attribute Categories", title_fontsize=10, frameon=True)
        pdf.savefig(fig, bbox_inches="tight")
        plt.close(fig)

    print(f"Graphs saved to:\n- {output_path}\n- {output_path_attr}")

def process_prodigal_gff(input_file, output_file):
    seq_lengths = {}
    protein_counters = {}
    results = []
    with open(input_file, 'r') as f:
        current_seq_id = None
        current_seq_len = None
        for line in f:
            if not line.strip():
                continue
            if line.startswith('# Sequence Data'):
                parts = line.split(';')
                for part in parts:
                    if part.strip().startswith('seqlen='):
                        current_seq_len = int(part.split('=')[1].strip())
                    elif part.strip().startswith('seqhdr='):
                        header = part.split('=', 1)[1].strip()
                        if header.startswith('"') and header.endswith('"'):
                            header = header[1:-1]
                        current_seq_id = header.split()[0]
                if current_seq_id and current_seq_len is not None:
                    seq_lengths[current_seq_id] = current_seq_len
                    protein_counters[current_seq_id] = 0
            elif not line.startswith('#') and not line.startswith('##'):
                fields = line.strip().split('\t')
                if len(fields) >= 9 and fields[2] == 'CDS':
                    seq_id = fields[0]
                    start = int(fields[3])
                    end = int(fields[4])
                    if start > end:
                        start, end = end, start
                    count = protein_counters.get(seq_id, 0) + 1
                    protein_counters[seq_id] = count
                    protein_name = f"{seq_id}_{count}"
                    mid = (start + end) / 2.0
                    seq_len = seq_lengths.get(seq_id, 0)
                    results.append([seq_id, protein_name, start, end, mid, seq_len])
    with open(output_file, 'w') as out:
        out.write("nucl_id\tprotein\tstart\tend\tmid\tnucl_length\n")
        for row in results:
            out.write(f"{row[0]}\t{row[1]}\t{row[2]}\t{row[3]}\t{row[4]:.1f}\t{row[5]}\n")
    print(f"Processed GFF → TSV saved to: {output_file}")

def visualize_genome_comparison(position_df, similarity_df, genome_order, png_file, figsize=(16, None)):
    all_genomes = position_df['nucl_id'].unique()
    connected_genomes = set(genome_order)
    isolated_genomes = [g for g in all_genomes if g not in connected_genomes]
    nucl_ids = isolated_genomes + genome_order
    isolated_count = len(isolated_genomes)
    nucl_count = len(nucl_ids)

    fixed_nucl_height = 0.1
    fixed_nucl_spacing = 0.4
    total_height = 1.0 + nucl_count * (fixed_nucl_height + fixed_nucl_spacing) + 1.5
    figsize = (figsize[0], total_height)

    graph = defaultdict(list)
    all_proteins = set(position_df['protein'])
    for _, row in similarity_df.iterrows():
        prot1, prot2 = row['protein1'], row['protein2']
        if prot1 in all_proteins and prot2 in all_proteins:
            graph[prot1].append(prot2)
            graph[prot2].append(prot1)

    visited = set()
    components = []
    for protein in all_proteins:
        if protein not in visited:
            stack = [protein]
            component = set()
            while stack:
                node = stack.pop()
                if node not in visited:
                    visited.add(node)
                    component.add(node)
                    stack.extend([n for n in graph.get(node, []) if n not in visited])
            components.append(component)

    component_colors = {}
    for i, comp in enumerate(components):
        hue = i / max(len(components), 1)
        r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 0.85)
        for protein in comp:
            component_colors[protein] = (r, g, b)
    for protein in all_proteins:
        if protein not in component_colors:
            component_colors[protein] = (0.7, 0.7, 0.7)

    fig, ax = plt.subplots(figsize=figsize, constrained_layout=True)
    fig.patch.set_facecolor('white')

    nucl_ypos = {}
    nucl_max_len = max(position_df.groupby('nucl_id')['nucl_length'].max())

    for i, nucl_id in enumerate(nucl_ids):
        ypos = i * (fixed_nucl_height + fixed_nucl_spacing)
        nucl_ypos[nucl_id] = ypos
        nucl_length = position_df[position_df['nucl_id'] == nucl_id]['nucl_length'].max()

        ax.hlines(ypos, 0, nucl_length, linewidth=2, color='#2c3e50', alpha=0.9)

        label = nucl_id.split('.')[0]
        if len(label) > 12:
            label = label[:9] + "..."
        color = 'red' if nucl_id in isolated_genomes else 'black'
        ax.text(-0.03 * nucl_max_len, ypos, label, ha='right', va='center', fontsize=8, fontweight='bold', color=color)

    min_protein_size = nucl_max_len * 0.01
    filtered_df = position_df[position_df['end'] - position_df['start'] > min_protein_size]

    for idx, row in filtered_df.iterrows():
        nucl_id = row['nucl_id']
        if nucl_id not in nucl_ypos:
            continue
        ypos = nucl_ypos[nucl_id]
        width = row['end'] - row['start']
        height = fixed_nucl_height * 1.2
        protein_color = component_colors.get(row['protein'], (0.7, 0.7, 0.7))

        rect = patches.Rectangle(
            (row['start'], ypos - height / 2), width, height,
            facecolor=protein_color, edgecolor='#2c3e50', alpha=0.85, lw=1.0
        )
        ax.add_patch(rect)

    adjacent_pairs = set()
    for i in range(len(genome_order) - 1):
        adjacent_pairs.add((genome_order[i], genome_order[i + 1]))
        adjacent_pairs.add((genome_order[i + 1], genome_order[i]))

    protein_to_genome = position_df.set_index('protein')['nucl_id'].to_dict()
    colors = ["#9b59b6", "#3498db", "#2ecc71", "#f1c40f", "#e67e22"]
    sim_cmap = LinearSegmentedColormap.from_list("custom_gradient", colors)
    sim_norm = plt.Normalize(0, 100)

    for idx, row in similarity_df.iterrows():
        prot1, prot2 = row['protein1'], row['protein2']
        if prot1 not in protein_to_genome or prot2 not in protein_to_genome:
            continue
        genome1 = protein_to_genome[prot1]
        genome2 = protein_to_genome[prot2]
        if genome1 == genome2:
            continue
        if (genome1, genome2) not in adjacent_pairs:
            continue
        prot1_info = position_df[position_df['protein'] == prot1].iloc[0]
        prot2_info = position_df[position_df['protein'] == prot2].iloc[0]
        sim = min(100, max(0, row['similarity']))
        color = sim_cmap(sim_norm(sim))
        y1, y2 = nucl_ypos[genome1], nucl_ypos[genome2]

        poly = plt.Polygon([
            [prot1_info['start'], y1],
            [prot2_info['start'], y2],
            [prot2_info['end'], y2],
            [prot1_info['end'], y1]
        ], closed=True, facecolor=color, alpha=0.25, edgecolor='none')
        ax.add_patch(poly)

    scale_start = nucl_max_len * 0.05
    scale_length = 5000
    scale_y = -0.8
    ax.plot([scale_start, scale_start + scale_length], [scale_y, scale_y], color='black', lw=1.5)
    ax.text(scale_start + scale_length / 2, scale_y - 0.2, '5kb', ha='center', va='top', fontsize=10)
    for pos in [scale_start, scale_start + scale_length]:
        ax.plot([pos, pos], [scale_y - 0.1, scale_y + 0.1], color='black', lw=1)

    ax.set_xlim(-0.05 * nucl_max_len, nucl_max_len * 1.05)
    ax.set_ylim(-1, nucl_count * (fixed_nucl_height + fixed_nucl_spacing) + 1)

    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.xaxis.set_visible(False)
    ax.yaxis.set_visible(False)

    cbar = fig.colorbar(
        plt.cm.ScalarMappable(norm=sim_norm, cmap=sim_cmap),
        ax=ax,
        fraction=0.03,
        pad=0.04,
        shrink=0.2
    )
    cbar.set_label('Identity (%)', fontsize=10, labelpad=10)

    plt.savefig(png_file, format='png', dpi=300)
    plt.close()

def ladderize(node, direction='left'):
    if not node.children:
        node.leaf_count = 1
        return 1

    total_leaves = 0
    for child in node.children:
        total_leaves += ladderize(child, direction)
    node.leaf_count = total_leaves

    if direction == 'left':
        node.children.sort(key=lambda x: (
            -x.leaf_count,
            x.branch_length if x.branch_length is not None else 0,
            x.name if x.name else ''
        ))
    else:
        node.children.sort(key=lambda x: (
            x.leaf_count,
            -(x.branch_length if x.branch_length is not None else 0),
            x.name if x.name else ''
        ))

    return total_leaves

def get_leaf_order(node, order, direction='left'):
    if not node.children:
        if node.name:
            clean_name = node.name.lstrip('_')
            if clean_name not in order:
                order.append(clean_name)
        return

    children = node.children if direction == 'left' else reversed(node.children)

    for child in children:
        get_leaf_order(child, order, direction)

def get_vertical_tree_order(newick_str):
    root = parse_newick(newick_str)
    ladderize(root, direction='right')

    leaf_order = []
    get_leaf_order(root, leaf_order, direction='right')
    return leaf_order

def count_sequences_and_pause(infile):
    sequence_count = 0
    with open(infile, "r") as fasta_file:
        for record in SeqIO.parse(fasta_file, "fasta"):
            sequence_count += 1
    print(f"The program will use {sequence_count} sequences to construct the phylogenetic tree. If you confirm the need for this, please proceed.")
    print("The program will resume in 5 seconds....")
    time.sleep(5)

def run_identification_v3_final(network_file, node_file, min_cov_file, db_taxa_file, confidence_file, output_file, min_cluster_size=3, lca_threshold=0.8, resolution_high=10.0, resolution_low=1.0,
                                w_lca=30.0, novel_threshold=30.0, high_threshold=60.0,
                                hc_penalty=999.0, dump_features=None):

    if min_cluster_size < 2:
        min_cluster_size = 3

    RANK_ORDER = ['Realm', 'Kingdom', 'Phylum', 'Class', 'Order', 'Family', 'Genus', 'Species']
    HIGH_RANK_SET = {'Realm', 'Kingdom', 'Phylum', 'Class', 'Order'}

    WEIGHTS_LOW = {
        'W_GCR': 0.6, 'W_NICR': 0.6, 'W_DENS': 5.0, 'W_COMP': 5.0,
        'W_LCA': float(w_lca), 'W_ZERO': 1.0, 'PENALTY': 10.0, 'W_HC': float(hc_penalty)
    }
    WEIGHTS_HIGH = {
        'W_GCR': 0.1, 'W_NICR': 0.1, 'W_DENS': 5.0, 'W_COMP': 5.0,
        'W_LCA': float(w_lca), 'W_ZERO': 1.0, 'PENALTY': 15.0, 'W_HC': float(hc_penalty)
    }

    def run_leiden(graph, resolution, seed=42):
        if len(graph.vs) == 0: return []
        return leidenalg.find_partition(
            graph,
            leidenalg.RBConfigurationVertexPartition,
            weights=graph.es['weight'],
            resolution_parameter=resolution,
            seed=seed
        )

    print(f"[0/6] Loading Confidence Data...")
    high_conf_seqs = set()
    try:
        df_conf = pd.read_csv(confidence_file, sep='\t', dtype=str)
        conf_cols = [c for c in df_conf.columns if c.endswith('_Confidence')]
        if conf_cols:
            for _, row in df_conf.iterrows():
                if all(str(row[c]).strip() == 'High-confidence' for c in conf_cols):
                    if 'Nucleotide' in row:
                        high_conf_seqs.add(str(row['Nucleotide']).strip())
    except Exception: pass

    def calculate_robust_lca(lineages, threshold):
        current_lca_rank, current_lca_taxon, score = "Unclassified", "Unclassified", 0.0
        total_count = len(lineages)
        if total_count == 0: return current_lca_rank, current_lca_taxon, score

        LCA_ALLOWED_RANKS = ['Realm', 'Kingdom', 'Phylum', 'Class', 'Order', 'Family']

        for rank in LCA_ALLOWED_RANKS:
            taxa = [l.get(rank) for l in lineages if l.get(rank)]
            if not taxa: continue
            common, count = Counter(taxa).most_common(1)[0]
            ratio = count / total_count
            if ratio >= threshold:
                current_lca_rank, current_lca_taxon, score = rank, common, ratio
            else: break
        return current_lca_rank, current_lca_taxon, score

    print(f"[1/6] Loading Taxonomy Data...")
    db_tax_map = {}
    global_counts = defaultdict(lambda: defaultdict(int))
    taxonomy_tree = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))

    try:
        with open(db_taxa_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            reader.fieldnames = [name.strip() for name in reader.fieldnames]
            acc_col = next((c for c in reader.fieldnames if 'accession' in c.lower()), None)
            if acc_col:
                for row in reader:
                    raw_acc = row[acc_col].strip()
                    lineage = {r: row.get(r, '').strip() for r in RANK_ORDER}
                    lineage = {k: v for k, v in lineage.items() if v and v.lower() not in ['nan', 'na', 'null', '']}
                    db_tax_map[raw_acc] = lineage
                    for r, v in lineage.items(): global_counts[r][v] += 1
                    keys = list(lineage.keys())
                    for i, r in enumerate(keys[:-1]):
                        for next_r in keys[i+1:]:
                            taxonomy_tree[r][lineage[r]][next_r].add(lineage[next_r])
                            break
    except Exception as e: print(f"Taxa Error: {e}"); return

    print(f"[2/6] Loading Node Attributes...")
    df_node = pd.read_csv(node_file, dtype=str)
    df_node['seqid'] = df_node['seqid'].str.strip()
    node_map = df_node.set_index('seqid').to_dict('index')

    global_db_nodes = set()
    all_input_test_nodes = set()

    for nid, info in node_map.items():
        if str(info.get('Attribute', '')).strip() == 'database':
            global_db_nodes.add(nid)
        else:
            all_input_test_nodes.add(nid)

    threshold_db = {rank: {} for rank in RANK_ORDER}
    try:
        df_th = pd.read_csv(min_cov_file)
        for _, row in df_th.iterrows():
            for rank in RANK_ORDER:
                try: threshold_db[rank][str(row.get(rank, ''))] = float(row.get(f"{rank}(Min_Coverage(%))", 0))
                except: pass
    except: pass

    def get_avg_child_threshold(anchor_rank, anchor_taxon):
        if anchor_rank == 'Unclassified' or anchor_rank == 'Species': return 0.0
        try: rank_idx = RANK_ORDER.index(anchor_rank)
        except: return 0.0
        for next_rank in RANK_ORDER[rank_idx+1:]:
            children = taxonomy_tree[anchor_rank][anchor_taxon].get(next_rank, set())
            if not children: continue
            vals = []
            for child in children:
                t = threshold_db.get(next_rank, {}).get(child)
                if t and t > 0: vals.append(t)
            if vals: return np.mean(vals)
        return threshold_db.get(anchor_rank, {}).get(anchor_taxon, 0.0)

    print(f"[3/6] Building Main Graph & High-Res Leiden (Res={resolution_high})...")
    try:
        df_edge = pd.read_csv(network_file, dtype={'source': str, 'target': str})
        if 'source' not in df_edge.columns:
            df_edge = pd.read_csv(network_file, sep='\t', dtype={'source': str, 'target': str})

        df_edge['source'] = df_edge['source'].str.strip()
        df_edge['target'] = df_edge['target'].str.strip()
    except: return

    cov_col = next((c for c in df_edge.columns if 'coverage' in c.lower() or 'weight' in c.lower()), None)
    if cov_col:
        df_edge['__weight_calc__'] = df_edge[cov_col].astype(str).str.replace('%', '', regex=False).apply(lambda x: float(x) if x!='nan' else 0.0)
    else:
        df_edge['__weight_calc__'] = 1.0

    all_nodes_list = list(set(df_edge['source']) | set(df_edge['target']))
    node_to_idx = {n: i for i, n in enumerate(all_nodes_list)}

    edges = [(node_to_idx[r['source']], node_to_idx[r['target']]) for _, r in df_edge.iterrows()]
    weights = df_edge['__weight_calc__'].tolist()

    adj_weights = defaultdict(dict)
    for u, v, w in zip(df_edge['source'], df_edge['target'], weights):
        adj_weights[u][v] = w
        adj_weights[v][u] = w

    G_main = ig.Graph(len(all_nodes_list), edges=edges)
    G_main.es['weight'] = weights
    G_main.vs['name'] = all_nodes_list

    part_high = run_leiden(G_main, resolution_high)

    print(f"[3.5/6] Exporting intermediate High-Res partition...")
    high_res_results = []
    for cid, indices in enumerate(part_high):
        for idx in indices:
            node_name = G_main.vs[idx]['name']
            high_res_results.append({'seqid': node_name, 'Cluster_ID': cid})

    output_dir = os.path.dirname(output_file) or "."
    inter_file = os.path.join(output_dir, "intermediate_high_res.csv")
    pd.DataFrame(high_res_results).to_csv(inter_file, index=False)

    print(f"[4/6] Identifying Minor Nodes (Size < {min_cluster_size})...")

    cid_counts = Counter(item['Cluster_ID'] for item in high_res_results)
    minor_nodes = set()
    node_to_cid_final = {}
    max_cid = -1

    for item in high_res_results:
        nid = item['seqid']
        cid = item['Cluster_ID']
        size = cid_counts[cid]

        if size >= min_cluster_size:
            node_to_cid_final[nid] = cid
            if cid > max_cid: max_cid = cid
        else:
            minor_nodes.add(nid)

    subnode_set = minor_nodes.union(global_db_nodes)
    subnode_path = os.path.join(output_dir, "subnode.txt")
    with open(subnode_path, 'w') as f:
        for n in subnode_set:
            f.write(f"{n}\n")

    mask_sub = df_edge['source'].isin(subnode_set) & df_edge['target'].isin(subnode_set)
    original_cols = [c for c in df_edge.columns if c != '__weight_calc__']
    df_sub_export = df_edge.loc[mask_sub, original_cols].copy()

    sub_csv_path = os.path.join(output_dir, "sub.csv")
    df_sub_export.to_csv(sub_csv_path, index=False)

    if len(df_sub_export) > 0:
        if cov_col:
            w_sub = df_sub_export[cov_col].astype(str).str.replace('%', '', regex=False).apply(lambda x: float(x) if x!='nan' else 0.0).tolist()
        else:
            w_sub = [1.0] * len(df_sub_export)

        sub_nodes_list = list(set(df_sub_export['source']) | set(df_sub_export['target']))
        sub_node_to_idx = {n: i for i, n in enumerate(sub_nodes_list)}

        sub_edges = [(sub_node_to_idx[r['source']], sub_node_to_idx[r['target']]) for _, r in df_sub_export.iterrows()]

        G_sub = ig.Graph(len(sub_nodes_list), edges=sub_edges)
        G_sub.es['weight'] = w_sub
        G_sub.vs['name'] = sub_nodes_list

        part_sub = run_leiden(G_sub, resolution_low)

        cid_offset = max_cid + 1
        for idx_p, idxs in enumerate(part_sub):
            current_sub_nodes = [G_sub.vs[i]['name'] for i in idxs]
            potential_major_cids = []
            for node in current_sub_nodes:
                if node in node_to_cid_final:
                    potential_major_cids.append(node_to_cid_final[node])

            target_cid = -1
            if potential_major_cids:
                common_cid, count = Counter(potential_major_cids).most_common(1)[0]
                target_cid = common_cid
            else:
                target_cid = cid_offset + idx_p

            for node in current_sub_nodes:
                if node not in node_to_cid_final:
                    node_to_cid_final[node] = target_cid

    orphan_cid_start = max(node_to_cid_final.values()) + 1 if node_to_cid_final else 1
    orphans_count = 0
    for test_node in all_input_test_nodes:
        if test_node not in node_to_cid_final:
            node_to_cid_final[test_node] = orphan_cid_start + orphans_count
            orphans_count += 1

    if orphans_count > 0:
        print(f"    Rescued {orphans_count} isolated test nodes.")

    final_clusters = defaultdict(list)
    for n, cid in node_to_cid_final.items():
        final_clusters[cid].append(n)

    print(f"[5/6] Calculating Scores (with LCA Override)...")
    results = []
    dump_rows = []

    for cid, nodes in final_clusters.items():
        has_test = False
        for n in nodes:
            if n not in global_db_nodes:
                has_test = True
                break

        if not has_test and len(nodes) < min_cluster_size:
            continue

        db_nodes_in = []
        test_nodes_in = []
        lineages = []

        for n in nodes:
            attr = str(node_map.get(n, {}).get('Attribute', 'test')).strip()
            if attr == 'database':
                db_nodes_in.append(n)
                l = db_tax_map.get(n)
                if not l: l = {r: str(node_map.get(n, {}).get(r, '')) for r in RANK_ORDER}
                if l: lineages.append(l)
            else:
                test_nodes_in.append(n)
                l = {}
                has_v = False
                for r in RANK_ORDER:
                    v = str(node_map.get(n, {}).get(r, ''))
                    if v.lower() not in ['nan', '', 'unclassified', 'none']:
                        l[r] = v; has_v = True
                if has_v: lineages.append(l)

        if not test_nodes_in: continue

        e_in, e_ext = 0, 0
        t_set, d_set = set(test_nodes_in), set(db_nodes_in)
        node_max_covs = {}

        for u in test_nodes_in:
            m_cov = 0.0
            if u in adj_weights:
                for v, w in adj_weights[u].items():
                    if v in t_set:
                        if u < v: e_in += 1
                    elif v in d_set: e_ext += 1
                    if v in global_db_nodes and w > m_cov: m_cov = w
            node_max_covs[u] = m_cov

        n_t, n_d = len(t_set), len(d_set)
        rho_ext = (e_ext / (n_t * n_d)) if (n_t > 0 and n_d > 0) else 0.0
        rho_int = (e_in / (n_t * (n_t - 1) / 2)) if n_t > 1 else 0.0
        nicr = (rho_ext / (rho_ext + rho_int) * 100) if (rho_ext + rho_int) > 0 else 0.0

        z_cnt = sum(1 for v in node_max_covs.values() if v == 0)
        z_ratio = (z_cnt / n_t * 100) if n_t > 0 else 0.0

        if z_ratio >= 80.0:
            anc_rank, anc_taxon, lca_score = "Unclassified", "Unclassified", 0.0
        else:
            anc_rank, anc_taxon, lca_score = calculate_robust_lca(lineages, lca_threshold)

        anc_realm = "Unknown"
        if anc_rank == "Realm":
            anc_realm = anc_taxon
        elif anc_rank != "Unclassified":
            supporting_realms = []
            for l in lineages:
                if l.get(anc_rank) == anc_taxon and l.get('Realm'):
                    supporting_realms.append(l.get('Realm'))
            if supporting_realms:
                anc_realm = Counter(supporting_realms).most_common(1)[0][0]

        g_total = global_counts[anc_rank].get(anc_taxon, 0)
        c_db_cnt = 0
        if anc_rank != 'Unclassified':
             for n in db_nodes_in:
                 l = db_tax_map.get(n)
                 if not l: l = {r: str(node_map.get(n, {}).get(r, '')) for r in RANK_ORDER}
                 if l.get(anc_rank) == anc_taxon: c_db_cnt += 1
        gcr = (c_db_cnt / g_total * 100) if g_total > 0 else 0.0

        int_w, ext_w, tt_w = [], [], []
        for u in test_nodes_in:
            if u in adj_weights:
                for v, w in adj_weights[u].items():
                    if v in t_set:
                        int_w.append(w); tt_w.append(w)
                    elif v in global_db_nodes: ext_w.append(w)

        avg_in = np.mean(int_w) if int_w else 0.0
        avg_ext = np.mean(ext_w) if ext_w else 0.0
        dens_r = (avg_in / avg_ext) if avg_ext > 0 else (10.0 if avg_in > 0 else 0.0)

        avg_tt = np.mean(tt_w) if tt_w else 0.0
        avg_child = get_avg_child_threshold(anc_rank, anc_taxon)
        comp_r = (avg_tt / avg_child) if avg_child > 0 else (2.0 if avg_tt > 0 else 0.0)

        thresh = threshold_db.get(anc_rank, {}).get(anc_taxon, 0.0)
        w = WEIGHTS_HIGH if anc_rank in HIGH_RANK_SET else WEIGHTS_LOW

        for n in test_nodes_in:
            mc = node_max_covs[n]
            final, score = "Uncertain", 0.0

            if anc_rank == "Unclassified":
                final, score = "High_Conf_Novel", 100.0
            else:
                score = (w['W_GCR'] * (50 - gcr)) + \
                        (w['W_NICR'] * (50 - nicr)) + \
                        (w['W_DENS'] * (dens_r - 1.0)) + \
                        (w['W_COMP'] * (comp_r - 1.0)) + \
                        (w['W_LCA']  * lca_score) + \
                        (w['W_ZERO'] * z_ratio)

                if mc >= thresh and thresh > 0: score -= w['PENALTY']
                if n in high_conf_seqs: score -= w['W_HC']

                if score >= high_threshold: final = "High_Conf_Novel"
                elif score >= novel_threshold: final = "Putative_Novel"
                else: final = "Known_or_Related"

            pred = "Unknown"
            if final == "Known_or_Related":
                 if mc >= thresh and thresh > 0: pred = f"Known_{anc_rank}_({anc_taxon})"
                 elif n in high_conf_seqs: pred = "Known_Species_(High_Confidence)"
                 else: pred = f"Related_to_{anc_taxon}_(Low_Score)"
            elif "Novel" in final:
                try:
                    idx = RANK_ORDER.index(anc_rank) + 1
                    nxt = RANK_ORDER[idx] if idx < len(RANK_ORDER) else "Unknown"
                except: nxt = "Group"
                pred = f"Novel_{nxt}_in_{anc_taxon}"
            else: pred = "Uncertain_Group"

            # 排名感知判定（附加列，不改变原 Final_Verdict）。
            # 原实现的锚点被 LCA_ALLOWED_RANKS 截断在 Family，Prediction 只能给出
            # "Novel_Genus_in_<Family>"；对"已知种的新分离株"会过度声明到属级。
            # 这里改用该基因组自己的分类 + 各 rank 的 min_coverage，给出最小新层级。
            own = node_map.get(n, {})
            supported = "None"
            for _rank in ("Species", "Genus", "Family"):
                _taxon = str(own.get(_rank, "")).strip()
                if not _taxon or _taxon.lower() in ("nan", "", "unclassified", "none"):
                    continue
                _th = threshold_db.get(_rank, {}).get(_taxon, 0.0)
                if _th and mc >= _th:
                    supported = _rank
                    break
            if supported == "Species":
                rank_pred = f"Known_Species_({own.get('Species', '').strip()})"
            elif supported == "Genus":
                rank_pred = f"Novel_Species_in_{own.get('Genus', '').strip()}"
            elif supported == "Family":
                rank_pred = f"Novel_Genus_in_{own.get('Family', '').strip()}"
            else:
                rank_pred = "Novel_Family_or_higher"

            results.append({
                'seqid': n, 'Final_Verdict': final, 'Novelty_Score': round(score, 1),
                'Prediction': pred, 'GCR(%)': round(gcr, 2), 'NICR(%)': round(nicr, 2),
                'Zero_Cov(%)': round(z_ratio, 2), 'Density_Ratio': round(dens_r, 2),
                'Compact_Ratio': round(comp_r, 2), 'LCA_Score': round(lca_score, 2),
                'Anchor_Rank': anc_rank, 'Anchor_Taxon': anc_taxon,
                'Anchor_Realm': anc_realm,
                'Supported_Rank': supported, 'Rank_Aware_Prediction': rank_pred,
                'Max_Cov_to_DB': round(mc, 2), 'Cluster_ID': cid
            })

            if dump_features:
                dump_rows.append({
                    'seqid': n, 'cluster_id': cid, 'anchor_rank': anc_rank,
                    'anchor_taxon': anc_taxon, 'gcr': gcr, 'nicr': nicr,
                    'dens_r': dens_r, 'comp_r': comp_r, 'lca_score': lca_score,
                    'z_ratio': z_ratio, 'max_cov': mc, 'thresh': thresh,
                    'mc_ge_thresh': int(mc >= thresh and thresh > 0),
                    'in_high_conf': int(n in high_conf_seqs),
                    'weight_set': 'HIGH' if anc_rank in HIGH_RANK_SET else 'LOW',
                    'verdict': final, 'score': score,
                })

    print(f"[6/6] Writing results to {output_file}")
    cols = ['seqid', 'Final_Verdict', 'Novelty_Score', 'Prediction', 'GCR(%)', 'NICR(%)',
            'Zero_Cov(%)', 'Density_Ratio', 'Compact_Ratio', 'LCA_Score',
            'Anchor_Rank', 'Anchor_Taxon', 'Anchor_Realm', 'Supported_Rank',
            'Rank_Aware_Prediction', 'Max_Cov_to_DB', 'Cluster_ID']

    if not results: df_res = pd.DataFrame(columns=cols)
    else:
        df_res = pd.DataFrame(results)
        df_res = df_res[cols]
    df_res.to_csv(output_file, index=False)

    if dump_features and dump_rows:
        pd.DataFrame(dump_rows).to_csv(dump_features, sep='\t', index=False)
        print(f"[6/6] raw features -> {dump_features}")
    print("Done.")

def run_genome_comparison(infile, outdir, treefile, threads: int = 32):
    outdir = Path(outdir)
    infile = Path(infile)
    prefix = infile.stem

    gff_file = outdir / f"{prefix}.gff"
    protein_fasta = outdir / f"{prefix}_protein.fasta"
    diamond_db = outdir / "database.dmnd"
    diamond_tab = outdir / f"{prefix}.tab"
    tsv_file = outdir / f"{prefix}.tsv"
    png_file = outdir / "genome_comparison.png"

    print("[1] Running Prodigal...")
    run_command(
        [
            *prodigal_command(),
            "-i",
            str(infile),
            "-a",
            str(protein_fasta),
            "-f",
            "gff",
            "-p",
            "meta",
            "-o",
            str(gff_file),
            "-q",
        ],
        "Prodigal genome comparison prediction",
        log_path=outdir / COMMAND_LOG_NAME,
    )

    print("[2] Running Diamond...")
    diamond = find_executable(["diamond"])
    run_command(
        [
            diamond,
            "makedb",
            "--threads",
            str(max(1, int(threads))),
            "--in",
            str(protein_fasta),
            "-d",
            str(diamond_db),
        ],
        "DIAMOND genome comparison database",
        log_path=outdir / COMMAND_LOG_NAME,
    )
    run_command(
        [
            diamond,
            "blastp",
            "-p",
            str(max(1, int(threads))),
            "--db",
            str(diamond_db),
            "-q",
            str(protein_fasta),
            "--evalue",
            GENOME_COMPARISON_EVALUE,
            "-o",
            str(diamond_tab),
        ],
        "DIAMOND genome comparison alignment",
        log_path=outdir / COMMAND_LOG_NAME,
    )

    print("[3] Processing GFF to TSV...")
    process_prodigal_gff(gff_file, tsv_file)

    print("[4] Parsing tree order...")
    with open(treefile, "r") as f:
        newick_str = f.read().strip()
    genome_order = get_vertical_tree_order(newick_str)
    genome_order = [s.lstrip('_') for s in genome_order]

    print("[5] Loading data...")
    blast_df = pd.read_csv(diamond_tab, sep='\t', header=None)
    similarity_df = blast_df.iloc[:, [0, 1, 2]].copy()
    similarity_df.columns = ['protein1', 'protein2', 'similarity']
    similarity_df = similarity_df[similarity_df['protein1'] != similarity_df['protein2']]
    position_df = pd.read_csv(tsv_file, sep='\t')

    print("[6] Drawing genome comparison...")
    visualize_genome_comparison(
    position_df,
    similarity_df,
    genome_order,
    png_file=png_file,
    figsize=(16, 8)
)

    print(f"[✓] Genome comparison done → saved to:\n   - {png_file}")

def run_classification(
    contigs: Path,
    db_path: Path,
    outs: Path,
    threads: int = 32,
    assign_confidence: bool = True,
    top_k: int = 1,
):
    contigs = Path(contigs).expanduser().resolve()
    db_path = Path(db_path).expanduser().resolve()
    outs = Path(outs).expanduser().resolve()
    if not contigs.exists():
        raise FileNotFoundError(f"Input file {contigs} does not exist")
    if not db_path.exists():
        raise FileNotFoundError(f"Database path {db_path} does not exist")
    outs.mkdir(parents=True, exist_ok=True)

    saved_contigs = outs / CLASSIFY_CONTIGS_FASTA_NAME
    if contigs != saved_contigs.resolve():
        shutil.copy2(contigs, saved_contigs)
        print(f"[write] classification nucleotide input: {saved_contigs}")

    print("[1/5] Running DIAMOND alignment...")
    fna_file = Path(f"{db_path}/all_virus.fna")
    faa_file = Path(f"{db_path}/all_virus.faa")

    if faa_file.exists():
        contigs_protein = outs / "contigs.faa"
        run_prodigal(contigs, contigs_protein)
        run_diamond(str(contigs_protein), str(db_path), str(outs), threads=threads)

    elif fna_file.exists():
        run_prodigal(fna_file, faa_file)
        contigs_protein = outs / "contigs.faa"
        run_prodigal(contigs, contigs_protein)
        run_diamond(str(contigs_protein), str(db_path), str(outs), threads=threads)

    else:
        raise FileNotFoundError(
            f"Input file not found. Neither {faa_file} nor {fna_file} exists, database error!"
        )

    length_file = outs / "contigs_Length.txt"
    run_command(
        [
            find_executable(["seqkit"]),
            "fx2tab",
            "-j",
            str(max(1, int(threads))),
            "-l",
            "-n",
            str(contigs_protein),
        ],
        "SeqKit ORF length extraction",
        stdout_path=length_file,
        log_path=outs / COMMAND_LOG_NAME,
    )
    print("[1.5/5] Running self-alignment for sample internal network...")
    run_self_diamond(str(contigs), str(outs), threads=threads)
    print("[2/5] Preprocessing results...")
    predeal(f'{outs}/diamond_result.tsv', f'{outs}/diamond_pre_deal.tsv', f'{outs}/contigs_Length.txt')

    print("[3/5] Assembling results...")
    assembly(outs / "diamond_pre_deal.tsv", outs / "result_pre.txt")

    print("[4/5] Merging classification results...")
    if int(top_k) > 1:
        print(f"[4/5] using {int(top_k)}-NN voting on network.tsv")
        merge_knn(f'{outs}/network.tsv', db_path / 'taxa.txt', f'{outs}/medium_result.csv', k=int(top_k))
    else:
        merge(f'{outs}/result_pre.txt', db_path / 'taxa.txt', f'{outs}/medium_result.csv')
    with open(f'{outs}/medium_result.csv') as fin, open(f'{outs}/final_result.tsv', 'w') as fout:
        for line in fin:
            cols = line.strip().split('\t')

            filtered_cols = cols[0:1] + cols[3:]
            fout.write("\t".join(filtered_cols) + "\n")
    print("[5/5] Merging network graph...")
    if os.path.exists(f"{outs}/network_self.tsv"):
        clean_network_self(
            f"{outs}/network_self.tsv",
            f"{outs}/network_self_cleaned.tsv"
        )
    filter_and_merge(
        f"{outs}/network.tsv",
        f"{db_path}/database_network.tsv",
        f"{outs}/final_network.csv",
        sample_internal_path=f"{outs}/network_self_cleaned.tsv"
    )
    process_data(f"{outs}/network.tsv", f"{db_path}/taxa.txt", f'{outs}/final_result.tsv', f'{outs}/final_node.csv')

    if assign_confidence:
        assign_confidence_scores_dynamic(
            final_result_tsv=f"{outs}/final_result.tsv",
            result_pre_txt=f"{outs}/result_pre.txt",
            taxon_min_coverage_csv=f"{db_path}/taxon_min_coverage.csv",
            output_tsv=f"{outs}/final_result_with_confidence.tsv"
        )

def nonempty_file(path: Path) -> bool:
    path = Path(path)
    return path.is_file() and path.stat().st_size > 0

def _require_graph_tool():
    if gt is None:
        raise RuntimeError(
            "graph-tool is required for the 'draw' command but is not installed. "
            "Install it via conda (bioconda) or skip drawing."
        )


def normalize_acc(value) -> str:
    """Accession 归一化：去版本、去下划线、大写。"""
    text = str(value).strip().upper().replace("_", "")
    return text.split(".")[0]


def prodigal_command():
    """优先使用 ACVIRUS_PRODIGAL_SHIM（pyrodigal 兼容层），否则找系统 prodigal。"""
    shim = os.environ.get("ACVIRUS_PRODIGAL_SHIM")
    if shim:
        return [sys.executable, shim]
    return [find_executable(["prodigal"])]


def find_executable(names: list[str]) -> str:
    for name in names:
        executable = shutil.which(name)
        if executable:
            return executable
    raise FileNotFoundError(
        "Required executable was not found: " + ", ".join(names)
    )

def _tool_version(executable: str) -> str:
    tool_name = Path(executable).stem.lower()
    version_args = TOOL_VERSION_ARGUMENTS.get(tool_name, ("--version",))
    try:
        result = subprocess.run(
            [executable, *version_args],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except Exception as error:
        return f"unavailable: {error}"
    output = (result.stdout or result.stderr or "").strip()
    if not output:
        return f"returncode={result.returncode}"
    return output.splitlines()[0][:500]

def _command_log_path(stdout_path: Path | None, log_path: Path | None) -> Path:
    if log_path is not None:
        return Path(log_path)
    if stdout_path is not None:
        return Path(stdout_path).parent / COMMAND_LOG_NAME
    return Path.cwd() / COMMAND_LOG_NAME

def run_command(
    command: list[str],
    label: str,
    stdout_path: Path | None = None,
    log_path: Path | None = None,
) -> None:
    command = [str(part) for part in command]
    if not command:
        raise ValueError("External command cannot be empty")

    started_at = datetime.now().astimezone()
    tool_name = Path(command[0]).stem.lower()
    suppress_terminal = tool_name in TERMINAL_SILENT_TOOLS
    if not suppress_terminal:
        print(f"[run] {label}")
        print("      " + shlex.join(command))
    version = _tool_version(command[0])
    stdout_handle = None
    completed = None
    execution_error = None
    try:
        if stdout_path is not None:
            stdout_path = Path(stdout_path)
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
            stdout_handle = stdout_path.open("w", encoding="utf-8", newline="")
        completed = subprocess.run(
            command,
            check=False,
            stdout=stdout_handle if stdout_handle is not None else subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as error:
        execution_error = error
    finally:
        if stdout_handle is not None:
            stdout_handle.close()

    finished_at = datetime.now().astimezone()
    stdout_text = "" if completed is None else (completed.stdout or "")
    stderr_text = str(execution_error) if execution_error is not None else (completed.stderr or "")
    record = {
        "label": label,
        "command": command,
        "command_text": shlex.join(command),
        "tool_version": version,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": finished_at.isoformat(timespec="seconds"),
        "returncode": -1 if execution_error is not None else completed.returncode,
        "stdout": stdout_text,
        "stderr": stderr_text,
    }
    command_log = _command_log_path(stdout_path, log_path)
    command_log.parent.mkdir(parents=True, exist_ok=True)
    with command_log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    if execution_error is not None:
        raise execution_error

    if completed.returncode != 0:
        if stderr_text and not suppress_terminal:
            print(stderr_text, file=sys.stderr, end="")
        raise subprocess.CalledProcessError(
            completed.returncode,
            command,
            output=None if stdout_path is not None else completed.stdout,
            stderr=stderr_text,
        )
    if stdout_path is None and completed.stdout and not suppress_terminal:
        print(completed.stdout, end="")

def read_fasta_lengths(fasta_file: Path) -> dict[str, int]:
    fasta_file = Path(fasta_file)
    lengths: dict[str, int] = {}
    current_id: str | None = None
    current_length = 0

    with fasta_file.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current_id is not None:
                    if current_id in lengths:
                        raise ValueError(f"Duplicate FASTA identifier: {current_id}")
                    lengths[current_id] = current_length
                current_id = line[1:].split()[0]
                current_length = 0
            else:
                if current_id is None:
                    raise ValueError(f"Sequence data found before a FASTA header: {fasta_file}")
                current_length += len(line.replace(" ", ""))

    if current_id is not None:
        if current_id in lengths:
            raise ValueError(f"Duplicate FASTA identifier: {current_id}")
        lengths[current_id] = current_length

    if not lengths:
        raise ValueError(f"No FASTA records found: {fasta_file}")
    return lengths

def fasta_ids_match(path: Path, expected_ids: set[str]) -> bool:
    if not nonempty_file(path):
        return False
    try:
        observed = set(read_fasta_lengths(path))
    except Exception:
        return False
    return observed == expected_ids

@dataclass
class TreeNode:
    children: list["TreeNode"] = field(default_factory=list)
    name: str | None = None
    original_name: str | None = None
    branch_length: float | None = None
    support: float | None = None
    leaf_count: int = 0

class NewickParser:
    def __init__(self, text: str):
        self.text = text.strip()
        self.index = 0

    def parse(self) -> TreeNode:
        if not self.text:
            raise ValueError("The Newick tree is empty")
        root = self._parse_node()
        self._skip_space_and_comments()
        if self.index < len(self.text) and self.text[self.index] == ";":
            self.index += 1
        self._skip_space_and_comments()
        if self.index != len(self.text):
            remainder = self.text[self.index : self.index + 40]
            raise ValueError(f"Unexpected Newick content near: {remainder}")
        return root

    def _parse_node(self) -> TreeNode:
        self._skip_space_and_comments()
        node = TreeNode()

        if self._peek() == "(":
            self.index += 1
            while True:
                node.children.append(self._parse_node())
                self._skip_space_and_comments()
                token = self._peek()
                if token == ",":
                    self.index += 1
                    continue
                if token == ")":
                    self.index += 1
                    break
                raise ValueError(f"Expected ',' or ')' at Newick position {self.index}")

        label = self._parse_label()
        if node.children and label:
            try:
                node.support = float(label)
            except ValueError:
                node.name = label
        elif label:
            node.name = label
            node.original_name = label

        self._skip_space_and_comments()
        if self._peek() == ":":
            self.index += 1
            number = self._parse_number()
            if number:
                node.branch_length = float(number)
        self._skip_space_and_comments()
        return node

    def _parse_label(self) -> str:
        self._skip_space_and_comments()
        if self.index >= len(self.text):
            return ""

        quote = self.text[self.index]
        if quote in {"'", '"'}:
            self.index += 1
            chars: list[str] = []
            while self.index < len(self.text):
                char = self.text[self.index]
                self.index += 1
                if char == quote:
                    if self.index < len(self.text) and self.text[self.index] == quote:
                        chars.append(quote)
                        self.index += 1
                        continue
                    break
                chars.append(char)
            return "".join(chars).strip()

        start = self.index
        while self.index < len(self.text):
            char = self.text[self.index]
            if char in ":,();[]" or char.isspace():
                break
            self.index += 1
        return self.text[start:self.index].strip()

    def _parse_number(self) -> str:
        self._skip_space_and_comments()
        start = self.index
        while self.index < len(self.text):
            char = self.text[self.index]
            if char not in "+-.0123456789eE":
                break
            self.index += 1
        return self.text[start:self.index]

    def _skip_space_and_comments(self) -> None:
        while self.index < len(self.text):
            if self.text[self.index].isspace():
                self.index += 1
                continue
            if self.text[self.index] == "[":
                depth = 1
                self.index += 1
                while self.index < len(self.text) and depth:
                    if self.text[self.index] == "[":
                        depth += 1
                    elif self.text[self.index] == "]":
                        depth -= 1
                    self.index += 1
                continue
            break

    def _peek(self) -> str:
        if self.index >= len(self.text):
            return ""
        return self.text[self.index]

def parse_newick(text: str) -> TreeNode:
    return NewickParser(text).parse()

def iter_leaves(node: TreeNode):
    if not node.children:
        yield node
        return
    for child in node.children:
        yield from iter_leaves(child)

def iter_nodes(node: TreeNode):
    yield node
    for child in node.children:
        yield from iter_nodes(child)

def descendant_min_name(node: TreeNode) -> str:
    names = [leaf.name or "" for leaf in iter_leaves(node)]
    return min(names) if names else ""

def ladderize_tree(node: TreeNode) -> int:
    if not node.children:
        node.leaf_count = 1
        return 1

    total = 0
    for child in node.children:
        total += ladderize_tree(child)
    node.leaf_count = total
    node.children.sort(
        key=lambda child: (-child.leaf_count, descendant_min_name(child))
    )
    return total

def map_tree_leaves(root: TreeNode, fasta_ids: list[str]) -> list[dict[str, str]]:
    fasta_set = set(fasta_ids)
    versionless: dict[str, list[str]] = defaultdict(list)
    for fasta_id in fasta_ids:
        versionless[fasta_id.split(".")[0]].append(fasta_id)

    mapped: set[str] = set()
    audit: list[dict[str, str]] = []
    errors: list[str] = []

    for leaf in iter_leaves(root):
        raw_name = (leaf.name or "").strip().strip("'\"")
        candidates = [raw_name]
        if raw_name.startswith("_"):
            candidates.append(raw_name[1:])

        match = next((candidate for candidate in candidates if candidate in fasta_set), None)
        status = "exact"
        if match is None:
            for candidate in candidates:
                base = candidate.split(".")[0]
                possible = versionless.get(base, [])
                if len(possible) == 1:
                    match = possible[0]
                    status = "version-normalized"
                    break

        if match is None:
            errors.append(f"Tree leaf not found in FASTA: {raw_name}")
            audit.append({"tree_leaf": raw_name, "genome_id": "", "status": "unmatched"})
            continue
        if match in mapped:
            errors.append(f"Multiple tree leaves map to FASTA ID: {match}")
            audit.append({"tree_leaf": raw_name, "genome_id": match, "status": "duplicate"})
            continue

        mapped.add(match)
        leaf.original_name = raw_name
        leaf.name = match
        if raw_name != match and status == "exact":
            status = "sanitized-name"
        audit.append({"tree_leaf": raw_name, "genome_id": match, "status": status})

    missing = [fasta_id for fasta_id in fasta_ids if fasta_id not in mapped]
    if missing:
        errors.append("FASTA IDs missing from tree: " + ", ".join(missing))
    if errors:
        raise ValueError("; ".join(errors))
    return audit

def load_matching_tree(
    tree_file: Path,
    fasta_ids: list[str],
    keep_tree_order: bool,
) -> tuple[TreeNode, list[dict[str, str]]]:
    with Path(tree_file).open("r", encoding="utf-8", errors="replace") as handle:
        root = parse_newick(handle.read())
    audit = map_tree_leaves(root, fasta_ids)
    if not keep_tree_order:
        ladderize_tree(root)
    return root, audit

def run_tree_pipeline(
    infile: Path,
    outdir: Path,
    threads: int,
    bootstrap: int,
    force: bool,
    keep_tree_order: bool,
) -> tuple[Path, TreeNode, list[dict[str, str]]]:
    infile = Path(infile).resolve()
    outdir = Path(outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    fasta_ids = list(read_fasta_lengths(infile))
    expected_ids = set(fasta_ids)
    tree_candidates = [
        outdir / "alignment.phy.treefile",
        outdir / "alignment.phy.contree",
    ]

    if not force:
        for candidate in tree_candidates:
            if not nonempty_file(candidate):
                continue
            try:
                root, audit = load_matching_tree(candidate, fasta_ids, keep_tree_order)
                print(f"[reuse] phylogenetic tree: {candidate}")
                return candidate, root, audit
            except Exception as exc:
                print(f"[invalid cache] {candidate}: {exc}")

    mafft_out = outdir / "mafft.1.phy"
    trimal_out = outdir / "trimal.1.phy"

    if force or not fasta_ids_match(mafft_out, expected_ids):
        mafft = find_executable(["mafft"])
        run_command(
            [mafft, *MAFFT_ARGUMENTS, str(threads), str(infile)],
            "MAFFT alignment",
            stdout_path=mafft_out,
            log_path=outdir / COMMAND_LOG_NAME,
        )
    else:
        print(f"[reuse] MAFFT alignment: {mafft_out}")

    if force or not fasta_ids_match(trimal_out, expected_ids):
        trimal = find_executable(["trimal"])
        run_command(
            [
                trimal,
                "-in",
                str(mafft_out),
                "-out",
                str(trimal_out),
                "-gt",
                TRIMAL_GAP_THRESHOLD,
                "-st",
                TRIMAL_SIMILARITY_THRESHOLD,
                "-cons",
                TRIMAL_CONSERVATION,
            ],
            "trimAl filtering",
            log_path=outdir / COMMAND_LOG_NAME,
        )
    else:
        print(f"[reuse] trimAl alignment: {trimal_out}")

    iqtree = find_executable(["iqtree3", "iqtree2", "iqtree"])
    prefix = outdir / "alignment.phy"
    run_command(
        [
            iqtree,
            "-s",
            str(trimal_out),
            "-pre",
            str(prefix),
            "-m",
            IQTREE_MODEL,
            "-B",
            str(bootstrap),
            "-T",
            str(threads),
            "-redo",
        ],
        "IQ-TREE phylogenetic inference",
        log_path=outdir / COMMAND_LOG_NAME,
    )

    tree_file = outdir / "alignment.phy.treefile"
    if not nonempty_file(tree_file):
        raise FileNotFoundError(f"IQ-TREE did not create: {tree_file}")
    root, audit = load_matching_tree(tree_file, fasta_ids, keep_tree_order)
    return tree_file, root, audit

def parse_prodigal_gff(gff_file: Path, fasta_file: Path, output_tsv: Path) -> pd.DataFrame:
    fasta_lengths = read_fasta_lengths(fasta_file)
    protein_counters: dict[str, int] = defaultdict(int)
    rows: list[dict[str, object]] = []

    with Path(gff_file).open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            if not raw_line.strip() or raw_line.startswith("#"):
                continue
            fields = raw_line.rstrip("\r\n").split("\t")
            if len(fields) < 9 or fields[2] != "CDS":
                continue

            seq_id = fields[0].strip()
            start = int(fields[3])
            end = int(fields[4])
            if start > end:
                start, end = end, start
            protein_counters[seq_id] += 1
            protein_id = f"{seq_id}_{protein_counters[seq_id]}"
            seq_length = fasta_lengths.get(seq_id)
            if seq_length is None:
                raise ValueError(f"GFF sequence ID is absent from FASTA: {seq_id}")

            rows.append(
                {
                    "nucl_id": seq_id,
                    "protein": protein_id,
                    "start": start,
                    "end": end,
                    "mid": (start + end) / 2.0,
                    "nucl_length": seq_length,
                    "strand": fields[6] if fields[6] in {"+", "-"} else ".",
                }
            )

    if not rows:
        raise ValueError(f"No CDS features found in GFF: {gff_file}")
    position_df = pd.DataFrame(rows)
    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    position_df.to_csv(output_tsv, sep="\t", index=False)
    print(f"[write] corrected gene table: {output_tsv}")
    return position_df

def valid_position_table(tsv_file: Path, fasta_lengths: dict[str, int]) -> bool:
    if not nonempty_file(tsv_file):
        return False
    try:
        table = pd.read_csv(tsv_file, sep="\t")
    except Exception:
        return False
    required = {"nucl_id", "protein", "start", "end", "nucl_length", "strand"}
    if table.empty or not required.issubset(table.columns):
        return False
    if (pd.to_numeric(table["nucl_length"], errors="coerce") <= 0).any():
        return False
    if not set(table["nucl_id"]).issubset(fasta_lengths):
        return False
    return True

def valid_diamond_table(tab_file: Path) -> bool:
    if not nonempty_file(tab_file):
        return False
    try:
        first_line = Path(tab_file).open("r", encoding="utf-8", errors="replace").readline()
    except Exception:
        return False
    return len(first_line.rstrip("\r\n").split("\t")) >= len(DIAMOND_COLUMNS)

def load_diamond_table(tab_file: Path) -> pd.DataFrame:
    table = pd.read_csv(tab_file, sep="\t", header=None)
    if table.shape[1] < len(DIAMOND_COLUMNS):
        raise ValueError(
            f"DIAMOND table requires at least {len(DIAMOND_COLUMNS)} columns: {tab_file}"
        )
    table = table.iloc[:, : len(DIAMOND_COLUMNS)].copy()
    table.columns = DIAMOND_COLUMNS
    numeric_columns = [
        "identity",
        "alignment_length",
        "evalue",
        "bitscore",
    ]
    for column in numeric_columns:
        table[column] = pd.to_numeric(table[column], errors="coerce")
    valid_rows = table[numeric_columns].notna().all(axis=1)
    removed_count = int((~valid_rows).sum())
    if removed_count:
        print(f"[filter] removed {removed_count} DIAMOND rows with invalid numeric fields")
    table = table.loc[valid_rows].copy()
    return table

def prepare_genome_inputs(
    infile: Path,
    outdir: Path,
    threads: int,
    force: bool,
) -> tuple[pd.DataFrame, pd.DataFrame, Path]:
    prefix = infile.stem
    gff_file = outdir / f"{prefix}.gff"
    protein_fasta = outdir / f"{prefix}_protein.fasta"
    diamond_db = outdir / "database.dmnd"
    diamond_tab = outdir / f"{prefix}.tab"
    corrected_tsv = outdir / f"{prefix}.genes.tsv"

    if force or not (nonempty_file(gff_file) and nonempty_file(protein_fasta)):
        prodigal_cmd = prodigal_command()
        run_command(
            [
                *prodigal_cmd,
                "-i",
                str(infile),
                "-a",
                str(protein_fasta),
                "-f",
                "gff",
                "-p",
                PRODIGAL_MODE,
                "-o",
                str(gff_file),
                PRODIGAL_QUIET_FLAG,
            ],
            "Prodigal gene prediction",
            log_path=outdir / COMMAND_LOG_NAME,
        )
    else:
        print(f"[reuse] Prodigal GFF: {gff_file}")
        print(f"[reuse] Prodigal proteins: {protein_fasta}")

    diamond = None
    if force or not nonempty_file(diamond_db):
        diamond = find_executable(["diamond"])
        run_command(
            [
                diamond,
                "makedb",
                "--threads",
                str(threads),
                "--in",
                str(protein_fasta),
                "-d",
                str(diamond_db),
            ],
            "DIAMOND database construction",
            log_path=outdir / COMMAND_LOG_NAME,
        )
    else:
        print(f"[reuse] DIAMOND database: {diamond_db}")

    if force or not valid_diamond_table(diamond_tab):
        diamond = diamond or find_executable(["diamond"])
        run_command(
            [
                diamond,
                "blastp",
                "-p",
                str(threads),
                "--db",
                str(diamond_db),
                "--query",
                str(protein_fasta),
                "--evalue",
                GENOME_COMPARISON_EVALUE,
                "--outfmt",
                "6",
                *DIAMOND_OUTFMT_FIELDS,
                "-o",
                str(diamond_tab),
            ],
            "DIAMOND all-vs-all protein comparison",
            log_path=outdir / COMMAND_LOG_NAME,
        )
    else:
        print(f"[reuse] DIAMOND hits: {diamond_tab}")

    fasta_lengths = read_fasta_lengths(infile)
    if force or not valid_position_table(corrected_tsv, fasta_lengths):
        position_df = parse_prodigal_gff(gff_file, infile, corrected_tsv)
    else:
        print(f"[reuse] corrected gene table: {corrected_tsv}")
        position_df = pd.read_csv(corrected_tsv, sep="\t")

    similarity_df = load_diamond_table(diamond_tab)
    return position_df, similarity_df, corrected_tsv

def choose_adjacent_homologs(
    position_df: pd.DataFrame,
    diamond_df: pd.DataFrame,
    genome_order: list[str],
    min_identity: float,
    min_coverage: float,
) -> pd.DataFrame:
    protein_meta = position_df.set_index("protein").to_dict("index")
    order_index = {genome: index for index, genome in enumerate(genome_order)}
    best_pairs: dict[tuple[str, str], dict[str, object]] = {}

    for hit in diamond_df.itertuples(index=False):
        query = str(hit.query)
        subject = str(hit.subject)
        if query == subject or query not in protein_meta or subject not in protein_meta:
            continue

        query_meta = protein_meta[query]
        subject_meta = protein_meta[subject]
        query_genome = str(query_meta["nucl_id"])
        subject_genome = str(subject_meta["nucl_id"])
        if query_genome == subject_genome:
            continue
        if query_genome not in order_index or subject_genome not in order_index:
            continue
        if abs(order_index[query_genome] - order_index[subject_genome]) != 1:
            continue

        identity = float(hit.identity)
        if identity < min_identity:
            continue
        query_aa = max((float(query_meta["end"]) - float(query_meta["start"]) + 1) / 3.0, 1.0)
        subject_aa = max((float(subject_meta["end"]) - float(subject_meta["start"]) + 1) / 3.0, 1.0)
        alignment_length = float(hit.alignment_length)
        coverage = min(alignment_length / query_aa, alignment_length / subject_aa)
        if coverage < min_coverage:
            continue

        if order_index[query_genome] < order_index[subject_genome]:
            left_protein, right_protein = query, subject
            upper_genome, lower_genome = query_genome, subject_genome
        else:
            left_protein, right_protein = subject, query
            upper_genome, lower_genome = subject_genome, query_genome

        pair_key = (left_protein, right_protein)
        candidate = {
            "protein1": left_protein,
            "protein2": right_protein,
            "genome1": upper_genome,
            "genome2": lower_genome,
            "identity": identity,
            "coverage": coverage,
            "bitscore": float(hit.bitscore),
        }
        current = best_pairs.get(pair_key)
        if current is None or candidate["bitscore"] > current["bitscore"]:
            best_pairs[pair_key] = candidate

    grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for candidate in best_pairs.values():
        grouped[(str(candidate["genome1"]), str(candidate["genome2"]))].append(candidate)

    selected: list[dict[str, object]] = []
    for pair in sorted(grouped, key=lambda item: order_index[item[0]]):
        used_upper: set[str] = set()
        used_lower: set[str] = set()
        candidates = sorted(
            grouped[pair],
            key=lambda row: (-float(row["bitscore"]), -float(row["identity"])),
        )
        for candidate in candidates:
            protein1 = str(candidate["protein1"])
            protein2 = str(candidate["protein2"])
            if protein1 in used_upper or protein2 in used_lower:
                continue
            used_upper.add(protein1)
            used_lower.add(protein2)
            selected.append(candidate)

    return pd.DataFrame(
        selected,
        columns=[
            "protein1",
            "protein2",
            "genome1",
            "genome2",
            "identity",
            "coverage",
            "bitscore",
        ],
    )

def read_highlight_protein_file(path: Path) -> list[str]:
    proteins: list[str] = []
    with Path(path).expanduser().open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            value = line.strip()
            if not value:
                continue
            for token in re.split(r"[,;]+", value):
                token = token.strip().strip("\"'")
                if token:
                    proteins.append(token)
    return proteins

def parse_highlight_proteins(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []

    proteins: list[str] = []
    read_single_path = len(raw_values) == 1
    for raw_value in raw_values:
        value = str(raw_value).strip().strip("\"'")
        if not value:
            continue

        if value.startswith("@"):
            file_path = Path(value[1:])
            proteins.extend(read_highlight_protein_file(file_path))
            continue

        try:
            is_file = Path(value).expanduser().is_file()
        except OSError:
            is_file = False
        if read_single_path and is_file:
            proteins.extend(read_highlight_protein_file(Path(value)))
            continue

        for token in re.split(r"[,;]+", value):
            token = token.strip().strip("\"'")
            if token:
                proteins.append(token)

    return list(dict.fromkeys(proteins))

def choose_highlighted_homologs(
    target_protein: str,
    target_index: int,
    position_df: pd.DataFrame,
    diamond_df: pd.DataFrame,
    genome_order: list[str],
    min_identity: float,
    min_coverage: float,
) -> pd.DataFrame:
    protein_meta = position_df.set_index("protein").to_dict("index")
    if target_protein not in protein_meta:
        examples = ", ".join(sorted(protein_meta)[:8])
        raise ValueError(
            f"Highlighted protein was not found: {target_protein}. "
            f"Example protein IDs: {examples}"
        )

    target_meta = protein_meta[target_protein]
    target_genome = str(target_meta["nucl_id"])
    target_aa = max(
        (float(target_meta["end"]) - float(target_meta["start"]) + 1) / 3.0,
        1.0,
    )
    best_by_genome: dict[str, dict[str, object]] = {}

    for hit in diamond_df.itertuples(index=False):
        query = str(hit.query)
        subject = str(hit.subject)
        if query == target_protein:
            candidate_protein = subject
        elif subject == target_protein:
            candidate_protein = query
        else:
            continue
        if candidate_protein == target_protein or candidate_protein not in protein_meta:
            continue

        candidate_meta = protein_meta[candidate_protein]
        candidate_genome = str(candidate_meta["nucl_id"])
        if candidate_genome == target_genome:
            continue

        identity = float(hit.identity)
        if identity < min_identity:
            continue
        candidate_aa = max(
            (float(candidate_meta["end"]) - float(candidate_meta["start"]) + 1) / 3.0,
            1.0,
        )
        alignment_length = float(hit.alignment_length)
        coverage = min(alignment_length / target_aa, alignment_length / candidate_aa)
        if coverage < min_coverage:
            continue

        candidate = {
            "target_index": target_index,
            "target_protein": target_protein,
            "role": "homolog",
            "genome_id": candidate_genome,
            "protein": candidate_protein,
            "identity": identity,
            "coverage": coverage,
            "bitscore": float(hit.bitscore),
        }
        current = best_by_genome.get(candidate_genome)
        if current is None or (
            float(candidate["bitscore"]),
            float(candidate["identity"]),
            float(candidate["coverage"]),
        ) > (
            float(current["bitscore"]),
            float(current["identity"]),
            float(current["coverage"]),
        ):
            best_by_genome[candidate_genome] = candidate

    order_index = {genome: index for index, genome in enumerate(genome_order)}
    rows = [
        {
            "target_index": target_index,
            "target_protein": target_protein,
            "role": "target",
            "genome_id": target_genome,
            "protein": target_protein,
            "identity": 100.0,
            "coverage": 1.0,
            "bitscore": float("inf"),
        }
    ]
    rows.extend(best_by_genome.values())
    rows.sort(key=lambda row: order_index.get(str(row["genome_id"]), 10**9))
    return pd.DataFrame(rows)

class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        self.parent.setdefault(item, item)
        if self.parent[item] != item:
            self.parent[item] = self.find(self.parent[item])
        return self.parent[item]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            if left_root < right_root:
                self.parent[right_root] = left_root
            else:
                self.parent[left_root] = right_root

def build_gene_colors(position_df: pd.DataFrame, homolog_df: pd.DataFrame) -> dict[str, tuple[float, float, float]]:
    union_find = UnionFind()
    for row in homolog_df.itertuples(index=False):
        union_find.union(str(row.protein1), str(row.protein2))

    groups: dict[str, list[str]] = defaultdict(list)
    for protein in sorted(union_find.parent):
        groups[union_find.find(protein)].append(protein)

    ordered_groups = sorted(groups.values(), key=lambda group: (-len(group), min(group)))
    base_palette = list(plt.get_cmap("tab20").colors) + list(plt.get_cmap("Set3").colors)
    protein_colors: dict[str, tuple[float, float, float]] = {}
    for index, group in enumerate(ordered_groups):
        if index < len(base_palette):
            color = base_palette[index]
        else:
            hue = (index * 0.61803398875) % 1.0
            color = matplotlib.colors.hsv_to_rgb((hue, 0.55, 0.82))
        for protein in group:
            protein_colors[protein] = tuple(color[:3])

    for protein in position_df["protein"]:
        protein_colors.setdefault(str(protein), (0.78, 0.80, 0.82))
    return protein_colors

def nice_scale(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = 0
    fraction = float(value)
    while fraction >= 10.0:
        fraction /= 10.0
        exponent += 1
    while fraction < 1.0:
        fraction *= 10.0
        exponent -= 1
    if fraction <= 1:
        nice_fraction = 1
    elif fraction <= 2:
        nice_fraction = 2
    elif fraction <= 5:
        nice_fraction = 5
    else:
        nice_fraction = 10
    return nice_fraction * (10**exponent)

def assign_tree_coordinates(
    root: TreeNode,
    y_by_name: dict[str, float],
) -> tuple[dict[int, float], dict[int, float], float]:
    has_branch_lengths = any(
        node.branch_length is not None for node in iter_nodes(root) if node is not root
    )
    x_positions: dict[int, float] = {id(root): 0.0}
    y_positions: dict[int, float] = {}

    def assign_x(node: TreeNode) -> None:
        parent_x = x_positions[id(node)]
        for child in node.children:
            if has_branch_lengths:
                step = max(float(child.branch_length or 0.0), 0.0)
            else:
                step = 1.0
            x_positions[id(child)] = parent_x + step
            assign_x(child)

    def assign_y(node: TreeNode) -> float:
        if not node.children:
            y_positions[id(node)] = y_by_name[str(node.name)]
            return y_positions[id(node)]
        child_y = [assign_y(child) for child in node.children]
        y_positions[id(node)] = (min(child_y) + max(child_y)) / 2.0
        return y_positions[id(node)]

    assign_x(root)
    assign_y(root)
    max_depth = max(x_positions[id(leaf)] for leaf in iter_leaves(root))
    if max_depth <= 0:
        max_depth = 1.0
    return x_positions, y_positions, max_depth

def draw_tree_panel(
    ax,
    root: TreeNode,
    y_by_name: dict[str, float],
    show_support: float,
) -> None:
    x_positions, y_positions, max_depth = assign_tree_coordinates(root, y_by_name)
    guide_color = "#d8dee4"
    branch_color = "#263238"

    for node in iter_nodes(root):
        if not node.children:
            continue
        node_x = x_positions[id(node)]
        child_ys = [y_positions[id(child)] for child in node.children]
        ax.plot(
            [node_x, node_x],
            [min(child_ys), max(child_ys)],
            color=branch_color,
            linewidth=0.85,
            zorder=3,
        )
        for child in node.children:
            child_x = x_positions[id(child)]
            child_y = y_positions[id(child)]
            ax.plot(
                [node_x, child_x],
                [child_y, child_y],
                color=branch_color,
                linewidth=0.85,
                zorder=3,
            )
            if child.children and child.support is not None and child.support >= show_support:
                label_x = child_x - 0.015 * max_depth
                ax.text(
                    label_x,
                    child_y - 0.08,
                    f"{child.support:g}",
                    ha="right",
                    va="bottom",
                    fontsize=5.5,
                    color="#5f6b73",
                )

    label_x = max_depth * 1.04
    for leaf in iter_leaves(root):
        leaf_x = x_positions[id(leaf)]
        leaf_y = y_positions[id(leaf)]
        ax.plot(
            [leaf_x, max_depth],
            [leaf_y, leaf_y],
            color=guide_color,
            linewidth=0.45,
            linestyle=":",
            zorder=1,
        )
        ax.text(
            label_x,
            leaf_y,
            str(leaf.name),
            ha="left",
            va="center",
            fontsize=7.2,
            color="#111111",
            clip_on=False,
        )

    scale_length = nice_scale(max_depth / 5.0)
    scale_y = max(y_by_name.values()) + 0.55
    ax.plot([0, scale_length], [scale_y, scale_y], color=branch_color, linewidth=1.0)
    ax.plot([0, 0], [scale_y - 0.06, scale_y + 0.06], color=branch_color, linewidth=1.0)
    ax.plot(
        [scale_length, scale_length],
        [scale_y - 0.06, scale_y + 0.06],
        color=branch_color,
        linewidth=1.0,
    )
    ax.text(
        scale_length / 2,
        scale_y + 0.12,
        f"{scale_length:g}",
        ha="center",
        va="top",
        fontsize=6,
        color="#37474f",
    )

    ax.set_xlim(-0.02 * max_depth, max_depth * 1.72)
    ax.set_ylim(max(y_by_name.values()) + 0.85, -0.65)
    ax.set_title("Maximum-likelihood phylogeny", loc="left", fontsize=9, pad=8)
    ax.axis("off")

def gene_polygon(start: float, end: float, y: float, strand: str, height: float, max_length: float):
    width = max(end - start, 1.0)
    head = min(max(width * 0.28, max_length * 0.0012), max_length * 0.006)
    top = y - height / 2
    bottom = y + height / 2

    if strand == "-":
        if width <= head * 1.4:
            return [(end, top), (start, y), (end, bottom)]
        return [
            (end, top),
            (start + head, top),
            (start, y),
            (start + head, bottom),
            (end, bottom),
        ]

    if width <= head * 1.4:
        return [(start, top), (end, y), (start, bottom)]
    return [
        (start, top),
        (end - head, top),
        (end, y),
        (end - head, bottom),
        (start, bottom),
    ]

def draw_tree_genome_figure(
    root: TreeNode,
    position_df: pd.DataFrame,
    diamond_df: pd.DataFrame,
    fasta_lengths: dict[str, int],
    output_prefix: Path,
    min_identity: float,
    min_coverage: float,
    show_support: float,
    highlighted_df: pd.DataFrame | None = None,
) -> tuple[Path, Path, Path, int]:
    genome_order = [str(leaf.name) for leaf in iter_leaves(root)]
    y_by_name = {genome: float(index) for index, genome in enumerate(genome_order)}
    missing = [genome for genome in genome_order if genome not in fasta_lengths]
    if missing:
        raise ValueError("Tree genomes absent from FASTA: " + ", ".join(missing))

    homolog_df = choose_adjacent_homologs(
        position_df,
        diamond_df,
        genome_order,
        min_identity=min_identity,
        min_coverage=min_coverage,
    )
    protein_colors = build_gene_colors(position_df, homolog_df)
    protein_rows = position_df.set_index("protein").to_dict("index")
    highlight_records: dict[str, list[dict[str, object]]] = defaultdict(list)
    target_colors: dict[int, tuple[float, float, float]] = {}
    homolog_colors: dict[int, tuple[float, float, float]] = {}
    if highlighted_df is not None and not highlighted_df.empty:
        target_palette = list(plt.get_cmap("tab10").colors) + list(
            plt.get_cmap("Dark2").colors
        )
        for target_index in sorted(
            int(value) for value in highlighted_df["target_index"].unique()
        ):
            base_color = tuple(target_palette[target_index % len(target_palette)][:3])
            target_colors[target_index] = base_color
            homolog_colors[target_index] = tuple(
                channel + (1.0 - channel) * 0.52 for channel in base_color
            )
        for row in highlighted_df.itertuples(index=False):
            highlight_records[str(row.protein)].append(
                {
                    "target_index": int(row.target_index),
                    "target_protein": str(row.target_protein),
                    "role": str(row.role),
                }
            )

    genome_count = len(genome_order)
    max_length = float(max(fasta_lengths.values()))
    figure_height = max(6.2, genome_count * 0.52 + 1.7)
    fig, (tree_ax, genome_ax) = plt.subplots(
        1,
        2,
        figsize=(17.5, figure_height),
        gridspec_kw={"width_ratios": [0.34, 0.66], "wspace": 0.025},
    )
    fig.patch.set_facecolor("white")

    draw_tree_panel(tree_ax, root, y_by_name, show_support=show_support)

    identity_cmap = LinearSegmentedColormap.from_list(
        "protein_identity",
        ["#c8d5df", "#78a6c8", "#3a9d8f", "#e0b34f", "#d56b3e"],
    )
    identity_norm = Normalize(vmin=min_identity, vmax=100.0)
    gene_height = 0.25

    for hit in homolog_df.itertuples(index=False):
        upper = protein_rows[str(hit.protein1)]
        lower = protein_rows[str(hit.protein2)]
        y1 = y_by_name[str(hit.genome1)]
        y2 = y_by_name[str(hit.genome2)]
        polygon = patches.Polygon(
            [
                (float(upper["start"]), y1 + gene_height / 2),
                (float(upper["end"]), y1 + gene_height / 2),
                (float(lower["end"]), y2 - gene_height / 2),
                (float(lower["start"]), y2 - gene_height / 2),
            ],
            closed=True,
            facecolor=identity_cmap(identity_norm(float(hit.identity))),
            edgecolor="none",
            alpha=0.22,
            zorder=1,
            rasterized=True,
        )
        genome_ax.add_patch(polygon)

    for genome in genome_order:
        y = y_by_name[genome]
        genome_ax.plot(
            [0, fasta_lengths[genome]],
            [y, y],
            color="#36454f",
            linewidth=0.9,
            zorder=2,
        )

    for row in position_df.itertuples(index=False):
        genome = str(row.nucl_id)
        if genome not in y_by_name:
            continue
        protein = str(row.protein)
        assignments = sorted(
            highlight_records.get(protein, []),
            key=lambda item: (item["role"] != "target", int(item["target_index"])),
        )
        primary_assignment = assignments[0] if assignments else None
        if primary_assignment is not None and primary_assignment["role"] == "target":
            target_index = int(primary_assignment["target_index"])
            facecolor = target_colors[target_index]
            edgecolor = tuple(channel * 0.55 for channel in target_colors[target_index])
            linewidth = 1.15
            zorder = 5
        elif primary_assignment is not None:
            target_index = int(primary_assignment["target_index"])
            facecolor = homolog_colors[target_index]
            edgecolor = target_colors[target_index]
            linewidth = 0.95
            zorder = 5
        else:
            facecolor = protein_colors[protein]
            edgecolor = "#455a64"
            linewidth = 0.28
            zorder = 3
        polygon = patches.Polygon(
            gene_polygon(
                float(row.start),
                float(row.end),
                y_by_name[genome],
                str(row.strand),
                gene_height,
                max_length,
            ),
            closed=True,
            facecolor=facecolor,
            edgecolor=edgecolor,
            linewidth=linewidth,
            zorder=zorder,
        )
        genome_ax.add_patch(polygon)

    if highlighted_df is not None and not highlighted_df.empty:
        for protein, assignments in sorted(highlight_records.items()):
            assignments = sorted(
                assignments,
                key=lambda item: (item["role"] != "target", int(item["target_index"])),
            )
            meta = protein_rows[protein]
            genome = str(meta["nucl_id"])
            target_numbers = "/".join(
                f"T{int(item['target_index']) + 1}"
                for item in sorted(assignments, key=lambda value: int(value["target_index"]))
            )
            is_target = any(item["role"] == "target" for item in assignments)
            label = (
                f"{target_numbers} target: {protein}"
                if is_target
                else f"{target_numbers}: {protein}"
            )
            primary_index = int(assignments[0]["target_index"])
            text_color = target_colors[primary_index]
            genome_ax.annotate(
                label,
                xy=((float(meta["start"]) + float(meta["end"])) / 2.0, y_by_name[genome]),
                xytext=(0, -9 - (primary_index % 3) * 7),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=5.7 if is_target else 5.1,
                fontweight="bold" if is_target else "normal",
                color=text_color,
                bbox={
                    "boxstyle": "round,pad=0.12",
                    "facecolor": "white",
                    "edgecolor": "none",
                    "alpha": 0.78,
                },
                zorder=7,
            )

    tick_step = nice_scale(max_length / 5.0)
    ticks: list[float] = []
    tick = 0.0
    while tick <= max_length * 1.001:
        ticks.append(tick)
        tick += tick_step
    genome_ax.set_xticks(ticks)
    genome_ax.set_xticklabels([f"{value / 1000:g}" for value in ticks], fontsize=7)
    genome_ax.set_xlabel("Genome position (kb)", fontsize=8)
    genome_ax.set_xlim(0, max_length * 1.02)
    genome_ax.set_ylim(genome_count - 0.15, -0.65)
    genome_ax.set_yticks([])
    genome_ax.grid(axis="x", color="#e8ecef", linewidth=0.55, zorder=0)
    genome_ax.spines["top"].set_visible(False)
    genome_ax.spines["right"].set_visible(False)
    genome_ax.spines["left"].set_visible(False)
    genome_ax.spines["bottom"].set_color("#60717b")
    title = f"Genome organization and adjacent-genome homologs (n={len(homolog_df)})"
    if highlighted_df is not None and not highlighted_df.empty:
        targets = (
            highlighted_df[["target_index", "target_protein"]]
            .drop_duplicates()
            .sort_values("target_index")
        )
        target_summary = "; ".join(
            f"T{int(row.target_index) + 1}={row.target_protein}"
            for row in targets.itertuples(index=False)
        )
        title += f"\nHighlighted targets: {target_summary}"
    genome_ax.set_title(
        title,
        loc="left",
        fontsize=9,
        pad=8,
    )

    colorbar_axis = genome_ax.inset_axes([0.72, 1.015, 0.25, 0.025])
    colorbar = fig.colorbar(
        plt.cm.ScalarMappable(norm=identity_norm, cmap=identity_cmap),
        cax=colorbar_axis,
        orientation="horizontal",
    )
    colorbar.ax.tick_params(labelsize=5.5, length=2, pad=1)
    colorbar.set_label("Protein identity (%)", fontsize=6, labelpad=1)

    fig.subplots_adjust(left=0.025, right=0.985, top=0.92, bottom=0.085)
    png_file = Path(f"{output_prefix}.png")
    pdf_file = Path(f"{output_prefix}.pdf")
    svg_file = Path(f"{output_prefix}.svg")
    fig.savefig(png_file, dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(pdf_file, bbox_inches="tight", facecolor="white")
    fig.savefig(svg_file, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return png_file, pdf_file, svg_file, len(homolog_df)

def write_leaf_audit(
    root: TreeNode,
    fasta_lengths: dict[str, int],
    position_df: pd.DataFrame,
    audit_file: Path,
) -> None:
    cds_counts = position_df.groupby("nucl_id").size().to_dict()
    rows = []
    for plot_index, leaf in enumerate(iter_leaves(root), start=1):
        genome_id = str(leaf.name)
        rows.append(
            {
                "plot_index_top_to_bottom": plot_index,
                "tree_leaf_original": leaf.original_name or genome_id,
                "genome_id": genome_id,
                "genome_length_nt": fasta_lengths[genome_id],
                "cds_count": int(cds_counts.get(genome_id, 0)),
            }
        )
    pd.DataFrame(rows).to_csv(audit_file, sep="\t", index=False)
    print(f"[write] tree/genome order audit: {audit_file}")

def extract_accessions_by_keyword(
    keyword: str,
    result_tsv: Path,
    taxa_file: Path,
    output_file: Path,
) -> Path:
    ordered_patterns: list[str] = []
    seen: set[str] = set()

    def add_pattern(accession: str) -> None:
        accession = accession.strip()
        if not accession:
            return
        base = accession.split(".")[0]
        pattern = f"{re.escape(base)}(\\.[0-9]+)?"
        if pattern not in seen:
            seen.add(pattern)
            ordered_patterns.append(pattern)

    with Path(result_tsv).open("r", encoding="utf-8", errors="replace") as handle:
        reader = csv.reader(handle, delimiter="\t")
        next(reader, None)
        for row in reader:
            if row and any(keyword.lower() in cell.lower() for cell in row):
                add_pattern(row[0])

    with Path(taxa_file).open("r", encoding="utf-8", errors="replace") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for row in reader:
            if row and any(keyword.lower() in cell.lower() for cell in row):
                add_pattern(row[-1])

    if not ordered_patterns:
        raise ValueError(f"No sequence identifiers matched family keyword: {keyword}")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text("\n".join(ordered_patterns) + "\n", encoding="utf-8")
    print(f"[write] accession patterns: {output_file} ({len(ordered_patterns)} IDs)")
    return output_file

def extract_and_merge_sequences(
    accession_file: Path,
    contigs_fasta: Path,
    database_fasta: Path,
    output_fasta: Path,
    threads: int = 32,
) -> Path:
    seqkit = find_executable(["seqkit"])
    temp_contigs = output_fasta.parent / "temp_contigs.fasta"
    temp_database = output_fasta.parent / "temp_database.fasta"
    merged_temp = output_fasta.parent / "merged_temp.fasta"

    run_command(
        [
            seqkit,
            *SEQKIT_GREP_ARGUMENTS,
            "-j",
            str(max(1, int(threads))),
            "-f",
            str(accession_file),
            str(contigs_fasta),
            "-o",
            str(temp_contigs),
        ],
        "extract sample sequences",
        log_path=output_fasta.parent / COMMAND_LOG_NAME,
    )
    run_command(
        [
            seqkit,
            *SEQKIT_GREP_ARGUMENTS,
            "-j",
            str(max(1, int(threads))),
            "-f",
            str(accession_file),
            str(database_fasta),
            "-o",
            str(temp_database),
        ],
        "extract database sequences",
        log_path=output_fasta.parent / COMMAND_LOG_NAME,
    )

    with merged_temp.open("wb") as output_handle:
        for source in [temp_contigs, temp_database]:
            if nonempty_file(source):
                with source.open("rb") as input_handle:
                    shutil.copyfileobj(input_handle, output_handle)

    run_command(
        [
            seqkit,
            *SEQKIT_RMDUP_ARGUMENTS,
            "-j",
            str(max(1, int(threads))),
            "-o",
            str(output_fasta),
            str(merged_temp),
        ],
        "remove duplicate sequence IDs",
        log_path=output_fasta.parent / COMMAND_LOG_NAME,
    )
    for temp_file in [temp_contigs, temp_database, merged_temp]:
        temp_file.unlink(missing_ok=True)
    return output_fasta

def require_directory(path: Path, label: str) -> Path:
    directory = Path(path).expanduser().resolve()
    if not directory.is_dir():
        raise FileNotFoundError(f"{label} does not exist or is not a directory: {directory}")
    return directory

def require_input_file(path: Path, label: str) -> Path:
    input_file = Path(path).expanduser().resolve()
    if not nonempty_file(input_file):
        raise FileNotFoundError(f"{label} does not exist or is empty: {input_file}")
    return input_file

def resolve_output_file(path: Path, base_directory: Path) -> Path:
    output_file = Path(path).expanduser()
    if not output_file.is_absolute():
        output_file = base_directory / output_file
    output_file = output_file.resolve()
    output_file.parent.mkdir(parents=True, exist_ok=True)
    return output_file

def run_new_tree_subcommand(args):
    outdir = Path(args.outdir).expanduser().resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    print(f"[output] {outdir}")
    print("[cache] Existing valid files are reused unless --force is specified")

    if args.infile is not None:
        infile = require_input_file(args.infile, "Tree input FASTA")
    else:
        classify_out = require_directory(args.classify_out, "Classification output directory")
        data_path = require_directory(args.data_path, "Virus database directory")
        family_id = str(args.family_id)
        result_file = require_input_file(
            classify_out / CLASSIFY_FINAL_RESULT_NAME,
            "Classification result",
        )
        taxa_file = require_input_file(data_path / DATABASE_TAXA_NAME, "Database taxonomy")
        contigs_fasta = require_input_file(
            classify_out / CLASSIFY_CONTIGS_FASTA_NAME,
            "Classification nucleotide input",
        )
        database_fasta = require_input_file(
            data_path / DATABASE_FASTA_NAME,
            "Database nucleotide FASTA",
        )
        accession_file = outdir / f"{family_id}_sequences_id.txt"
        infile = outdir / f"{family_id}_sequences.fasta"
        if args.force or not nonempty_file(accession_file):
            extract_accessions_by_keyword(
                family_id,
                result_file,
                taxa_file,
                accession_file,
            )
        else:
            print(f"[reuse] accession patterns: {accession_file}")
        if args.force or not nonempty_file(infile):
            extract_and_merge_sequences(
                accession_file,
                contigs_fasta,
                database_fasta,
                infile,
                threads=max(1, args.threads),
            )
        else:
            print(f"[reuse] extracted FASTA: {infile}")

    if not nonempty_file(infile):
        raise FileNotFoundError(f"Input FASTA does not exist or is empty: {infile}")

    fasta_lengths = read_fasta_lengths(infile)
    print(
        f"[input] {len(fasta_lengths)} genomes; "
        f"{min(fasta_lengths.values())}-{max(fasta_lengths.values())} nt"
    )

    tree_file, root, _ = run_tree_pipeline(
        infile=infile,
        outdir=outdir,
        threads=max(1, args.threads),
        bootstrap=max(1, args.bootstrap),
        force=args.force,
        keep_tree_order=args.keep_tree_order,
    )
    position_df, diamond_df, corrected_tsv = prepare_genome_inputs(
        infile=infile,
        outdir=outdir,
        threads=max(1, args.threads),
        force=args.force,
    )

    audit_file = outdir / "tree_leaf_order.tsv"
    write_leaf_audit(root, fasta_lengths, position_df, audit_file)

    highlighted_df = None
    if args.highlight_protein:
        highlight_proteins = parse_highlight_proteins(args.highlight_protein)
        if not highlight_proteins:
            raise ValueError("--highlight_protein did not contain any protein IDs")
        highlight_frames = []
        for target_index, target_protein in enumerate(highlight_proteins):
            target_frame = choose_highlighted_homologs(
                target_protein=target_protein,
                target_index=target_index,
                position_df=position_df,
                diamond_df=diamond_df,
                genome_order=[str(leaf.name) for leaf in iter_leaves(root)],
                min_identity=max(0.0, min(100.0, args.min_identity)),
                min_coverage=max(0.0, min(1.0, args.min_coverage)),
            )
            highlight_frames.append(target_frame)
            print(
                f"[highlight] T{target_index + 1} {target_protein}: "
                f"{max(len(target_frame) - 1, 0)} best homolog candidates"
            )
        highlighted_df = pd.concat(highlight_frames, ignore_index=True)
        safe_proteins = "__".join(
            re.sub(r"[^A-Za-z0-9._-]+", "_", protein)
            for protein in highlight_proteins
        )
        output_prefix = outdir / f"tree_genome_comparison.highlight_{safe_proteins}"
    else:
        output_prefix = outdir / "tree_genome_comparison"

    png_file = Path(f"{output_prefix}.png")
    pdf_file = Path(f"{output_prefix}.pdf")
    svg_file = Path(f"{output_prefix}.svg")
    if (
        not (args.force or args.redraw)
        and nonempty_file(png_file)
        and nonempty_file(pdf_file)
        and nonempty_file(svg_file)
    ):
        print(f"[reuse] combined figure: {png_file}")
        print(f"[reuse] combined figure: {pdf_file}")
        print(f"[reuse] combined figure: {svg_file}")
    else:
        png_file, pdf_file, svg_file, homolog_count = draw_tree_genome_figure(
            root=root,
            position_df=position_df,
            diamond_df=diamond_df,
            fasta_lengths=fasta_lengths,
            output_prefix=output_prefix,
            min_identity=max(0.0, min(100.0, args.min_identity)),
            min_coverage=max(0.0, min(1.0, args.min_coverage)),
            show_support=args.show_support,
            highlighted_df=highlighted_df,
        )
        print(f"[write] combined PNG: {png_file}")
        print(f"[write] combined PDF: {pdf_file}")
        print(f"[write] combined SVG: {svg_file}")
        print(f"[summary] selected adjacent-genome homolog links: {homolog_count}")

    print(f"[tree] {tree_file}")
    print(f"[genes] {corrected_tsv}")
    print(f"[order] {audit_file}")

DEFAULT_IDENTIFY = "identification_result_score.csv"
DEFAULT_FASTA = "contigs.faa"
DEFAULT_SELF = "sample_self.tsv"
DEFAULT_DB_HITS = "diamond_result.tsv"
DEFAULT_NODES = "final_node.csv"

FEATURE_OUTPUT = "cluster_feature_orfs_candidates.csv"
FEATURE_INFORMATION_OUTPUT = "cluster_feature_orfs_Information.csv"
HGT_OUTPUT = "cluster_hgt_orf_candidates.csv"
HGT_INFORMATION_OUTPUT = "cluster_hgt_orf_Information.csv"
ORF_FAMILY_MEMBERS_OUTPUT = "orf_family_members.csv"
HGT_COMBO_INFORMATION_OUTPUT = "cluster_hgt_orf_combo_Information.csv"
SUMMARY_OUTPUT = "cluster_orf_analysis_summary.md"

FEATURE_COLUMNS = [
    "Cluster_ID", "Anchor_Rank", "Anchor_Taxon", "Cluster_Contig_Count",
    "ORF_Family_ID", "Representative_ORF_ID", "Representative_ORF_Length_AA",
    "Family_ORF_Count_Global", "Cluster_ORF_Count", "Carrier_Contig_Count",
    "Presence_Rate_Pct", "Anchor_Reference_Node_Count", "Anchor_Reference_Hit_Count",
    "Anchor_Reference_Hit_Rate_Pct", "Member_ORF_IDs", "Carrier_Contig_IDs",
]

HGT_COLUMNS = [
    "Target_Cluster_ID", "Source_Cluster_ID", "Target_Anchor_Rank",
    "Target_Anchor_Taxon", "Source_Anchor_Rank", "Source_Anchor_Taxon",
    "ORF_Family_ID", "Target_Cluster_Contig_Count", "Source_Cluster_Contig_Count",
    "Target_Presence_Rate_Pct", "Source_Presence_Rate_Pct",
    "Target_Anchor_Reference_Node_Count", "Target_Anchor_Reference_Hit_Count",
    "Target_Anchor_Reference_Hit_Rate_Pct", "Direct_ORF_Pair_Count",
    "Direct_Pair_Low_Identity_Min_Pct", "Direct_Pair_Low_Identity_Median_Pct",
    "Direct_Pair_Low_Identity_Max_Pct", "Direct_Pair_Low_Query_Coverage_Min_Pct",
    "Direct_Pair_Low_Query_Coverage_Median_Pct", "Direct_Pair_Low_Query_Coverage_Max_Pct",
    "Target_ORF_IDs", "Source_ORF_IDs", "Direct_ORF_Pairs",
]

FEATURE_INFORMATION_COLUMNS = FEATURE_COLUMNS + [
    "Pass_Min_Cluster_Size", "Pass_Feature_Presence",
    "Pass_Anchor_Reference_Available", "Pass_Anchor_Hit_Rate",
    "Is_Feature_Candidate", "Exclusion_Reasons",
]

HGT_INFORMATION_COLUMNS = HGT_COLUMNS + [
    "Pass_Target_Min_Cluster_Size", "Pass_Source_Min_Cluster_Size",
    "Pass_Source_Presence", "Pass_Target_Anchor_Reference_Available",
    "Pass_Target_Anchor_Hit_Rate", "Has_Direct_Reciprocal_ORF_Pair",
    "Is_HGT_Candidate", "Exclusion_Reasons",
]

ORF_FAMILY_MEMBER_COLUMNS = [
    "ORF_Family_ID", "Representative_ORF_ID", "Member_ORF_ID",
    "Contig_ID", "Member_ORF_Length_AA",
]

@dataclass(frozen=True)
class OrfMeta:
    root: str
    length_aa: int
    partial: str

@dataclass(frozen=True)
class DirectedHit:
    pident: float
    qcov: float
    mismatch: float

@dataclass(frozen=True)
class ReciprocalEdge:
    left: str
    right: str
    low_identity: float
    low_qcov: float

class OrfUnionFind:
    def __init__(self, items: Iterable[str]):
        self.parent = {item: item for item in items}

    def find(self, item: str) -> str:
        parent = self.parent[item]
        while parent != self.parent[parent]:
            self.parent[parent] = self.parent[self.parent[parent]]
            parent = self.parent[parent]
        self.parent[item] = parent
        return parent

    def union(self, first: str, second: str) -> None:
        root_first = self.find(first)
        root_second = self.find(second)
        if root_first == root_second:
            return
        if root_first > root_second:
            root_first, root_second = root_second, root_first
        self.parent[root_second] = root_first

def canonical_test_root(value: str) -> str:
    return re.sub(r"_\d+$", "", str(value).strip())

def canonical_db_root(value: str) -> str:
    value = canonical_test_root(value)
    return value.split(".", 1)[0]

def clean_frame(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    for column in result.columns:
        result[column] = result[column].fillna("").astype(str).str.strip()
    return result

def require_columns(frame: pd.DataFrame, columns: Sequence[str], path: Path) -> None:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")

def read_fasta_metadata(path: Path) -> Dict[str, OrfMeta]:
    metadata: Dict[str, OrfMeta] = {}
    current_id: Optional[str] = None
    current_root = ""
    current_partial = "NA"
    sequence_length = 0

    def finish() -> None:
        nonlocal current_id, sequence_length
        if current_id is None:
            return
        if current_id in metadata:
            raise ValueError(f"Duplicate ORF ID in {path}: {current_id}")
        metadata[current_id] = OrfMeta(
            root=current_root,
            length_aa=sequence_length,
            partial=current_partial,
        )

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                finish()
                header = line[1:]
                current_id = header.split()[0]
                current_root = canonical_test_root(current_id)
                match = re.search(r"(?:^|;)partial=([^;\s]+)", header)
                current_partial = match.group(1) if match else "NA"
                sequence_length = 0
            else:
                if current_id is None:
                    raise ValueError(f"Sequence data appears before a FASTA header in {path}")
                sequence_length += len(line)
    finish()
    if not metadata:
        raise ValueError(f"No FASTA records found in {path}")
    return metadata

def read_identification(path: Path) -> Tuple[pd.DataFrame, Dict[str, Set[str]], Dict[str, Dict[str, str]], List[str]]:
    frame = clean_frame(pd.read_csv(path, dtype=str))
    require_columns(frame, ["seqid", "Cluster_ID", "Anchor_Rank", "Anchor_Taxon"], path)
    if frame["seqid"].duplicated().any():
        duplicated = frame.loc[frame["seqid"].duplicated(), "seqid"].head(5).tolist()
        raise ValueError(f"Duplicate seqid in {path}: {duplicated}")

    clusters: Dict[str, Set[str]] = defaultdict(set)
    cluster_meta: Dict[str, Dict[str, str]] = {}
    warnings: List[str] = []
    for row in frame.itertuples(index=False):
        seqid = str(row.seqid).strip()
        cluster = str(row.Cluster_ID).strip()
        clusters[cluster].add(seqid)
        rank = str(row.Anchor_Rank).strip()
        taxon = str(row.Anchor_Taxon).strip()
        if cluster not in cluster_meta:
            cluster_meta[cluster] = {"Anchor_Rank": rank, "Anchor_Taxon": taxon}
        elif cluster_meta[cluster] != {"Anchor_Rank": rank, "Anchor_Taxon": taxon}:
            warnings.append(f"Cluster {cluster} has inconsistent Anchor_Rank/Anchor_Taxon values")
    return frame, dict(clusters), cluster_meta, warnings

def read_directed_hits(
    path: Path,
    allowed_queries: Optional[Set[str]] = None,
    allowed_subjects: Optional[Set[str]] = None,
) -> Tuple[Dict[Tuple[str, str], DirectedHit], int, int]:
    frame = pd.read_csv(path, sep="\t", header=None, dtype=str)
    if frame.shape[1] < 7:
        raise ValueError(f"{path} must contain at least 7 tab-separated columns")
    frame = frame.iloc[:, :7].copy()
    frame.columns = ["qseqid", "sseqid", "qlen", "qstart", "qend", "mismatch", "pident"]
    for column in ["qlen", "qstart", "qend", "mismatch", "pident"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    invalid = frame[["qlen", "qstart", "qend", "pident"]].isna().any(axis=1)
    invalid = invalid | frame["qlen"].le(0).fillna(True)
    invalid_count = int(invalid.sum())
    frame = frame.loc[~invalid].copy()
    frame["qcov"] = ((frame["qend"] - frame["qstart"]).abs() + 1.0) / frame["qlen"] * 100.0
    frame["qseqid"] = frame["qseqid"].astype(str).str.strip().str.split().str[0]
    frame["sseqid"] = frame["sseqid"].astype(str).str.strip().str.split().str[0]
    if allowed_queries is not None:
        frame = frame.loc[frame["qseqid"].isin(allowed_queries)].copy()
    if allowed_subjects is not None:
        frame = frame.loc[frame["sseqid"].isin(allowed_subjects)].copy()

    frame = frame.sort_values(
        ["qseqid", "sseqid", "pident", "qcov", "mismatch"],
        ascending=[True, True, False, False, True],
        kind="mergesort",
    )
    duplicate_count = int(frame.duplicated(["qseqid", "sseqid"]).sum())
    frame = frame.drop_duplicates(["qseqid", "sseqid"], keep="first")
    hits: Dict[Tuple[str, str], DirectedHit] = {}
    for row in frame.itertuples(index=False):
        hits[(row.qseqid, row.sseqid)] = DirectedHit(
            pident=float(row.pident),
            qcov=float(row.qcov),
            mismatch=float(row.mismatch) if not pd.isna(row.mismatch) else math.inf,
        )
    return hits, invalid_count, duplicate_count

def build_orf_families(
    complete_orfs: Set[str],
    hits: Mapping[Tuple[str, str], DirectedHit],
    min_identity: float,
    min_qcov: float,
) -> Tuple[Dict[str, str], Dict[str, List[str]], List[ReciprocalEdge]]:
    union_find = OrfUnionFind(sorted(complete_orfs))
    edges: List[ReciprocalEdge] = []
    for (query, subject), forward in hits.items():
        if query >= subject:
            continue
        reverse = hits.get((subject, query))
        if reverse is None:
            continue
        low_identity = min(forward.pident, reverse.pident)
        low_qcov = min(forward.qcov, reverse.qcov)
        if low_identity >= min_identity and low_qcov >= min_qcov:
            union_find.union(query, subject)
            edges.append(ReciprocalEdge(query, subject, low_identity, low_qcov))

    components: MutableMapping[str, List[str]] = defaultdict(list)
    for orf_id in sorted(complete_orfs):
        components[union_find.find(orf_id)].append(orf_id)
    ordered_components = sorted((sorted(members) for members in components.values()), key=lambda members: members[0])
    family_members: Dict[str, List[str]] = {}
    family_of: Dict[str, str] = {}
    for index, members in enumerate(ordered_components, start=1):
        family_id = f"ORFFAM_{index:06d}"
        family_members[family_id] = members
        for member in members:
            family_of[member] = family_id
    return family_of, family_members, edges

def read_database_nodes(path: Path) -> Tuple[pd.DataFrame, Dict[str, Dict[str, str]], List[str]]:
    frame = clean_frame(pd.read_csv(path, dtype=str))
    require_columns(frame, ["seqid", "Attribute"], path)
    database = frame.loc[frame["Attribute"].str.lower().eq("database")].copy()
    if database.empty:
        raise ValueError(f"No Attribute=database nodes found in {path}")
    database["db_root"] = database["seqid"].map(canonical_db_root)
    duplicate_roots = database.loc[database["db_root"].duplicated(), "db_root"].tolist()
    warnings: List[str] = []
    if duplicate_roots:
        warnings.append(f"final_node.csv contains duplicate canonical database roots: {sorted(set(duplicate_roots))[:10]}")
    node_map: Dict[str, Dict[str, str]] = {}
    for row in database.to_dict("records"):
        node_map[row["db_root"]] = row
    return database, node_map, warnings

def choose_representative(members: Sequence[str], metadata: Mapping[str, OrfMeta]) -> str:
    return sorted(members, key=lambda value: (-metadata[value].length_aa, value))[0]

def cluster_sort_key(value: str) -> Tuple[int, object]:
    try:
        return (0, int(value))
    except ValueError:
        return (1, value)

def optional_round(value: Optional[float], digits: int = 4) -> object:
    return "NA" if value is None else round(value, digits)

def semicolon(values: Iterable[str]) -> str:
    return ";".join(sorted(set(values)))

def split_semicolon(value: object) -> Set[str]:
    return {item.strip() for item in str(value).split(";") if item.strip()}

def parse_orf_id(orf_id: str) -> Tuple[str, int]:
    match = re.fullmatch(r"(.+)_(\d+)", orf_id)
    if match is None:
        raise ValueError(
            f"Cannot determine contig and ORF number from ID: {orf_id!r}; "
            "expected an ID ending in _<integer>."
        )
    return match.group(1), int(match.group(2))

def consecutive_orf_runs(orfs: Iterable[str]) -> List[List[str]]:
    """Return maximal runs of at least three consecutively numbered ORFs."""
    by_index = {parse_orf_id(orf_id)[1]: orf_id for orf_id in orfs}
    runs: List[List[str]] = []
    current: List[str] = []
    previous: Optional[int] = None
    for index in sorted(by_index):
        if previous is None or index == previous + 1:
            current.append(by_index[index])
        else:
            if current:
                runs.append(current)
            current = [by_index[index]]
        previous = index
    if current:
        runs.append(current)
    return [run for run in runs if len(run) >= 3]

def parse_hgt_direct_pairs(
    row: Mapping[str, object],
    row_number: int,
) -> Iterable[Tuple[str, str]]:
    """Yield validated Target/Source ORF pairs from one HGT information row."""
    target_orfs = split_semicolon(row["Target_ORF_IDs"])
    source_orfs = split_semicolon(row["Source_ORF_IDs"])
    for raw_pair in split_semicolon(row["Direct_ORF_Pairs"]):
        try:
            target_orf, source_orf = raw_pair.split("<->", 1)
        except ValueError as error:
            raise ValueError(f"Row {row_number}: invalid Direct_ORF_Pairs entry {raw_pair!r}") from error
        target_orf = target_orf.strip()
        source_orf = source_orf.strip()
        if target_orf not in target_orfs or source_orf not in source_orfs:
            raise ValueError(
                f"Row {row_number}: direct pair {raw_pair!r} is inconsistent with "
                "Target_ORF_IDs or Source_ORF_IDs."
            )
        yield target_orf, source_orf

def build_hgt_combo_information(frame: pd.DataFrame) -> Tuple[pd.DataFrame, int]:
    """Return original HGT rows grouped into order-independent contiguous ORF combinations."""
    evidence: MutableMapping[
        Tuple[str, str, str, str], MutableMapping[Tuple[str, str], Set[int]]
    ] = defaultdict(lambda: defaultdict(set))
    for row_index, row in enumerate(frame.to_dict("records")):
        target_cluster = str(row["Target_Cluster_ID"]).strip()
        source_cluster = str(row["Source_Cluster_ID"]).strip()
        for target_orf, source_orf in parse_hgt_direct_pairs(row, row_index + 2):
            target_contig, _ = parse_orf_id(target_orf)
            source_contig, _ = parse_orf_id(source_orf)
            evidence[(target_cluster, source_cluster, target_contig, source_contig)][
                (target_orf, source_orf)
            ].add(row_index)

    combinations: List[Set[int]] = []
    for _, pairs_to_rows in sorted(evidence.items()):
        pairs = set(pairs_to_rows)
        target_runs = consecutive_orf_runs(target for target, _ in pairs)
        source_runs = consecutive_orf_runs(source for _, source in pairs)
        for target_run in target_runs:
            target_set = set(target_run)
            for source_run in source_runs:
                source_set = set(source_run)
                candidate_pairs = {
                    pair for pair in pairs if pair[0] in target_set and pair[1] in source_set
                }
                for combo_target_run in consecutive_orf_runs(target for target, _ in candidate_pairs):
                    combo_target_set = set(combo_target_run)
                    for combo_source_run in consecutive_orf_runs(source for _, source in candidate_pairs):
                        combo_source_set = set(combo_source_run)
                        combo_pairs = {
                            pair
                            for pair in candidate_pairs
                            if pair[0] in combo_target_set and pair[1] in combo_source_set
                        }
                        combo_targets = {target for target, _ in combo_pairs}
                        combo_sources = {source for _, source in combo_pairs}
                        if len(combo_targets) < 3 or len(combo_sources) < 3:
                            continue
                        combinations.append(
                            {row_index for pair in combo_pairs for row_index in pairs_to_rows[pair]}
                        )

    output_rows: List[Dict[str, object]] = []
    for combo_index, row_indices in enumerate(combinations, start=1):
        for row_index in sorted(row_indices):
            output_rows.append({"Combo": f"Combo{combo_index}", **frame.iloc[row_index].to_dict()})
    return pd.DataFrame(output_rows, columns=["Combo", *frame.columns]), len(combinations)

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def run_find_orf_analysis(args: argparse.Namespace) -> Dict[str, object]:
    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "identify": input_dir / DEFAULT_IDENTIFY,
        "fasta": input_dir / DEFAULT_FASTA,
        "self_hits": input_dir / DEFAULT_SELF,
        "db_hits": input_dir / DEFAULT_DB_HITS,
        "nodes": input_dir / DEFAULT_NODES,
    }
    for label, path in paths.items():
        if not path.exists():
            raise FileNotFoundError(f"Missing {label} input: {path}")

    identify, clusters, cluster_meta, warnings = read_identification(paths["identify"])
    root_to_cluster = {
        seqid: cluster
        for cluster, seqids in clusters.items()
        for seqid in seqids
    }
    orf_metadata = read_fasta_metadata(paths["fasta"])
    identify_seqids = set(identify["seqid"])
    fasta_roots = {meta.root for meta in orf_metadata.values()}
    missing_fasta_roots = sorted(identify_seqids - fasta_roots)
    if missing_fasta_roots:
        warnings.append(f"{len(missing_fasta_roots)} identify contigs are absent from the ORF FASTA")

    complete_orfs = {
        orf_id
        for orf_id, meta in orf_metadata.items()
        if meta.partial == "00" and meta.root in identify_seqids
    }
    complete_roots = {orf_metadata[orf_id].root for orf_id in complete_orfs}
    no_complete_orf_contigs = sorted(identify_seqids - complete_roots)

    self_hits, self_invalid, self_duplicates = read_directed_hits(
        paths["self_hits"], allowed_queries=complete_orfs, allowed_subjects=complete_orfs
    )
    family_of, family_members, reciprocal_edges = build_orf_families(
        complete_orfs, self_hits, args.identity, args.query_coverage
    )
    family_member_rows: List[Dict[str, object]] = []
    for family, members in sorted(family_members.items()):
        representative = choose_representative(members, orf_metadata)
        for member in members:
            meta = orf_metadata[member]
            family_member_rows.append(
                {
                    "ORF_Family_ID": family,
                    "Representative_ORF_ID": representative,
                    "Member_ORF_ID": member,
                    "Contig_ID": meta.root,
                    "Member_ORF_Length_AA": meta.length_aa,
                }
            )

    _, db_nodes, node_warnings = read_database_nodes(paths["nodes"])
    warnings.extend(node_warnings)
    final_node_ids = set(clean_frame(pd.read_csv(paths["nodes"], dtype=str))["seqid"])
    missing_node_test = sorted(identify_seqids - final_node_ids)
    if missing_node_test:
        warnings.append(
            f"{len(missing_node_test)} identify test contigs are absent from final_node.csv; "
            "they were retained because Cluster membership comes from the identify result"
        )

    db_roots = set(db_nodes)
    db_hits, db_invalid, db_duplicates = read_directed_hits(
        paths["db_hits"], allowed_queries=complete_orfs
    )
    orf_db_hits: Dict[str, Set[str]] = defaultdict(set)
    unmapped_db_subjects: Set[str] = set()
    for (query, subject), hit in db_hits.items():
        db_root = canonical_db_root(subject)
        if db_root not in db_roots:
            unmapped_db_subjects.add(db_root)
            continue
        if hit.pident >= args.identity and hit.qcov >= args.query_coverage:
            orf_db_hits[query].add(db_root)
    if unmapped_db_subjects:
        warnings.append(
            f"{len(unmapped_db_subjects)} database subjects from diamond_result.tsv do not map to final_node.csv"
        )

    cluster_size = {cluster: len(seqids) for cluster, seqids in clusters.items()}
    cluster_orf_members: MutableMapping[Tuple[str, str], List[str]] = defaultdict(list)
    cluster_carriers: MutableMapping[Tuple[str, str], Set[str]] = defaultdict(set)
    for orf_id in complete_orfs:
        root = orf_metadata[orf_id].root
        cluster = root_to_cluster.get(root)
        if cluster is None:
            continue
        family = family_of[orf_id]
        cluster_orf_members[(family, cluster)].append(orf_id)
        cluster_carriers[(family, cluster)].add(root)

    cluster_anchor_refs: Dict[str, Optional[Set[str]]] = {}
    for cluster, meta in cluster_meta.items():
        rank = meta["Anchor_Rank"]
        taxon = meta["Anchor_Taxon"]
        if rank == "Unclassified" or taxon == "Unclassified":
            cluster_anchor_refs[cluster] = None
            continue
        refs = {
            db_root
            for db_root, row in db_nodes.items()
            if str(row.get(rank, "")).strip() == taxon
        }
        cluster_anchor_refs[cluster] = refs
        if not refs:
            warnings.append(f"Cluster {cluster} has no network-visible reference nodes for {rank}={taxon}")

    def reference_stats(family: str, cluster: str) -> Tuple[Optional[int], Optional[int], Optional[float]]:
        references = cluster_anchor_refs.get(cluster)
        if not references:
            return None, None, None
        hit_nodes: Set[str] = set()
        for orf_id in cluster_orf_members.get((family, cluster), []):
            hit_nodes.update(orf_db_hits.get(orf_id, set()).intersection(references))
        hit_count = len(hit_nodes)
        return len(references), hit_count, hit_count / len(references) * 100.0

    feature_information_rows: List[Dict[str, object]] = []
    feature_rows: List[Dict[str, object]] = []
    for (family, cluster), members in sorted(
        cluster_orf_members.items(), key=lambda item: (cluster_sort_key(item[0][1]), item[0][0])
    ):
        carrier_count = len(cluster_carriers[(family, cluster)])
        presence = carrier_count / cluster_size[cluster] * 100.0
        ref_total, ref_hit, ref_rate = reference_stats(family, cluster)
        representative = choose_representative(family_members[family], orf_metadata)
        meta = cluster_meta[cluster]
        pass_min_cluster = cluster_size[cluster] >= args.min_cluster_contigs
        pass_presence = presence >= args.feature_presence
        pass_reference_available = ref_rate is not None
        pass_reference_rate = ref_rate is not None and ref_rate <= args.max_anchor_hit_rate
        is_candidate = pass_min_cluster and pass_presence and pass_reference_rate
        exclusion_reasons = []
        if not pass_min_cluster:
            exclusion_reasons.append(f"Cluster_Contig_Count<{args.min_cluster_contigs}")
        if not pass_presence:
            exclusion_reasons.append(f"Presence_Rate_Pct<{args.feature_presence:g}")
        if not pass_reference_available:
            exclusion_reasons.append("Anchor_Reference_Unavailable")
        elif not pass_reference_rate:
            exclusion_reasons.append(f"Anchor_Reference_Hit_Rate_Pct>{args.max_anchor_hit_rate:g}")
        base_row = {
            "Cluster_ID": cluster,
            "Anchor_Rank": meta["Anchor_Rank"],
            "Anchor_Taxon": meta["Anchor_Taxon"],
            "Cluster_Contig_Count": cluster_size[cluster],
            "ORF_Family_ID": family,
            "Representative_ORF_ID": representative,
            "Representative_ORF_Length_AA": orf_metadata[representative].length_aa,
            "Family_ORF_Count_Global": len(family_members[family]),
            "Cluster_ORF_Count": len(members),
            "Carrier_Contig_Count": carrier_count,
            "Presence_Rate_Pct": round(presence, 4),
            "Anchor_Reference_Node_Count": ref_total if ref_total is not None else "NA",
            "Anchor_Reference_Hit_Count": ref_hit if ref_hit is not None else "NA",
            "Anchor_Reference_Hit_Rate_Pct": optional_round(ref_rate),
            "Member_ORF_IDs": semicolon(members),
            "Carrier_Contig_IDs": semicolon(cluster_carriers[(family, cluster)]),
        }
        information_row = dict(base_row)
        information_row.update(
            {
                "Pass_Min_Cluster_Size": pass_min_cluster,
                "Pass_Feature_Presence": pass_presence,
                "Pass_Anchor_Reference_Available": pass_reference_available,
                "Pass_Anchor_Hit_Rate": pass_reference_rate,
                "Is_Feature_Candidate": is_candidate,
                "Exclusion_Reasons": ";".join(exclusion_reasons),
            }
        )
        feature_information_rows.append(information_row)
        if is_candidate:
            feature_rows.append({column: base_row[column] for column in FEATURE_COLUMNS})

    cross_edges: MutableMapping[Tuple[str, str, str], List[Tuple[str, str, float, float]]] = defaultdict(list)
    for edge in reciprocal_edges:
        left_cluster = root_to_cluster.get(orf_metadata[edge.left].root)
        right_cluster = root_to_cluster.get(orf_metadata[edge.right].root)
        if left_cluster is None or right_cluster is None or left_cluster == right_cluster:
            continue
        first, second = sorted((left_cluster, right_cluster), key=cluster_sort_key)
        cross_edges[(family_of[edge.left], first, second)].append(
            (edge.left, edge.right, edge.low_identity, edge.low_qcov)
        )

    hgt_information_rows: List[Dict[str, object]] = []
    hgt_rows: List[Dict[str, object]] = []
    for (family, first, second), evidence in sorted(
        cross_edges.items(), key=lambda item: (item[0][0], cluster_sort_key(item[0][1]), cluster_sort_key(item[0][2]))
    ):
        for target, source in ((first, second), (second, first)):
            target_refs, target_hits, target_rate = reference_stats(family, target)
            source_presence = len(cluster_carriers[(family, source)]) / cluster_size[source] * 100.0
            target_presence = len(cluster_carriers[(family, target)]) / cluster_size[target] * 100.0
            oriented_pairs = []
            identities = []
            coverages = []
            for left, right, low_identity, low_qcov in evidence:
                left_root = orf_metadata[left].root
                left_cluster = root_to_cluster[left_root]
                if left_cluster == target:
                    oriented_pairs.append(f"{left}<->{right}")
                else:
                    oriented_pairs.append(f"{right}<->{left}")
                identities.append(low_identity)
                coverages.append(low_qcov)
            target_meta = cluster_meta[target]
            source_meta = cluster_meta[source]
            target_members = cluster_orf_members[(family, target)]
            source_members = cluster_orf_members[(family, source)]
            pass_target_min_cluster = cluster_size[target] >= args.min_cluster_contigs
            pass_source_min_cluster = cluster_size[source] >= args.min_cluster_contigs
            pass_source_presence = source_presence >= args.source_presence
            pass_reference_available = target_rate is not None
            pass_reference_rate = target_rate is not None and target_rate <= args.max_anchor_hit_rate
            is_candidate = (
                pass_target_min_cluster
                and pass_source_min_cluster
                and pass_source_presence
                and pass_reference_rate
            )
            exclusion_reasons = []
            if not pass_target_min_cluster:
                exclusion_reasons.append(f"Target_Cluster_Contig_Count<{args.min_cluster_contigs}")
            if not pass_source_min_cluster:
                exclusion_reasons.append(f"Source_Cluster_Contig_Count<{args.min_cluster_contigs}")
            if not pass_source_presence:
                exclusion_reasons.append(f"Source_Presence_Rate_Pct<{args.source_presence:g}")
            if not pass_reference_available:
                exclusion_reasons.append("Target_Anchor_Reference_Unavailable")
            elif not pass_reference_rate:
                exclusion_reasons.append(
                    f"Target_Anchor_Reference_Hit_Rate_Pct>{args.max_anchor_hit_rate:g}"
                )
            base_row = {
                "Target_Cluster_ID": target,
                "Source_Cluster_ID": source,
                "Target_Anchor_Rank": target_meta["Anchor_Rank"],
                "Target_Anchor_Taxon": target_meta["Anchor_Taxon"],
                "Source_Anchor_Rank": source_meta["Anchor_Rank"],
                "Source_Anchor_Taxon": source_meta["Anchor_Taxon"],
                "ORF_Family_ID": family,
                "Target_Cluster_Contig_Count": cluster_size[target],
                "Source_Cluster_Contig_Count": cluster_size[source],
                "Target_Presence_Rate_Pct": round(target_presence, 4),
                "Source_Presence_Rate_Pct": round(source_presence, 4),
                "Target_Anchor_Reference_Node_Count": target_refs if target_refs is not None else "NA",
                "Target_Anchor_Reference_Hit_Count": target_hits if target_hits is not None else "NA",
                "Target_Anchor_Reference_Hit_Rate_Pct": optional_round(target_rate),
                "Direct_ORF_Pair_Count": len(evidence),
                "Direct_Pair_Low_Identity_Min_Pct": round(min(identities), 4),
                "Direct_Pair_Low_Identity_Median_Pct": round(median(identities), 4),
                "Direct_Pair_Low_Identity_Max_Pct": round(max(identities), 4),
                "Direct_Pair_Low_Query_Coverage_Min_Pct": round(min(coverages), 4),
                "Direct_Pair_Low_Query_Coverage_Median_Pct": round(median(coverages), 4),
                "Direct_Pair_Low_Query_Coverage_Max_Pct": round(max(coverages), 4),
                "Target_ORF_IDs": semicolon(target_members),
                "Source_ORF_IDs": semicolon(source_members),
                "Direct_ORF_Pairs": ";".join(sorted(set(oriented_pairs))),
            }
            information_row = dict(base_row)
            information_row.update(
                {
                    "Pass_Target_Min_Cluster_Size": pass_target_min_cluster,
                    "Pass_Source_Min_Cluster_Size": pass_source_min_cluster,
                    "Pass_Source_Presence": pass_source_presence,
                    "Pass_Target_Anchor_Reference_Available": pass_reference_available,
                    "Pass_Target_Anchor_Hit_Rate": pass_reference_rate,
                    "Has_Direct_Reciprocal_ORF_Pair": True,
                    "Is_HGT_Candidate": is_candidate,
                    "Exclusion_Reasons": ";".join(exclusion_reasons),
                }
            )
            hgt_information_rows.append(information_row)
            if is_candidate:
                hgt_rows.append({column: base_row[column] for column in HGT_COLUMNS})

    feature_path = output_dir / FEATURE_OUTPUT
    feature_information_path = output_dir / FEATURE_INFORMATION_OUTPUT
    hgt_path = output_dir / HGT_OUTPUT
    hgt_information_path = output_dir / HGT_INFORMATION_OUTPUT
    family_members_path = output_dir / ORF_FAMILY_MEMBERS_OUTPUT
    hgt_combo_information_path = output_dir / HGT_COMBO_INFORMATION_OUTPUT
    summary_path = output_dir / SUMMARY_OUTPUT
    pd.DataFrame(feature_rows, columns=FEATURE_COLUMNS).to_csv(feature_path, index=False)
    pd.DataFrame(feature_information_rows, columns=FEATURE_INFORMATION_COLUMNS).to_csv(
        feature_information_path, index=False
    )
    pd.DataFrame(hgt_rows, columns=HGT_COLUMNS).to_csv(hgt_path, index=False)
    hgt_information_frame = pd.DataFrame(hgt_information_rows, columns=HGT_INFORMATION_COLUMNS)
    hgt_information_frame.to_csv(hgt_information_path, index=False)
    hgt_combo_information_frame, hgt_combo_count = build_hgt_combo_information(hgt_information_frame)
    hgt_combo_information_frame.to_csv(hgt_combo_information_path, index=False)
    pd.DataFrame(family_member_rows, columns=ORF_FAMILY_MEMBER_COLUMNS).to_csv(
        family_members_path, index=False
    )

    input_lines = []
    for label, path in paths.items():
        input_lines.append(f"- `{label}`: `{path.name}`; bytes={path.stat().st_size}; sha256=`{sha256(path)}`")
    summary = render_summary(
        args=args,
        input_lines=input_lines,
        identify_count=len(identify),
        cluster_count=len(clusters),
        fasta_orf_count=len(orf_metadata),
        complete_orf_count=len(complete_orfs),
        no_complete_orf_contigs=len(no_complete_orf_contigs),
        self_hit_count=len(self_hits),
        reciprocal_edge_count=len(reciprocal_edges),
        family_count=len(family_members),
        db_node_count=len(db_nodes),
        db_hit_count=len(db_hits),
        feature_information_count=len(feature_information_rows),
        feature_count=len(feature_rows),
        hgt_information_count=len(hgt_information_rows),
        hgt_count=len(hgt_rows),
        family_member_count=len(family_member_rows),
        hgt_combo_count=hgt_combo_count,
        hgt_combo_row_count=len(hgt_combo_information_frame),
        warnings=warnings,
        self_invalid=self_invalid,
        self_duplicates=self_duplicates,
        db_invalid=db_invalid,
        db_duplicates=db_duplicates,
        missing_node_test=len(missing_node_test),
    )
    summary_path.write_text(summary, encoding="utf-8")

    return {
        "feature_path": feature_path,
        "feature_information_path": feature_information_path,
        "hgt_path": hgt_path,
        "hgt_information_path": hgt_information_path,
        "family_members_path": family_members_path,
        "hgt_combo_information_path": hgt_combo_information_path,
        "summary_path": summary_path,
        "feature_information_count": len(feature_information_rows),
        "feature_count": len(feature_rows),
        "hgt_information_count": len(hgt_information_rows),
        "hgt_count": len(hgt_rows),
        "family_member_count": len(family_member_rows),
        "hgt_combo_count": hgt_combo_count,
        "hgt_combo_row_count": len(hgt_combo_information_frame),
        "warnings": warnings,
    }

def render_summary(
    *,
    args: argparse.Namespace,
    input_lines: Sequence[str],
    identify_count: int,
    cluster_count: int,
    fasta_orf_count: int,
    complete_orf_count: int,
    no_complete_orf_contigs: int,
    self_hit_count: int,
    reciprocal_edge_count: int,
    family_count: int,
    db_node_count: int,
    db_hit_count: int,
    feature_information_count: int,
    feature_count: int,
    hgt_information_count: int,
    hgt_count: int,
    family_member_count: int,
    hgt_combo_count: int,
    hgt_combo_row_count: int,
    warnings: Sequence[str],
    self_invalid: int,
    self_duplicates: int,
    db_invalid: int,
    db_duplicates: int,
    missing_node_test: int,
) -> str:
    warning_lines = "\n".join(f"- {warning}" for warning in sorted(set(warnings))) or "- None"
    input_block = "\n".join(input_lines)
    return f"""# Cluster-ORF Analysis Summary

Generated at: {datetime.now().astimezone().isoformat(timespec='seconds')}

## Filtering Parameters

- Minimum reciprocal ORF-family identity: {args.identity:.2f}%
- Minimum reciprocal ORF-family query coverage: {args.query_coverage:.2f}%
- Feature-cluster presence threshold: >= {args.feature_presence:.2f}%
- Source-cluster presence threshold: >= {args.source_presence:.2f}%
- Maximum Anchor reference hit rate: <= {args.max_anchor_hit_rate:.2f}%
- Minimum cluster contig count: {args.min_cluster_contigs}
- Complete ORFs: only `partial=00`
- Presence-rate denominator: all test contigs in the cluster

## Input Files

{input_block}

## Scale Statistics

- Test contigs in identify results: {identify_count}
- Clusters: {cluster_count}
- ORFs in FASTA: {fasta_orf_count}
- Complete ORFs: {complete_orf_count}
- Test contigs without complete ORFs: {no_complete_orf_contigs}
- Filtered self hits: {self_hit_count}
- Reciprocal ORF edges passing thresholds: {reciprocal_edge_count}
- ORF families: {family_count}
- Network-visible database nodes in final_node.csv: {db_node_count}
- Filtered test-to-database records: {db_hit_count}
- Complete feature-ORF records before candidate filtering: {feature_information_count}
- Feature candidates: {feature_count}
- Complete cross-cluster records before candidate filtering: {hgt_information_count}
- Cross-cluster candidates: {hgt_count}
- ORF-family member records: {family_member_count}
- ORF combinations: {hgt_combo_count} combos, {hgt_combo_row_count} source HGT rows

## Data Quality

- Invalid self-hit rows: {self_invalid}
- Duplicate self-hit directions: {self_duplicates}
- Invalid database-hit rows: {db_invalid}
- Duplicate database-hit directions: {db_duplicates}
- Identify contigs absent from final_node.csv: {missing_node_test}

Warnings:
{warning_lines}

## Interpretation

The denominator of `Anchor_Reference_Hit_Rate_Pct` is the number of network-visible database nodes in `final_node.csv` whose classification column exactly matches the cluster's `Anchor_Taxon`; it is not the proportion of the complete virus database.

A cross-cluster result requires at least one direct reciprocal ORF pair between the Target Cluster and Source Cluster. It is an HGT/recombination candidate, not a confirmed event. The analysis does not perform functional annotation, breakpoint detection, phylogenetic analysis, or genome synteny validation, so candidate ORFs are not treated as biologically proven priority ORFs.

## `cluster_feature_orfs_Information.csv` Column Definitions

| Column | Meaning |
|---|---|
| `Cluster_ID` | Final cluster identifier from the identify result. |
| `Anchor_Rank` | Taxonomic rank used as the cluster anchor. |
| `Anchor_Taxon` | Taxon name at the anchor rank. |
| `Cluster_Contig_Count` | Number of test contigs in the cluster and the presence-rate denominator. |
| `ORF_Family_ID` | Connected-component identifier for reciprocal edges passing the identity and query-coverage thresholds. |
| `Representative_ORF_ID` | Longest complete ORF in the family; lexicographically smallest ID breaks ties. |
| `Representative_ORF_Length_AA` | Amino-acid length of the representative ORF. |
| `Family_ORF_Count_Global` | Total number of complete ORFs from the family across all test clusters. |
| `Cluster_ORF_Count` | Number of family ORFs in the current cluster. |
| `Carrier_Contig_Count` | Number of distinct contigs in the cluster carrying at least one family ORF. |
| `Presence_Rate_Pct` | `Carrier_Contig_Count / Cluster_Contig_Count * 100`. |
| `Anchor_Reference_Node_Count` | Network-visible reference nodes for the current Anchor in `final_node.csv`; `NA` when unavailable. |
| `Anchor_Reference_Hit_Count` | Distinct Anchor reference nodes reliably hit by family members in the cluster. |
| `Anchor_Reference_Hit_Rate_Pct` | `Anchor_Reference_Hit_Count / Anchor_Reference_Node_Count * 100`. |
| `Member_ORF_IDs` | Complete ORF IDs from the family in the current cluster, separated by semicolons. |
| `Carrier_Contig_IDs` | Cluster contig IDs carrying the family, separated by semicolons. |
| `Pass_Min_Cluster_Size` | Whether the cluster meets the minimum contig-count threshold. |
| `Pass_Feature_Presence` | Whether `Presence_Rate_Pct` meets the feature-ORF presence threshold. |
| `Pass_Anchor_Reference_Available` | Whether a network-visible reference set exists for the current Anchor. |
| `Pass_Anchor_Hit_Rate` | Whether the Anchor reference hit rate is at or below the configured maximum. |
| `Is_Feature_Candidate` | Whether all feature-candidate conditions pass. |
| `Exclusion_Reasons` | Reasons the row was excluded; multiple reasons are separated by semicolons. |

## `cluster_hgt_orf_Information.csv` Column Definitions

| Column | Meaning |
|---|---|
| `Target_Cluster_ID` | Target cluster whose low Anchor reference hit rate is being evaluated. |
| `Source_Cluster_ID` | Candidate source cluster with direct reciprocal ORF pairs to the Target Cluster. |
| `Target_Anchor_Rank` / `Target_Anchor_Taxon` | Anchor rank and taxon for the Target Cluster. |
| `Source_Anchor_Rank` / `Source_Anchor_Taxon` | Anchor rank and taxon for the Source Cluster. |
| `ORF_Family_ID` | Complete ORF family shared by the two clusters. |
| `Target_Cluster_Contig_Count` | Number of test contigs in the Target Cluster. |
| `Source_Cluster_Contig_Count` | Number of test contigs in the Source Cluster. |
| `Target_Presence_Rate_Pct` | Family presence rate in the Target Cluster, calculated by contig. |
| `Source_Presence_Rate_Pct` | Family presence rate in the Source Cluster, calculated by contig. |
| `Target_Anchor_Reference_Node_Count` | Network-visible reference-node count for the Target Anchor. |
| `Target_Anchor_Reference_Hit_Count` | Distinct Target Anchor reference nodes hit by family members. |
| `Target_Anchor_Reference_Hit_Rate_Pct` | Target reference hit count divided by the Target Anchor reference-node count. |
| `Direct_ORF_Pair_Count` | Number of direct ORF pairs meeting the reciprocal thresholds. |
| `Direct_Pair_Low_Identity_Min_Pct` | Minimum of the lower directional identity across direct ORF pairs. |
| `Direct_Pair_Low_Identity_Median_Pct` | Median of the lower directional identity across direct ORF pairs. |
| `Direct_Pair_Low_Identity_Max_Pct` | Maximum of the lower directional identity across direct ORF pairs. |
| `Direct_Pair_Low_Query_Coverage_Min_Pct` | Minimum of the lower directional query coverage across direct ORF pairs. |
| `Direct_Pair_Low_Query_Coverage_Median_Pct` | Median of the lower directional query coverage across direct ORF pairs. |
| `Direct_Pair_Low_Query_Coverage_Max_Pct` | Maximum of the lower directional query coverage across direct ORF pairs. |
| `Target_ORF_IDs` | Complete family ORF IDs in the Target Cluster. |
| `Source_ORF_IDs` | Complete family ORF IDs in the Source Cluster. |
| `Direct_ORF_Pairs` | Direct reciprocal pairs in `TargetORF<->SourceORF` format. |
| `Pass_Target_Min_Cluster_Size` | Whether the Target Cluster meets the minimum contig count. |
| `Pass_Source_Min_Cluster_Size` | Whether the Source Cluster meets the minimum contig count. |
| `Pass_Source_Presence` | Whether the Source Cluster presence rate meets the threshold. |
| `Pass_Target_Anchor_Reference_Available` | Whether a usable Target Anchor reference set exists. |
| `Pass_Target_Anchor_Hit_Rate` | Whether the Target Anchor reference hit rate is at or below the maximum. |
| `Has_Direct_Reciprocal_ORF_Pair` | Whether a direct reciprocal ORF pair exists; all rows in this complete table are `True`. |
| `Is_HGT_Candidate` | Whether all cross-cluster candidate conditions pass. |
| `Exclusion_Reasons` | Reasons the row was excluded; multiple reasons are separated by semicolons. |

## Current Output Files

- `cli.py`: ACVirus command-line source code.
- `contigs.faa`: Test proteins predicted by Prodigal.
- `contigs_Length.txt`: Amino-acid length for each ORF.
- `sample.dmnd`: DIAMOND database built from `contigs.faa`.
- `diamond_result.tsv`: Raw test-ORF-to-reference-ORF DIAMOND hits.
- `sample_self.tsv`: Raw test-ORF all-versus-all hits, including self hits.
- `orf_family_members.csv`: Representative, member, contig, and amino-acid length for each complete ORF family.
- `cluster_hgt_orf_combo_Information.csv`: Cross-cluster combinations containing at least three adjacent ORFs, retaining the original HGT information columns and marking each combination in the first column as `Combo`.
- `diamond_pre_deal.tsv` / `sample_self_pre_deal.tsv`: Preprocessed records with ORF queries collapsed to contigs and replaced by total ORF lengths for each contig.
- `result_pre.txt` / `sample_self_result_pre.txt`: Best reference result for each query contig.
- `network.tsv` / `network_self.tsv`: Aggregated test-to-reference and test-to-test contig networks.
- `network_self_cleaned.tsv`: Test network with self edges removed and undirected duplicates collapsed.
- `medium_result.csv`: Best-reference and taxonomy results; `final_result.tsv`: taxonomy-only results.
- `final_result_with_confidence.tsv`: Confidence results for each taxonomic rank.
- `final_network.csv`: Merged network; `Coverage(%)` is the aggregated effective contig-match ratio, not ORF query coverage.
- `final_node.csv`: Network-node attributes; database nodes are the network-visible reference nodes.
- `intermediate_high_res.csv` / `subnode.txt` / `sub.csv`: High-resolution partitions and secondary clustering intermediates from identify.
- `identification_result_score.csv`: Final clusters, anchors, and novelty scores.
"""

ACVIRUS_VERSION = "ACVirus v1.4"
COMMAND_LOG_NAME = "external_commands.jsonl"
TERMINAL_SILENT_TOOLS = {"prodigal", "diamond"}

PRODIGAL_MODE = "meta"
PRODIGAL_QUIET_FLAG = "-q"
PRODIGAL_ARGUMENTS = ("-p", PRODIGAL_MODE, "-f", "gff", PRODIGAL_QUIET_FLAG)

DIAMOND_EVALUE = "0.00001"
GENOME_COMPARISON_EVALUE = "1e-5"
DIAMOND_COLUMNS = [
    "query",
    "subject",
    "identity",
    "alignment_length",
    "mismatch",
    "gapopen",
    "qstart",
    "qend",
    "sstart",
    "send",
    "evalue",
    "bitscore",
]
DIAMOND_OUTFMT_FIELDS = [
    "qseqid",
    "sseqid",
    "pident",
    "length",
    "mismatch",
    "gapopen",
    "qstart",
    "qend",
    "sstart",
    "send",
    "evalue",
    "bitscore",
]

MAFFT_ARGUMENTS = ("--auto", "--thread")
TRIMAL_GAP_THRESHOLD = "0.8"
TRIMAL_SIMILARITY_THRESHOLD = "0.005"
TRIMAL_CONSERVATION = "60"
IQTREE_MODEL = "MFP"
LEGACY_GENOME_THREADS = 32

SEQKIT_GREP_ARGUMENTS = ("grep", "-n", "-r")
SEQKIT_RMDUP_ARGUMENTS = ("rmdup",)

TOOL_VERSION_ARGUMENTS = {
    "diamond": ("--version",),
    "prodigal": ("-v",),
    "seqkit": ("version",),
    "mafft": ("--version",),
    "trimal": ("-version",),
    "iqtree": ("-version",),
    "iqtree2": ("-version",),
    "iqtree3": ("-version",),
}

NETWORK_LAYOUT_PARAMETERS = (
    (2_000_000, (2.0, 0.2, 2.0, 0.6, 0.01, 0)),
    (10_000_000, (4.0, 1.0, 1.5, 0.6, 0.01, 0)),
    (50_000_000, (8.0, 3.0, 1.0, 0.6, 0.01, 0)),
    (None, (10.0, 5.0, 0.5, 0.6, 0.01, 0)),
)

DEFAULT_DRAW_DEGREE_THRESHOLD = 0
DEFAULT_DRAW_TOP_N = 20
DEFAULT_TAXA_COLOR = "Family"
DEFAULT_CLASSIFY_OUT = Path("result")
DEFAULT_DATA_PATH = Path("virus_db")
DEFAULT_IDENTIFY_OUTPUT = Path("identification_result_score.csv")
DEFAULT_THREADS = 32
DEFAULT_TREE_THREADS = DEFAULT_THREADS
DEFAULT_TREE_BOOTSTRAP = 1000
DEFAULT_TREE_MIN_IDENTITY = 20.0
DEFAULT_TREE_MIN_COVERAGE = 0.50
DEFAULT_TREE_SHOW_SUPPORT = 70.0

CLASSIFY_CONTIGS_FASTA_NAME = "contigs.fna"
CLASSIFY_FINAL_NETWORK_NAME = "final_network.csv"
CLASSIFY_FINAL_NODE_NAME = "final_node.csv"
CLASSIFY_FINAL_RESULT_NAME = "final_result.tsv"
CLASSIFY_CONFIDENCE_NAME = "final_result_with_confidence.tsv"
DATABASE_TAXA_NAME = "taxa.txt"
DATABASE_FASTA_NAME = "all_virus.fna"
DATABASE_MIN_COVERAGE_NAME = "taxon_min_coverage.csv"

MATPLOTLIB_RCPARAMS = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans", "sans-serif"],
    "font.size": 7,
    "pdf.fonttype": 42,
    "svg.fonttype": "none",
}

def configure_matplotlib() -> None:
    matplotlib.rcParams.update(MATPLOTLIB_RCPARAMS)

configure_matplotlib()

def add_threads_argument(command_parser: argparse.ArgumentParser) -> None:
    command_parser.add_argument(
        "-t",
        "--threads",
        type=int,
        default=DEFAULT_THREADS,
        metavar="N",
        help=f"Threads for supported external tools (default: {DEFAULT_THREADS})",
    )

def main():
    parser = argparse.ArgumentParser(
        prog="ACVirus",
        description="Virus database management",
    )
    parser.add_argument("-v", "--version", action="version", version=ACVIRUS_VERSION)
    subparsers = parser.add_subparsers(dest="subcommand", title="subcommands")

    db_parser = subparsers.add_parser("create_db", help="Create/Update virus database")
    db_parser.add_argument("--dbpath", required=True, type=Path, help="Database path")
    db_parser.add_argument("--vmr", type=Path, help="VMR Excel file path (Download mode)")
    db_parser.add_argument(
        "--dbtaxa",
        type=Path,
        help="Custom taxa.txt (Custom mode, requires --dbfna)",
    )
    db_parser.add_argument(
        "--dbfna",
        type=Path,
        help="Custom all_virus.fna (Custom mode, requires --dbtaxa)",
    )
    db_parser.add_argument("--restart", action="store_true", help="Resume mode")
    add_threads_argument(db_parser)

    classify_parser = subparsers.add_parser(
        "classify",
        help="Perform classification analysis",
    )
    classify_parser.add_argument("--contigs", required=True, type=Path)
    classify_parser.add_argument("--data_path", default=DEFAULT_DATA_PATH, type=Path)
    classify_parser.add_argument("--out", default=DEFAULT_CLASSIFY_OUT, type=Path)
    classify_parser.add_argument(
        "--top-k", type=int, default=1,
        help="合并前 k 条邻居做覆盖度加权投票；1=原 1-NN（默认）。"
             "库内近缘序列密集时 3 更准，真新病毒上 3 会略降。",
    )
    add_threads_argument(classify_parser)

    draw_parser = subparsers.add_parser("draw", help="Perform network visualization")
    draw_parser.add_argument("--classify_out", default=DEFAULT_CLASSIFY_OUT, type=Path)
    draw_parser.add_argument("--data_path", default=DEFAULT_DATA_PATH, type=Path)
    draw_parser.add_argument("--out", type=Path, required=True)
    draw_parser.add_argument(
        "--degree_threshold",
        type=int,
        default=DEFAULT_DRAW_DEGREE_THRESHOLD,
    )
    draw_parser.add_argument("--top_n", type=int, default=DEFAULT_DRAW_TOP_N)
    draw_parser.add_argument("--taxa_color", type=str, default=DEFAULT_TAXA_COLOR)
    add_threads_argument(draw_parser)

    tree_parser = subparsers.add_parser(
        "tree",
        help="Construct a phylogenetic tree and aligned genome comparison figure",
    )
    tree_input_group = tree_parser.add_mutually_exclusive_group(required=True)
    tree_input_group.add_argument("--infile", type=Path, help="Input nucleotide FASTA file")
    tree_input_group.add_argument("--family_id", type=str, help="Family ID for database mode")
    tree_parser.add_argument("--classify_out", default=DEFAULT_CLASSIFY_OUT, type=Path)
    tree_parser.add_argument("--data_path", default=DEFAULT_DATA_PATH, type=Path)
    tree_parser.add_argument("--outdir", type=Path, required=True, help="Output directory")
    add_threads_argument(tree_parser)
    tree_parser.add_argument("--bootstrap", type=int, default=DEFAULT_TREE_BOOTSTRAP)
    tree_parser.add_argument("--min_identity", type=float, default=DEFAULT_TREE_MIN_IDENTITY)
    tree_parser.add_argument("--min_coverage", type=float, default=DEFAULT_TREE_MIN_COVERAGE)
    tree_parser.add_argument("--show_support", type=float, default=DEFAULT_TREE_SHOW_SUPPORT)
    tree_parser.add_argument(
        "--highlight_protein",
        nargs="+",
        help=(
            "One or more protein IDs to label; values may also be comma/semicolon-separated "
            "or read from a text file path/@file, one ID per line"
        ),
    )
    tree_parser.add_argument("--keep_tree_order", action="store_true")
    tree_parser.add_argument(
        "--force",
        action="store_true",
        help="Recompute external-tool results and redraw figures",
    )
    tree_parser.add_argument(
        "--redraw",
        action="store_true",
        help="Redraw figures from cached tree/GFF/DIAMOND files",
    )

    identify_parser = subparsers.add_parser(
        "identify",
        help="Identify novel viruses based on network topology and coverage",
    )
    identify_parser.add_argument("--classify_out", default=DEFAULT_CLASSIFY_OUT, type=Path)
    identify_parser.add_argument("--data_path", default=DEFAULT_DATA_PATH, type=Path)
    identify_parser.add_argument("--out", default=DEFAULT_IDENTIFY_OUTPUT, type=Path)
    identify_parser.add_argument(
        "--min_cluster",
        type=int,
        default=3,
        help="Minimum size of a cluster to be analyzed",
    )
    add_threads_argument(identify_parser)
    identify_parser.add_argument(
        "--w-lca", type=float, default=30.0,
        help="LCA 项的权重。原值 30 与 Putative_Novel 阈值 30 相等，"
             "导致 LCA=1 的样本必然跨线；建议配合 --novel-threshold 使用。",
    )
    identify_parser.add_argument(
        "--novel-threshold", type=float, default=30.0,
        help="Novelty_Score >= 此值判 Putative_Novel（默认 30）",
    )
    identify_parser.add_argument(
        "--high-threshold", type=float, default=60.0,
        help="Novelty_Score >= 此值判 High_Conf_Novel（默认 60）",
    )
    identify_parser.add_argument(
        "--hc-penalty", type=float, default=999.0,
        help="classify 全 High-confidence 时的扣分（原硬规则 -999）。"
             "设为有限值（如 30）可把它降级成普通证据。",
    )
    identify_parser.add_argument(
        "--dump-features", default=None,
        help="把每个节点的原始特征写到该 TSV，用于离线重标定权重",
    )

    find_orf_parser = subparsers.add_parser(
        "findORF",
        help="Find Cluster-specific and cross-Cluster complete ORF candidates",
    )
    find_orf_parser.add_argument("--input-dir", type=Path, default=Path("."))
    find_orf_parser.add_argument("--output-dir", type=Path, default=None)
    find_orf_parser.add_argument("--identity", type=float, default=30.0)
    find_orf_parser.add_argument("--query-coverage", type=float, default=50.0)
    find_orf_parser.add_argument("--feature-presence", type=float, default=80.0)
    find_orf_parser.add_argument("--source-presence", type=float, default=80.0)
    find_orf_parser.add_argument("--max-anchor-hit-rate", type=float, default=10.0)
    find_orf_parser.add_argument("--min-cluster-contigs", type=int, default=3)
    add_threads_argument(find_orf_parser)

    args = parser.parse_args()
    if not args.subcommand:
        parser.print_help()
        return

    try:
        if args.subcommand == "create_db":
            mode_vmr = args.vmr is not None
            mode_custom = args.dbtaxa is not None or args.dbfna is not None
            if mode_vmr and mode_custom:
                parser.error("Do not combine --vmr (download mode) with --dbtaxa/--dbfna (custom mode)")
            if not mode_vmr and not mode_custom:
                parser.error("Specify either --vmr (download mode) or both --dbtaxa/--dbfna (custom mode)")
            if mode_custom and (args.dbtaxa is None or args.dbfna is None):
                parser.error("--dbtaxa and --dbfna must be specified together")

            print(f"Initializing database: {args.dbpath}")
            download(
                vmr_file=args.vmr,
                dbpath=args.dbpath,
                restart=args.restart,
                dbtaxa=args.dbtaxa,
                dbfna=args.dbfna,
                threads=max(1, args.threads),
            )

        elif args.subcommand == "classify":
            check_folder(args.out)
            run_classification(
                args.contigs,
                args.data_path,
                args.out,
                threads=max(1, args.threads),
                top_k=max(1, getattr(args, "top_k", 1)),
            )

        elif args.subcommand == "draw":
            classify_out = require_directory(
                args.classify_out,
                "Classification output directory",
            )
            require_directory(args.data_path, "Virus database directory")
            node_file = require_input_file(
                classify_out / CLASSIFY_FINAL_NODE_NAME,
                "Classification node table",
            )
            edge_file = require_input_file(
                classify_out / CLASSIFY_FINAL_NETWORK_NAME,
                "Classification network table",
            )
            output_directory = Path(args.out).expanduser().resolve()
            output_directory.mkdir(parents=True, exist_ok=True)
            print(f"Drawing network to: {output_directory}")
            draw_network(
                node_file=str(node_file),
                edge_file=str(edge_file),
                out=str(output_directory),
                degree_threshold=args.degree_threshold,
                top_n=args.top_n,
                taxa_color=args.taxa_color,
                threads=max(1, args.threads),
            )

        elif args.subcommand == "tree":
            run_new_tree_subcommand(args)

        elif args.subcommand == "identify":
            classify_out = require_directory(
                args.classify_out,
                "Classification output directory",
            )
            data_path = require_directory(args.data_path, "Virus database directory")
            network_file = require_input_file(
                classify_out / CLASSIFY_FINAL_NETWORK_NAME,
                "Classification network table",
            )
            node_file = require_input_file(
                classify_out / CLASSIFY_FINAL_NODE_NAME,
                "Classification node table",
            )
            confidence_file = require_input_file(
                classify_out / CLASSIFY_CONFIDENCE_NAME,
                "Classification confidence table",
            )
            min_cov_file = require_input_file(
                data_path / DATABASE_MIN_COVERAGE_NAME,
                "Database minimum coverage table",
            )
            db_taxa_file = require_input_file(
                data_path / DATABASE_TAXA_NAME,
                "Database taxonomy",
            )
            output_file = resolve_output_file(args.out, classify_out)
            print("Starting topology-based identification (V3.0 Leiden)...")
            run_identification_v3_final(
                network_file=str(network_file),
                node_file=str(node_file),
                min_cov_file=str(min_cov_file),
                db_taxa_file=str(db_taxa_file),
                output_file=str(output_file),
                confidence_file=str(confidence_file),
                min_cluster_size=args.min_cluster,
                w_lca=args.w_lca,
                novel_threshold=args.novel_threshold,
                high_threshold=args.high_threshold,
                hc_penalty=args.hc_penalty,
                dump_features=args.dump_features,
            )

        elif args.subcommand == "findORF":
            if args.output_dir is None:
                args.output_dir = args.input_dir
            if args.min_cluster_contigs < 1:
                parser.error("--min-cluster-contigs must be >= 1")

            result = run_find_orf_analysis(args)
            print(f"Feature information rows: {result['feature_information_count']}")
            print(f"Feature candidates: {result['feature_count']}")
            print(f"Cross-Cluster information rows: {result['hgt_information_count']}")
            print(f"Cross-Cluster candidates: {result['hgt_count']}")
            print(f"ORF families members: {result['family_member_count']}")
            print(
                f"ORF combinations: {result['hgt_combo_count']} "
                f"({result['hgt_combo_row_count']} rows)"
            )
            print(f"Wrote: {result['feature_information_path']}")
            print(f"Wrote: {result['feature_path']}")
            print(f"Wrote: {result['hgt_information_path']}")
            print(f"Wrote: {result['hgt_path']}")
            print(f"Wrote: {result['family_members_path']}")
            print(f"Wrote: {result['hgt_combo_information_path']}")
            print(f"Wrote: {result['summary_path']}")
            if result["warnings"]:
                print(
                    f"Warnings: {len(set(result['warnings']))}; "
                    f"see {result['summary_path']}"
                )

        else:
            parser.print_help()

    except Exception as error:
        print(f"Error: {error}")
        import traceback

        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    main()
