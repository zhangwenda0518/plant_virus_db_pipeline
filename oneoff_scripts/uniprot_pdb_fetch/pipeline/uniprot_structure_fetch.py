# -*- coding: utf-8 -*-
"""UniProt 植物宿主病毒蛋白 -> PDB 实验结构 + AlphaFoldDB 预测模型 全量下载。

数据来源（UniProt REST，release 2026_03）：
  query = (taxonomy_id:10239) AND virus_host_id:33090   # 病毒 + 植物宿主(Viridiplantae)
  入库清单 = 15.uniprot_plant_virus_structures/plant_virus_uniprot_full.tsv

产出：
  <module>/pdb_links.tsv / afdb_links.tsv / afdb_links_all.tsv / unique_pdb_ids.txt
  <module>/structures_pdb/{PDBID}.cif                            # RCSB 非对称单元 mmCIF（全部 PDB 交叉引用）
  <module>/structures_pdb/pull_manifest_pdb.tsv
  <module>/structures_alphafold/AF-{ACC}-F1_model.cif            # EBI AFDB 官方模型（清单内全部条目逐条探测）
  <module>/structures_alphafold/pull_manifest_afdb.tsv

特性：断点续跑（文件存在且非空即跳过）、逐文件 3 次重试、manifest 记录 status。
"""
import csv
import gzip
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MODULE = Path(__file__).resolve().parents[2] / "15.uniprot_plant_virus_structures"
INVENTORY = MODULE / "plant_virus_uniprot_full.tsv"
PDB_DIR = MODULE / "structures_pdb"
AF_DIR = MODULE / "structures_alphafold"

PDB_WORKERS = 8
AF_WORKERS = 12
RETRIES = 3
UA = "plant_virus_db_pipeline/1.0 (UniProt structure bulk fetch)"


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def http_get(url, timeout=90):
    req = Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def build_lists():
    rows = list(csv.DictReader(open(INVENTORY, encoding="utf-8"), delimiter="\t"))
    pdb_rows, af_rows, pdb_ids = [], [], []
    seen = set()
    for r in rows:
        ids = [p for p in r["PDB"].replace(";", ",").replace(" ", ",").split(",") if p]
        for pid in dict.fromkeys(ids):
            if pid not in seen:
                seen.add(pid)
                pdb_ids.append(pid)
            pdb_rows.append({
                "accession": r["Entry"], "entry": r["Entry Name"],
                "reviewed": r["Reviewed"], "organism": r["Organism"],
                "pdb_id": pid,
            })
        if r["AlphaFoldDB"].strip():
            af_rows.append({
                "accession": r["Entry"], "entry": r["Entry Name"],
                "reviewed": r["Reviewed"], "organism": r["Organism"],
                "length": r["Length"],
            })
    with open(MODULE / "pdb_links.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(pdb_rows[0]), delimiter="\t")
        w.writeheader(); w.writerows(pdb_rows)
    with open(MODULE / "unique_pdb_ids.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(pdb_ids) + "\n")
    with open(MODULE / "afdb_links.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(af_rows[0]), delimiter="\t")
        w.writeheader(); w.writerows(af_rows)
    # 全量 AF 下载清单：清单内所有条目都去 AFDB 试（2022 起 AFDB 覆盖几乎全部
    # UniProtKB，UniProt 的 AFDB 交叉引用只覆盖其中一部分，交叉引用不能当地图用）
    af_all = [
        {"accession": r["Entry"], "entry": r["Entry Name"],
         "reviewed": r["Reviewed"], "organism": r["Organism"], "length": r["Length"]}
        for r in rows
    ]
    with open(MODULE / "afdb_links_all.tsv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(af_all[0]), delimiter="\t")
        w.writeheader(); w.writerows(af_all)
    log(f"lists: {len(pdb_rows)} entry-pdb links, {len(pdb_ids)} unique PDB, "
        f"{len(af_rows)} AFDB xrefs, {len(af_all)} entries total")
    return pdb_ids, af_all


def fetch_one(url, dest, process=None):
    """下载到 dest（可选 process 变换/校验，失败抛 ValueError 记 invalid）；
    已存在且非空则跳过。返回 (status, note)。"""
    if dest.exists() and dest.stat().st_size > 0:
        return "skip", ""
    for attempt in range(1, RETRIES + 1):
        try:
            data = http_get(url)
            if process:
                data = process(data)
            dest.write_bytes(data)
            return "hit", f"{len(data)}B"
        except ValueError:
            return "invalid", "content validation failed"
        except HTTPError as e:
            if e.code == 404:
                return "miss", "404"
            note = f"HTTP {e.code}"
        except (URLError, OSError, TimeoutError) as e:
            note = f"net: {type(e).__name__}"
        if attempt < RETRIES:
            time.sleep(2 * attempt)
    return "fail", note


def check_pdb_cif(data):
    head = data[:4096].decode("ascii", errors="ignore")
    if not (head.lstrip().startswith("data_") and b"_atom_site." in data):
        raise ValueError("no data_/atom_site")
    return data


def process_af_cif(data):
    """EBI files 端点名义 .cif 实际回 gzip 流（2026-10 实测），统一解压后校验。"""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return check_pdb_cif(data)


def run_pdb(pdb_ids):
    PDB_DIR.mkdir(parents=True, exist_ok=True)
    manifest = PDB_DIR / "pull_manifest_pdb.tsv"
    done = {}
    if manifest.exists():
        for r in csv.DictReader(open(manifest, encoding="utf-8"), delimiter="\t"):
            done[r["pdb_id"]] = r
    todo = [p for p in pdb_ids if done.get(p, {}).get("status") not in ("hit", "skip")]
    log(f"PDB: {len(todo)}/{len(pdb_ids)} to fetch")
    stats = {}
    def work(pid):
        dest = PDB_DIR / f"{pid}.cif"
        st, note = fetch_one(f"https://files.rcsb.org/download/{pid}.cif", dest, check_pdb_cif)
        return pid, st, note
    with ThreadPoolExecutor(PDB_WORKERS) as ex:
        for fut in as_completed([ex.submit(work, p) for p in todo]):
            pid, st, note = fut.result()
            done[pid] = {"pdb_id": pid, "status": st, "note": note,
                         "ts": datetime.now().isoformat(timespec="seconds")}
            stats[st] = stats.get(st, 0) + 1
            if len(done) % 50 == 0:
                log(f"PDB progress: {stats}")
    with open(manifest, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["pdb_id", "status", "note", "ts"], delimiter="\t")
        w.writeheader()
        for pid in pdb_ids:
            w.writerow(done[pid])
    log(f"PDB done: {stats}")


def af_url_candidates(acc):
    """AFDB 模型地址。命名随版本演进（2026-10 实测：v4/v3 已 404，当前 v6，
    未压缩 .cif）。v6 优先，404 则查 per-entry API 拿真实 cifUrl。"""
    return [f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v6.cif"]


def af_api_url(acc):
    return f"https://alphafold.ebi.ac.uk/api/prediction/{acc}"


def run_af(af_rows):
    AF_DIR.mkdir(parents=True, exist_ok=True)
    manifest = AF_DIR / "pull_manifest_afdb.tsv"
    done = {}
    if manifest.exists():
        for r in csv.DictReader(open(manifest, encoding="utf-8"), delimiter="\t"):
            done[r["accession"]] = r
    todo = [r["accession"] for r in af_rows if done.get(r["accession"], {}).get("status") not in ("hit", "skip")]
    log(f"AFDB: {len(todo)}/{len(af_rows)} to fetch")
    stats = {}

    def work(acc):
        for url in af_url_candidates(acc):
            st, note = fetch_one(url, AF_DIR / f"AF-{acc}-F1_model.cif", process_af_cif)
            if st in ("hit", "skip"):
                return acc, st, note
        # 文件直链缺失（版本演进/无模型）时查 API 兜底
        try:
            data = http_get(af_api_url(acc))
        except HTTPError as e:
            if e.code == 404:
                return acc, "miss", "api 404: no model in AFDB"
            return acc, "fail", f"api: HTTP {e.code}"
        except (URLError, OSError, TimeoutError) as e:
            return acc, "fail", f"api: {type(e).__name__}"
        try:
            info = json.loads(data)
            if info and info[0].get("cifUrl"):
                st, note = fetch_one(info[0]["cifUrl"], AF_DIR / f"AF-{acc}-F1_model.cif", process_af_cif)
                if st in ("hit", "skip"):
                    return acc, st, note
                if st == "invalid":
                    (AF_DIR / f"AF-{acc}-F1_model.cif").unlink(missing_ok=True)
            else:
                return acc, "miss", "no model in API"
        except Exception as e:
            return acc, "fail", f"parse/download: {type(e).__name__}"
        return acc, "miss", "404 v6+api"

    with ThreadPoolExecutor(AF_WORKERS) as ex:
        futs = [ex.submit(work, a) for a in todo]
        for i, fut in enumerate(as_completed(futs), 1):
            acc, st, note = fut.result()
            done[acc] = {"accession": acc, "status": st, "note": note,
                         "ts": datetime.now().isoformat(timespec="seconds")}
            stats[st] = stats.get(st, 0) + 1
            if i % 100 == 0:
                log(f"AFDB progress {i}/{len(todo)}: {stats}")
    with open(manifest, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["accession", "status", "note", "ts"], delimiter="\t")
        w.writeheader()
        for r in af_rows:
            w.writerow(done[r["accession"]])
    log(f"AFDB done: {stats}")


def main():
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("all", "lists", "pdb"):
        pdb_ids, af_rows = build_lists()
    if step == "pdb":
        run_pdb(pdb_ids)
    elif step == "af":
        _, af_rows = build_lists()
        run_af(af_rows)
    elif step == "all":
        run_pdb(pdb_ids)
        run_af(af_rows)


if __name__ == "__main__":
    main()
