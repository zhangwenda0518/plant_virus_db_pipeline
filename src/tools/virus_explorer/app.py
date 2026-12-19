import os
import re
import json
import gc
import threading
import time
import dash
from dash import dcc, html, Input, Output, State, dash_table, callback, no_update, ALL
import dash_mantine_components as dmc
import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
import numpy as np
import hashlib
from functools import lru_cache
from urllib.parse import quote as _urlq
tab = '\t'
from Bio import SeqIO

# Unified project config — locate config.py (multi-level directory fallback)
import sys
_cur_dir = os.path.dirname(os.path.abspath(__file__))
_config_paths = [
    os.path.join(_cur_dir, "config.py"),            # same directory
    os.path.join(_cur_dir, "..", "..", "..", "config.py"),      # parent directory
]
for _cp in _config_paths:
    _config_dir = os.path.dirname(_cp)
    if os.path.exists(_cp):
        if _config_dir not in sys.path:
            sys.path.insert(0, _config_dir)
        from config import PIPELINE_OUTPUTS as _cfg, get_version_string
        break
else:
    raise FileNotFoundError("config.py not found in " + str(_config_paths))
DATA_TSV = _cfg["full_tsv"]
DATA_FASTA = _cfg["full_fasta"]
DATA_VERSION = get_version_string()

# -----------------------------------------------------------------------------
# 1. Precision Bioinformatics Engine (Bio.Align.PairwiseAligner)
# -----------------------------------------------------------------------------

def create_mock_sequence(virus_name, length=800):
    """
    Simulate representative plant virus CP genes with species-specific hypervariable region distributions
    """
    seed_val = int(hashlib.md5(virus_name.encode()).hexdigest(), 16) % 10000
    rng = np.random.default_rng(seed_val)
    
    bases = ['A', 'T', 'G', 'C']
    consensus = rng.choice(bases, size=length)
    
    var_positions = []
    if 'spotted wilt' in virus_name.lower() or 'tswv' in virus_name.lower():
        # TSWV mutation sites (from paper Fig. 3)
        var_positions = [342, 315, 658, 732, 186, 762, 591, 376, 763, 738]
    elif 'mild mottle' in virus_name.lower() or 'pmmov' in virus_name.lower():
        # PMMoV mutation sites (from paper Fig. 3)
        var_positions = [57, 81, 99, 168, 117, 213, 276, 474, 165, 357]
    else:
        var_positions = rng.choice(range(length), size=10, replace=False).tolist()
        
    var_positions = [pos - 1 for pos in var_positions if pos <= length]
    
    seq = consensus.copy()
    for pos in range(length):
        if pos in var_positions:
            seq[pos] = np.random.choice(bases)
        else:
            if np.random.rand() < 0.02:
                seq[pos] = np.random.choice(bases)
                
    return "".join(seq)

def generate_baseline_dataset():
    """
    ⚠ 仅开发用（dev-only）演示数据：~1,700 条随机模拟记录。
    【禁止】作为生产数据加载失败时的回退 —— 生产必须 fail-fast（见下方 load 段 try/except）。
    保留本函数仅为本地无数据环境做 UI 演示。
    """
    np.random.seed(42)
    records = []
    
    countries = ['China', 'South Korea', 'Indonesia', 'Thailand', 'Japan']
    viruses = [
        'Tomato spotted wilt virus (TSWV)', 
        'Pepper mild mottle virus (PMMoV)', 
        'Cucumber mosaic virus (CMV)', 
        'Pepper yellow leaf curl Indonesia virus (PepYLCIV)',
        'Pepper yellow leaf curl virus (PepYLCV)',
        'Pepper yellow leaf curl Thailand virus (PepYLCThV)'
    ]
    
    years = list(range(2015, 2026))
    
    for year in years:
        for country in countries:
            num_records = 0
            if country == 'China':
                if year == 2015:
                    num_records = 145
                elif year == 2022:
                    num_records = 175
                else:
                    num_records = np.random.randint(45, 80)
            elif country == 'South Korea':
                if year == 2018:
                    num_records = 98
                elif year == 2024:
                    num_records = 4
                else:
                    num_records = np.random.randint(15, 35)
            elif country == 'Indonesia':
                if year == 2025:
                    num_records = 108 # PepYLCIV 2025 outbreak peak
                else:
                    num_records = np.random.randint(5, 20)
            elif country == 'Thailand':
                if year in [2017, 2020, 2025]:
                    num_records = np.random.randint(25, 45)
                else:
                    num_records = np.random.randint(5, 15)
            elif country == 'Japan':
                num_records = np.random.randint(5, 20)
                
            for i in range(num_records):
                if country == 'Indonesia' and year == 2025:
                    virus = 'Pepper yellow leaf curl Indonesia virus (PepYLCIV)'
                elif country == 'South Korea' and year == 2018:
                    virus = 'Tomato spotted wilt virus (TSWV)' if np.random.rand() < 0.75 else np.random.choice(viruses)
                elif country == 'China' and year == 2022:
                    virus = 'Tomato spotted wilt virus (TSWV)' if np.random.rand() < 0.65 else np.random.choice(viruses)
                elif country == 'China' and year == 2015:
                    virus = np.random.choice(['Pepper mild mottle virus (PMMoV)', 'Cucumber mosaic virus (CMV)'])
                else:
                    virus = np.random.choice(viruses)
                
                accession = f"GB{np.random.randint(100000, 999999)}"
                seq = create_mock_sequence(virus, length=800)
                
                records.append({
                    'Accession': accession,
                    'Definition': f"{virus} isolate CP{i} coat protein gene, complete cds",
                    'Organism': virus,
                    'Country': country,
                    'Year': year,
                    'FullSequenceLength': len(seq) + np.random.randint(-15, 15),
                    'CP_Sequence': seq
                })
                
    return pd.DataFrame(records)


def _clean_country(raw):
    """Normalize country names: strip subregion suffixes (e.g.  'China: Hainan' → 'China'), unify common variants"""
    if pd.isna(raw) or str(raw).strip() == '':
        return 'Unknown'
    s = str(raw).strip()
    # strip subregion after colon
    if ':' in s:
        s = s.split(':')[0].strip()
    # normalize common variants
    name_map = {
        'United States': 'USA', 'United States of America': 'USA',
        'Russian Federation': 'Russia',
        'Republic of Korea': 'South Korea', 'Korea': 'South Korea',
        'Viet Nam': 'Vietnam',
        'United Kingdom of Great Britain and Northern Ireland': 'United Kingdom',
    }
    return name_map.get(s, s)


def _build_country_name_map():
    """Build Geo_Location → Plotly ISO standard country name mapping"""
    return {
        'China': 'China', 'South Korea': 'South Korea',
        'Indonesia': 'Indonesia', 'Thailand': 'Thailand', 'Japan': 'Japan',
        'USA': 'United States', 'United States': 'United States',
        'India': 'India', 'Brazil': 'Brazil', 'Australia': 'Australia',
        'Germany': 'Germany', 'France': 'France', 'Italy': 'Italy',
        'Spain': 'Spain', 'United Kingdom': 'United Kingdom',
        'Netherlands': 'Netherlands', 'Canada': 'Canada', 'Mexico': 'Mexico',
        'Vietnam': 'Vietnam', 'Taiwan': 'Taiwan', 'Philippines': 'Philippines',
        'Malaysia': 'Malaysia', 'Pakistan': 'Pakistan', 'Bangladesh': 'Bangladesh',
        'Turkey': 'Turkey', 'Iran': 'Iran', 'Egypt': 'Egypt',
        'South Africa': 'South Africa', 'Kenya': 'Kenya', 'Nigeria': 'Nigeria',
        'Argentina': 'Argentina', 'Colombia': 'Colombia', 'Peru': 'Peru',
        'New Zealand': 'New Zealand', 'Belgium': 'Belgium',
        'Russia': 'Russia', 'Poland': 'Poland', 'Sweden': 'Sweden',
        'Norway': 'Norway', 'Denmark': 'Denmark', 'Finland': 'Finland',
        'Austria': 'Austria', 'Switzerland': 'Switzerland',
        'Portugal': 'Portugal', 'Greece': 'Greece', 'Ireland': 'Ireland',
        'Chile': 'Chile', 'Ecuador': 'Ecuador', 'Costa Rica': 'Costa Rica',
        'Cuba': 'Cuba', 'Venezuela': 'Venezuela', 'Bolivia': 'Bolivia',
        'Uruguay': 'Uruguay', 'Paraguay': 'Paraguay',
        'Morocco': 'Morocco', 'Tunisia': 'Tunisia', 'Ethiopia': 'Ethiopia',
        'Tanzania': 'Tanzania', 'Uganda': 'Uganda', 'Ghana': 'Ghana',
        'Benin': 'Benin', 'Cameroon': 'Cameroon', 'Madagascar': 'Madagascar',
        'Zimbabwe': 'Zimbabwe', 'Malawi': 'Malawi', 'Zambia': 'Zambia',
        'Sudan': 'Sudan', 'Senegal': 'Senegal', 'Mali': 'Mali',
        'Saudi Arabia': 'Saudi Arabia', 'Israel': 'Israel',
        'United Arab Emirates': 'United Arab Emirates',
        'Singapore': 'Singapore', 'Myanmar': 'Myanmar', 'Cambodia': 'Cambodia',
        'Laos': 'Laos', 'Nepal': 'Nepal', 'Sri Lanka': 'Sri Lanka',
        'Czech Republic': 'Czech Republic', 'Slovakia': 'Slovakia',
        'Hungary': 'Hungary', 'Romania': 'Romania', 'Bulgaria': 'Bulgaria',
        'Ukraine': 'Ukraine', 'Serbia': 'Serbia', 'Croatia': 'Croatia',
        'Slovenia': 'Slovenia', 'Lithuania': 'Lithuania', 'Latvia': 'Latvia',
        'Estonia': 'Estonia', 'Cyprus': 'Cyprus',
    }


# Table row limit (prevents browser overload when unfiltered)
# 1000：卡顿优化——切换病毒/筛选时表格 JSON 随回调全量重发（精简后 ~0.7MB），
# Data 表翻页/排序/筛选都在这 1000 行内客户端完成；导出走服务端全量重筛
# （见 _apply_filters / export_table_csv），不受此截断影响。
TABLE_MAX_ROWS = 1000

# 导出全量上限（导出=服务端按当前筛选重算全量行，不受 TABLE_MAX_ROWS 截断；
# 上限只拦「整库级」的极端筛选——那种规模该走 data/site/ 数据下载入口）
EXPORT_CSV_MAX_ROWS = 50000     # 元数据 CSV：~40MB blob，浏览器安全
EXPORT_FASTA_MAX_SEQS = 20000   # 序列 FASTA：~36MB blob（均长 ~1.8kb），两端安全
# 精简导出的核心列（SegmentedControl 默认精简；全量=全部 23 列）
EXPORT_SLIM_COLS = ['Accession', 'Organism', 'Family', 'Host_Name', 'Country',
                    'Year', 'FullSequenceLength', 'Completeness', 'Segment_Info',
                    'Collection_Date', 'Definition']

# Cache schema version — bump whenever the pickled payload shape changes, so a stale
# .cache/explorer_data.pkl (e.g. one still carrying the full Sequence column) is rebuilt
# instead of being loaded and silently re-inflating RSS.

# ── 共享病毒名索引（ICTV / NCBI / 缩写 / 模糊）──
def _load_virus_names():
    try:
        import importlib.util as _ilu
        from pathlib import Path as _P
        for _cand in (_P(__file__).resolve().parent.parent.parent.parent / "virus_names.py",
                      _P("/opt/plant_virus_db/plant_virus_db_pipeline/virus_names.py")):
            if _cand.exists():
                _spec = _ilu.spec_from_file_location("pv_virus_names", _cand)
                _mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)
                return _mod
    except Exception as _e:  # pragma: no cover
        print("virus name index unavailable:", _e)
    return None


_VIRUS_NAMES = _load_virus_names()
_ALIAS_BY_ID = None


def _build_alias_reverse():
    """id -> [别名] 反向表，只建一次，供下拉标签展示 ICTV/NCBI/缩写。"""
    global _ALIAS_BY_ID
    if _ALIAS_BY_ID is not None:
        return _ALIAS_BY_ID
    rev = {}
    if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
        for k, ids in _VIRUS_NAMES.names.alias.items():
            for i in ids:
                rev.setdefault(i, []).append(k)
    _ALIAS_BY_ID = rev
    return rev


def _virus_label(name, count=None):
    """下拉标签：物种名后附另一套学名与缩写，使 ICTV/NCBI 两种写法都能搜到。"""
    extra = []
    if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
        idx = _VIRUS_NAMES.names
        ids = set(idx.ids(name)) or set(idx.resolve(name)[0])
        # 1) 同一物种的另一套学名（ICTV <-> NCBI）
        for i in sorted(ids):
            if 0 <= i < len(idx.canon) and idx.canon[i] != name:
                extra.append(idx.canon[i])
                break
        # 2) 缩写（短、无空格）
        rev = _build_alias_reverse()
        abbr = set()
        for i in ids:
            for k in rev.get(i, ()):
                if ' ' not in k and 3 <= len(k) <= 12:
                    abbr.add(k.upper())
        extra.extend(sorted(abbr)[:1])
    label = name + (' · ' + ' · '.join(extra) if extra else '')
    if count is not None:
        label += f" ({int(count):,})"
    return label


_ORG_BY_NORM = None


def _org_by_norm():
    """Organism 原值 → 归一化拼写 的反向表（懒构建，全库 6.5k 种一次算完）。"""
    global _ORG_BY_NORM
    if _ORG_BY_NORM is None:
        _n = _VIRUS_NAMES.norm if _VIRUS_NAMES is not None else (lambda s: str(s).strip().lower())
        m = {}
        for org in df_global['Organism'].unique():
            m.setdefault(_n(org), org)
        _ORG_BY_NORM = m
    return _ORG_BY_NORM


def _expand_organisms(selected):
    """选中的物种名（NCBI / ICTV / 缩写）→ 数据中实际存在的同种异名集合。

    库里同一物种的记录可能挂在 NCBI 名、ICTV 名（个别还有 isolate 拼写）下，
    只按原值 isin 会漏掉另一套命名下的记录（如选 Tomato brown rugose fruit
    virus 漏掉 Tobamovirus fructirugosum 名下的 5 条）。别名索引把这些拼写
    连到同一组 canon id，据此扩展；索引不可用时退化为原值。
    """
    sel = [v for v in (selected or []) if v]
    if not sel:
        return None
    out = set(sel)
    if _VIRUS_NAMES is None or not _VIRUS_NAMES.names.ready:
        return out
    idx = _VIRUS_NAMES.names
    ids = set()
    for v in sel:
        ids.update(idx.ids(v) or idx.resolve(v)[0])
    names = set()
    rev = _build_alias_reverse()
    for i in ids:
        if 0 <= i < len(idx.canon):
            names.add(idx.canon[i])
        for k in rev.get(i, ()):
            names.add(k)
    by_norm = _org_by_norm()
    for nk in names:
        org = by_norm.get(_VIRUS_NAMES.norm(nk))
        if org:
            out.add(org)
    return out


CACHE_VERSION = 3


class FastaIndex:
    """Random access into the genome FASTA without holding sequences in RAM.

    Holding all ~211k sequences as Python strings costs ~430MB — two thirds of the whole
    frame, and the reason every filter click thrashed swap on the 3.5GB server. The MSA
    view needs at most MAX_ALIGN_SEQS sequences at a time, so we keep only a
    accession → (byte offset, length) map and seek per record.
    """

    def __init__(self, path):
        self.path = path
        self.offset = {}

    def build(self):
        self.offset = {}
        acc, start, length = None, 0, 0
        with open(self.path, "rb") as f:
            while True:
                line = f.readline()
                if not line:
                    if acc:
                        self.offset[acc] = (start, length)
                    break
                if line.startswith(b">"):
                    if acc:
                        self.offset[acc] = (start, length)
                    acc = line[1:].split(None, 1)[0].decode("ascii", "replace")
                    start = f.tell()
                    length = 0
                else:
                    length += len(line.strip())
        return self

    def __contains__(self, acc):
        return acc in self.offset

    def get(self, acc):
        """Sequence for one accession, uppercased; '' when absent."""
        pos = self.offset.get(acc)
        if not pos:
            return ""
        start, length = pos
        chunks, got = [], 0
        with open(self.path, "rb") as f:
            f.seek(start)
            while got < length:
                line = f.readline()
                if not line:
                    break
                s = line.strip()
                chunks.append(s)
                got += len(s)
        return b"".join(chunks).decode("ascii", "replace").upper()

    def get_many(self, accessions):
        """{accession: sequence} for the requested accessions (absent ones omitted).

        Reads the file once in offset order rather than reopening per record.
        """
        want = [a for a in accessions if a in self.offset]
        if not want:
            return {}
        out = {}
        # Sort by file position so a single forward scan covers all hits.
        for acc in sorted(want, key=lambda a: self.offset[a][0]):
            out[acc] = self.get(acc)
        return out

    def __len__(self):
        return len(self.offset)


def load_real_data():
    import pickle, time as _time
    cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, "explorer_data.pkl")

    # Check if cache is valid (newer than source files)
    use_cache = False
    if os.path.exists(cache_file):
        cache_mtime = os.path.getmtime(cache_file)
        tsv_mtime = os.path.getmtime(DATA_TSV) if os.path.exists(DATA_TSV) else 0
        fa_mtime = os.path.getmtime(DATA_FASTA) if os.path.exists(DATA_FASTA) else 0
        if cache_mtime >= max(tsv_mtime, fa_mtime):
            use_cache = True

    if use_cache:
        t0 = _time.time()
        with open(cache_file, 'rb') as f:
            data = pickle.load(f)
        # A cache written by an older app version carries the Sequence column (≈430MB RSS).
        # Treat it as a miss and rebuild below rather than loading it.
        if data.get('cache_version') != CACHE_VERSION:
            print("  Cache predates CACHE_VERSION %d, rebuilding..." % CACHE_VERSION)
        else:
            print(f"  Loaded from cache in {_time.time()-t0:.1f}s: {data['df_len']:,} records, {data['n_species']:,} species")
            return data['df'], data['n_species'], data['country_map'], data.get('top_country_n', 30)

    # Full parse (cold start)
    t0 = _time.time()
    df = pd.read_csv(DATA_TSV, sep='\t', low_memory=True, dtype={'USA': str, 'NCBI_Status': str})
    df['Year_Collection'] = df['Collection_Date'].astype(str).str.extract(r'(\d{4})')[0]
    df['Year_Collection'] = pd.to_numeric(df['Year_Collection'], errors='coerce')
    df['Year_Release'] = df['Release_Date'].astype(str).str.extract(r'(\d{4})')[0]
    df['Year_Release'] = pd.to_numeric(df['Year_Release'], errors='coerce')
    df['Has_Collection_Date'] = df['Year_Collection'].notna()
    df['Year'] = df['Year_Collection'].fillna(df['Year_Release'])
    df['Organism'] = df['Species_NCBI'].fillna(df['Species_ICTV']).fillna('Unknown')
    df['Country'] = df['Geo_Location'].apply(_clean_country)
    df['Definition'] = df['GenBank_Title'].fillna('')
    df['FullSequenceLength'] = pd.to_numeric(df['Length'], errors='coerce')
    df['Host_Name'] = df['Host'].fillna('Unknown')
    df['Category_Type'] = df['Segment'].notna().map({True: 'Segmented', False: 'NonSegmented'})
    df['Segment_Info'] = df['Segment'].fillna('N/A')
    df['Family'] = df['Family'].fillna('Unknown')
    df['Genus'] = 'Unknown'
    df['Completeness'] = df['Nuc_Completeness'].fillna('unknown')
    # 节段标准名 / 原始采集日期：Data Browser 表格列需要（旧版 TSV 无 Segment_std 时补空）
    if 'Segment_std' not in df.columns:
        df['Segment_std'] = ''
    df['Segment_std'] = df['Segment_std'].fillna('')
    df['Collection_Date'] = df['Collection_Date'].fillna('')
    df = df[df['Year'].notna()]
    df['Year'] = df['Year'].astype(int)
    # 1900 floor keeps genuinely historic isolates (1908–1969) while dropping
    # misparsed junk years (e.g. 1009/1023) that would wreck the slider range.
    df = df[df['Year'] >= 1900]

    # Only the accession set is needed at load time: sequences now come from FastaIndex on
    # demand. This drops the 430MB Sequence column from the resident frame entirely.
    print(f"  Indexing FASTA accessions ({_time.time()-t0:.1f}s for TSV)...")
    _idx = FastaIndex(DATA_FASTA).build()
    print(f"  FASTA index: {len(_idx):,} records in {_time.time()-t0:.1f}s")
    df = df[df['Accession'].isin(_idx.offset)]

    cols = ['Accession','Definition','Organism','Country','Geo_Location','Year','Year_Collection','Year_Release','Has_Collection_Date',
            'FullSequenceLength','Collection_Date','Release_Date','Segment_std',
            'Category_Type','Segment_Info','Host_Name','Isolation_Source','Family','Genus','Molecule_type','Sequence_Type','Topology','Length','Completeness']
    result = df[cols]
    n_species = result['Organism'].nunique()
    country_map = _build_country_name_map()

    # Save cache
    print(f"  Full load: {len(result):,} records, {n_species:,} species in {_time.time()-t0:.1f}s. Caching...")
    with open(cache_file, 'wb') as f:
        pickle.dump({'df': result, 'df_len': len(result), 'n_species': n_species,
                     'country_map': country_map, 'cache_version': CACHE_VERSION}, f, protocol=4)
    print(f"  Cache saved ({os.path.getsize(cache_file)/1024/1024:.0f}MB)")

    return result, n_species, country_map, 30


print("Loading real virus data (TSV + FASTA genome sequences)...")
try:
    df_global, N_SPECIES, COUNTRY_NAME_MAP, TOP_COUNTRY_N = load_real_data()
    print(f"Loaded {len(df_global)} accessions ({N_SPECIES} unique species) from database")
    # Sequences are read on demand from the FASTA by byte offset (see FastaIndex) instead of
    # living in df_global — keeps resident memory ~200MB instead of ~640MB.
    SEQ_INDEX = FastaIndex(DATA_FASTA).build()
    print(f"Sequence index ready: {len(SEQ_INDEX):,} records (on-demand, not resident)")
    # VGV track index (Quick view / Variation embeds)
    try:
        _VGV_TRACK_INDEX = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                                        "src/web/site", "tools", "vgv", "track", "index.json")
        with open(_VGV_TRACK_INDEX, encoding="utf-8") as _fh:
            _VGV_ACC = {row["acc"]: row for row in json.load(_fh)}
        _VGV_BY_SPECIES = {(row.get("species") or "").strip().lower(): row for row in _VGV_ACC.values()}
        _VGV_ROWS_BY_SPECIES = {}
        for _row in _VGV_ACC.values():
            _VGV_ROWS_BY_SPECIES.setdefault(
                (_row.get("species") or "").strip().lower(), []).append(_row)
        print(f"VGV track index ready: {len(_VGV_ACC)} accessions / {len(_VGV_BY_SPECIES)} species")
    except Exception as _e:
        _VGV_ACC = {}
        _VGV_BY_SPECIES = {}
        _VGV_ROWS_BY_SPECIES = {}
        print("VGV track index unavailable:", _e)
    _country_counts = df_global['Country'].value_counts()
    _country_counts = _country_counts[_country_counts.index != 'Unknown']
    DYNAMIC_COUNTRY_OPTIONS = [
        {"value": v, "label": f"{v} ({c})"}
        for v, c in _country_counts.items()
    ]
    print(f"Country map: {len(COUNTRY_NAME_MAP)} entries, all countries loaded")
except Exception as e:
    # Fail-fast（审计 P0，2026-10-03）：绝不用假数据回退。
    # 旧行为 generate_baseline_dataset() 会造 ~1,700 条随机记录充数：列结构与真实库不一致
    # （下游 'Geo_Location'/'Host_Name' 等必然 KeyError），且会让公开站点静默展示编造数据。
    # 数据加载失败 = 部署/数据故障，必须暴露：打印真实错误后退出，由 systemd (Restart=always) 拉起并留日志。
    print("FATAL: real data load failed, refusing to fall back to mock data: %s" % e)
    import traceback
    traceback.print_exc()
    raise SystemExit(1)

# 全局搜索索引：一次预拼接，避免每次输入都对 21 万行做多列 str.contains。
# Enter/失焦触发（dcc.Input debounce=True），不随每个字符重算。
try:
    _SEARCH_COLS = [c for c in ("Organism", "Family", "Host_Name", "Country",
                                "Accession", "Definition") if c in df_global.columns]
    if _SEARCH_COLS:
        _blob = df_global[_SEARCH_COLS[0]].fillna("").astype(str)
        for _c in _SEARCH_COLS[1:]:
            _blob = _blob + " " + df_global[_c].fillna("").astype(str)
        df_global["_search_blob"] = _blob.str.lower()
        del _blob
    else:
        df_global["_search_blob"] = df_global["Organism"].fillna("").astype(str).str.lower()
    print(f"Global search index ready: {len(df_global):,} rows")
except Exception as _e:
    print("Global search index failed (%s); falling back to Organism only" % _e)
    df_global["_search_blob"] = df_global["Organism"].fillna("").astype(str).str.lower()

# ── 启发式补全池（边打字边联想）──────────────────────────────────────────────
# 候选 = 库内实体值（物种/寄主/国家/科，热度 = 序列记录数）+ virus_names 别名表
# （缩写/异名 → 正名）。打分与网关 /api/v1/suggest 同一套分层：精确 > 别名 >
# 前缀 > 词首 > 子串 > 模糊纠错（close_terms；访问号等含数字查询不纠错）。
_SUG_ITEMS = []          # [(label, type, pop), ...]
_SUG_BY_LABEL = {}       # label.lower() -> [(label, type, pop), ...]
_SUG_ALIAS = {}          # 别名小写 -> [正名 label, ...]（virus_names 别名表）
try:
    for _v, _c in df_global['Organism'].value_counts().items():
        _SUG_ITEMS.append((str(_v), 'virus', int(_c)))
    for _v, _c in df_global['Host_Name'].value_counts().items():
        if str(_v) != 'Unknown':
            _SUG_ITEMS.append((str(_v), 'host', int(_c)))
    for _v, _c in _country_counts.items():
        _SUG_ITEMS.append((str(_v), 'country', int(_c)))
    for _v, _c in df_global['Family'].value_counts().items():
        if str(_v) != 'Unknown':
            _SUG_ITEMS.append((str(_v), 'family', int(_c)))
    for _it in _SUG_ITEMS:
        _SUG_BY_LABEL.setdefault(_it[0].lower(), []).append(_it)
    if _VIRUS_NAMES is not None and getattr(_VIRUS_NAMES, 'names', None) is not None \
            and _VIRUS_NAMES.names.ready:
        _vn_idx = _VIRUS_NAMES.names
        for _k, _ids in _vn_idx.alias.items():
            _names = sorted({_vn_idx.canon[_i] for _i in _ids if 0 <= _i < len(_vn_idx.canon)})
            if _names:
                _SUG_ALIAS[_k] = _names
    print(f"Suggest pool ready: {len(_SUG_ITEMS):,} entities + {len(_SUG_ALIAS):,} aliases")
except Exception as _e:
    _SUG_ITEMS, _SUG_BY_LABEL, _SUG_ALIAS = [], {}, {}
    print("Suggest pool build failed (%s); suggest disabled" % _e)

_SUG_TYPE_ORDER = {'virus': 0, 'family': 1, 'host': 2, 'country': 3}


def _suggest_local(q, limit=8):
    """实体 + 别名 + 模糊三层联想，返回 [(label, type, score, via, alias), ...]。"""
    qlow = str(q or '').strip().lower()
    if not qlow or not _SUG_ITEMS:
        return []
    qns = qlow.replace(' ', '')
    scored, seen = [], set()

    def add(lab, typ, pop, score, via, alias=None):
        key = (typ, lab.lower())
        if key in seen:
            return
        seen.add(key)
        scored.append((-(score + min(pop, 50) * 0.1), _SUG_TYPE_ORDER.get(typ, 9),
                       lab, score, via, alias, typ))

    # 1) 实体层：精确 100 > 前缀 85 > 词首 75 > 去空格子串 60
    for lab, typ, pop in _SUG_ITEMS:
        ll = lab.lower()
        if ll == qlow:
            add(lab, typ, pop, 100, 'label')
        elif ll.startswith(qlow):
            add(lab, typ, pop, 85, 'label')
        elif any(t.startswith(qlow) for t in ll.split()):
            add(lab, typ, pop, 75, 'word')
        elif qns in ll.replace(' ', ''):
            add(lab, typ, pop, 60, 'label')

    # 2) 别名层：缩写/别名 → 正名（"CTV" → Citrus tristeza virus）
    for al, names in _SUG_ALIAS.items():
        if al == qlow:
            sc = 88
        elif al.startswith(qlow):
            sc = 70
        elif len(qlow) >= 3 and qns in al.replace(' ', ''):
            sc = 55
        else:
            continue
        for name in names:
            for lab, typ, pop in _SUG_BY_LABEL.get(name.lower(), ()):
                add(lab, typ, pop, sc, 'alias', al)

    # 3) 模糊层：结果不足时用 close_terms 纠错（close_keys 的 likely_name 守卫：
    #    访问号等含数字/过短查询词不纠错）。命中正名 → 回填库内实体热度。
    if len(scored) < limit and _VIRUS_NAMES is not None \
            and getattr(_VIRUS_NAMES, 'names', None) is not None and _VIRUS_NAMES.names.ready:
        for name in _VIRUS_NAMES.names.close_terms(qlow, limit=6):
            for lab, typ, pop in _SUG_BY_LABEL.get(name.lower(), ()):
                add(lab, typ, pop, 30, 'fuzzy')

    scored.sort(key=lambda t: (t[0], t[1], t[2]))
    return [(s[2], s[6], s[3], s[4], s[5]) for s in scored[:limit]]


# 联想补全回调：打字停顿（debounce=350ms）后给出候选词；点击候选 = ?q= 深链检索
@callback(
    Output("global-q-suggest", "children"),
    Input("global-q", "value"),
    prevent_initial_call=True,
)
def _render_global_q_suggest(q):
    try:
        if not q or not str(q).strip():
            return ''
        hits = _suggest_local(str(q), limit=8)
        if not hits:
            return ''
        _type_color = {'virus': 'blue', 'host': 'teal', 'country': 'cyan', 'family': 'indigo'}
        out = [dmc.Text("联想：", size="xs", c="dimmed", style={"flexShrink": 0})]
        for lab, typ, score, via, alias in hits:
            disp = lab if not alias else '%s (aka %s)' % (lab, alias)
            out.append(html.A(
                dmc.Badge(disp, variant="light", color=_type_color.get(typ, 'gray'),
                          radius="sm", size="sm"),
                href="?q=" + _urlq(lab) + "&view=results",
                target="_self",
                style={"textDecoration": "none"},
            ))
        return out
    except Exception:
        return ''


# Enter/失焦提交桥：把输入框当前文本写入 global-q-committed Store（重算回调、
# chips、URL 同步的触发源）；打字过程不触发重算，深链 ?q= 由 parse_url_params 写入。
@callback(
    Output("global-q-committed", "data", allow_duplicate=True),
    Input("global-q", "n_submit"),
    Input("global-q", "n_blur"),
    State("global-q", "value"),
    prevent_initial_call=True,
)
def _commit_global_q(_n_submit, _n_blur, q):
    return str(q or '').strip()


# 宿主筛选器选项：每个宿主标注「不同病毒种数 · 序列记录数」
# 说明：节段病毒的一个 isolate 有多个节段记录 → n_seq 会偏大，故同时给出 n_vir（去重后的病毒种数）。
try:
    _host_sub = df_global[df_global['Host_Name'] != 'Unknown']
    _host_stats = _host_sub.groupby('Host_Name').agg(
        _n_vir=('Organism', 'nunique'), _n_seq=('Organism', 'size'))
    HOST_FILTER_OPTIONS = sorted(
        [{"value": _hn,
          "label": "%s (%d viruses · %s seqs)" % (_hn, int(_r['_n_vir']), format(int(_r['_n_seq']), ","))}
         for _hn, _r in _host_stats.iterrows()],
        key=lambda x: x['label'])
except Exception as _e:
    print("Host filter options failed (%s); falling back to bare names" % _e)
    HOST_FILTER_OPTIONS = sorted(
        [{"value": v, "label": v} for v in df_global['Host_Name'].value_counts().index if v != 'Unknown'],
        key=lambda x: x['label'])


def _build_year_marks(ymin, ymax):
    """Generate dynamic year ticks: wider span → larger interval → smaller font"""
    span = ymax - ymin
    if span > 100:
        step = 50
    elif span > 50:
        step = 10
    elif span > 30:
        step = 10
    elif span > 15:
        step = 5
    else:
        step = 2
    size = "9px" if span > 30 else "11px"
    marks = {}
    start = (ymin // step) * step
    for y in range(start, ymax + 1, step):
        if y >= ymin:
            marks[y] = {"label": str(y), "style": {"fontSize": size, "whiteSpace": "nowrap"}}
    # always include start and end points
    marks[ymin] = {"label": str(ymin), "style": {"fontSize": size, "whiteSpace": "nowrap"}}
    marks[ymax] = {"label": str(ymax), "style": {"fontSize": size, "whiteSpace": "nowrap"}}
    return marks


def align_to_reference(sequences, reference_seq):
    """
    Align input sequences to reference_seq coordinate system using Bio.Align.PairwiseAligner.
    Removes insertions relative to reference; preserves deletions as gaps.
    """
    from Bio.Align import PairwiseAligner
    aligner = PairwiseAligner()
    aligner.mode = 'global'
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -3
    aligner.extend_gap_score = -1
    
    aligned_queries = []
    for seq in sequences:
        if not seq or len(seq) == 0:
            aligned_queries.append("-" * len(reference_seq))
            continue
        try:
            alignments = aligner.align(reference_seq, seq)
            if not alignments:
                aligned_queries.append("-" * len(reference_seq))
                continue
                
            alignment = alignments[0]
            # get aligned dual-strand text
            ref_aligned = alignment[0]
            query_aligned = alignment[1]
            
            # map Query bases back to Reference coordinate space
            mapped = []
            q_idx = 0
            for r_char in ref_aligned:
                q_char = query_aligned[q_idx]
                if r_char == '-':
                    # Gap in reference = Query insertion; skip to maintain coordinate consistency
                    q_idx += 1
                    continue
                else:
                    # map alignment results
                    mapped.append(q_char)
                    q_idx += 1
                    
            mapped_str = "".join(mapped)
            if len(mapped_str) < len(reference_seq):
                mapped_str = mapped_str.ljust(len(reference_seq), '-')
            elif len(mapped_str) > len(reference_seq):
                mapped_str = mapped_str[:len(reference_seq)]
            aligned_queries.append(mapped_str)
        except Exception as e:
            # basic padding on error
            aligned_queries.append(seq[:len(reference_seq)].ljust(len(reference_seq), '-'))
            
    return aligned_queries

def compute_alignment_matrices(sequences):
    """
    Compute base frequency matrix and local mutation rate from aligned equal-length sequences
    """
    num_seqs = len(sequences)
    if num_seqs == 0:
        return np.zeros((4, 1)), np.zeros(1)
        
    L = len(sequences[0])
    nucleotides = ['A', 'T', 'G', 'C']
    matrix = np.zeros((4, L))
    
    for col in range(L):
        chars = [seq[col].upper() for seq in sequences]
        for idx, nt in enumerate(nucleotides):
            matrix[idx, col] = chars.count(nt)
            
    col_sums = matrix.sum(axis=0)
    col_sums[col_sums == 0] = 1
    frequency_matrix = matrix / col_sums
    
    # Mutation rate = 1 - max base probability (0 at fully conserved sites, ~0.75 at fully dispersed sites)
    variation_rates = 1.0 - frequency_matrix.max(axis=0)
    return frequency_matrix, variation_rates

# -----------------------------------------------------------------------------
# 2. Enhanced System UI Layout
# -----------------------------------------------------------------------------

DASH_PREFIX = os.environ.get("DASH_URL_PREFIX", "/")
try:  # 合并部署（wsgi_merged）：两个 Dash 挂同一 Flask；独立部署时为 None，走 Dash 默认
    from shared_server import SERVER as _MERGED_SERVER
except ImportError:
    _MERGED_SERVER = None
_DASH_KW = dict(update_title=None,
    requests_pathname_prefix=DASH_PREFIX,
    routes_pathname_prefix=DASH_PREFIX,
    external_stylesheets=[
])
if _MERGED_SERVER is not None:
    _DASH_KW['server'] = _MERGED_SERVER  # 注意：显式传 server=None 会让 Dash 跳过路由注册
app = dash.Dash(__name__, **_DASH_KW)
app._favicon = None
server = app.server
app.title = "Plant Virus Explorer"

sys.path.insert(0, "/opt/plant_virus_db")
import pvdb_sso


@server.route("/whoami")
@server.route("/explorer/whoami")
def _pvdb_sso_whoami():
    from flask import request as _flask_request
    return pvdb_sso.whoami_payload(_flask_request)

# ── AI Summary (knowledge base) ────────────────────────────────────────
# Explorer profile pages can ask the local RAG service for a cited,
# structured virus summary. This is the same knowledge-base service behind
# /knowledge/query; database facts and tool calls are added by its planner.
_KB_QUERY_URL = os.environ.get("PVDB_KB_QUERY_URL", "http://127.0.0.1:5002/query")
_AI_SUMMARY_CACHE = {}
_AI_SUMMARY_CACHE_MAX = 96
_AI_SUMMARY_TTL = 24 * 3600
# prompt/事实注入逻辑版本：升级即作废旧缓存，避免用户拿到旧版生成的摘要
_AI_SUMMARY_CACHE_VER = 5
# /explorer/api/virus-summary 的轻量限流（单 worker + 4 threads，内存字典足够）
_AI_API_HITS = {}
# 预生成摘要的磁盘缓存：data/site/virus_ai_summaries/<slug>.<lang>.json
# viruspage 直接读这些静态文件；只有缺失时才回落到 API 生成。
_AI_SUMMARY_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "data", "site", "virus_ai_summaries",
)
_AI_SUMMARY_SCHEMA = "pvdb-virus-ai-summary/1"


def _ai_summary_model():
    """摘要生成实际使用的 LLM 标识（知识库服务 /query 读取 .env 的 AI_MODEL）。
    显式环境变量优先；否则读知识库的 .env；都拿不到时写 unknown，保证缓存可溯源。"""
    for var in ("PVDB_AI_SUMMARY_MODEL", "AI_MODEL"):
        val = (os.environ.get(var) or "").strip()
        if val:
            return val
    try:
        with open("/opt/plant_virus_db/.env", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("AI_MODEL="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    except Exception:
        pass
    return "unknown"


AI_SUMMARY_MODEL = _ai_summary_model()


def _ai_slug_ok(slug):
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,120}", slug or ""))


def _ai_cache_path(slug, lang):
    return os.path.join(_AI_SUMMARY_DIR, "%s.%s.json" % (slug, lang))


def _ai_data_version():
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                               "data", "site", "DATA_VERSION"), encoding="utf-8") as fh:
            text = fh.read(2000)
        m = re.search(r"^VERSION\s*=\s*([^\n\r]+)", text, re.M)
        if m:
            return m.group(1).strip()[:120]
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line[:120]
        return ""
    except Exception:
        return ""


def _ai_read_cache(slug, lang):
    if not _ai_slug_ok(slug):
        return None
    path = _ai_cache_path(slug, lang)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("schema") != _AI_SUMMARY_SCHEMA:
            return None
        if int(data.get("prompt_ver") or 0) != _AI_SUMMARY_CACHE_VER:
            return None
        if not (data.get("answer") or "").strip():
            return None
        return data
    except Exception:
        return None


def _ai_db_counts(slug):
    """Authoritative counts for the payload (sequences/hosts/countries/hosts_curated)."""
    out = {}
    try:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        seq_p = os.path.join(base, "data", "site", "virus_omics", slug + ".sequences.json")
        if os.path.exists(seq_p):
            with open(seq_p, encoding="utf-8") as fh:
                out["sequences"] = int(json.load(fh).get("total") or 0)
        prof_p = os.path.join(base, "data", "site", "virus_pages", slug + ".json")
        if os.path.exists(prof_p):
            with open(prof_p, encoding="utf-8") as fh:
                c = (json.load(fh).get("counts") or {})
            out["hosts"] = int(c.get("hosts") or 0)
            out["countries"] = int(c.get("countries") or 0)
            out["primers"] = int(c.get("primers") or 0)
    except Exception:
        pass
    return out


def _ai_write_cache(slug, lang, name, ictv, data):
    if not _ai_slug_ok(slug):
        return None
    try:
        os.makedirs(_AI_SUMMARY_DIR, exist_ok=True)
        db_counts = _ai_db_counts(slug)
        answer = data.get("answer") or ""
        ai_nums = sorted({int(x.replace(",", "")) for x in
                          re.findall(r"(\d[\d,]{2,})\s*(?:条序列|条 accession|sequence records|sequences)", answer)})
        mism = [n for n in ai_nums if db_counts and n not in
                {db_counts.get("sequences"), db_counts.get("hosts"), db_counts.get("countries")}]
        payload = {
            "schema": _AI_SUMMARY_SCHEMA,
            "db_counts": db_counts,
            "number_qc": ("numbers_in_text_differ_from_db" if mism else "ok"),
            "ai_numbers_seen": ai_nums,
            "slug": slug,
            "name": name or "",
            "ictv": ictv or "",
            "lang": lang,
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prompt_ver": _AI_SUMMARY_CACHE_VER,
            "data_version": _ai_data_version(),
            "model": AI_SUMMARY_MODEL,
            "route": data.get("route") or "",
            "answer": data.get("answer") or "",
            "sources": (data.get("sources") or [])[:40],
            "evidence": data.get("evidence") or {},
        }
        path = _ai_cache_path(slug, lang)
        tmp = "%s.tmp.%d" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return payload
    except Exception as exc:
        print("[ai-summary] cache write failed for %s/%s: %s" % (slug, lang, exc), flush=True)
        return None


def _ai_db_facts(sp):
    """平台库内事实（独立于知识库 RAG）：分类、基因组、寄主、地理、传播、平台资源覆盖。
    参考 /api/chat 植物病毒 AI 助手的做法——把库里确凿的数据直接注入 prompt，
    模型对这些字段必须直接采用，不得再写「知识库暂无」。返回多行中文文本。"""
    try:
        keys = {n.strip().lower() for n in _lookup_names(sp)} | {sp.strip().lower()}
        lines = []

        # (a) 介体/传播库（src/tools/plant_insect：实验验证 + WUR 文献补充）
        canon = VECTOR_INDEX.get(_vnorm(sp)) or next(
            (VECTOR_INDEX[k] for k in keys if k in VECTOR_INDEX), None)
        if canon:
            rec = VECTOR_DB[canon]
            fam = (rec.get("family") or "").strip()
            gen = (rec.get("genus") or "").strip()
            if fam and fam != "Unknown":
                lines.append("- 分类(传播库): 科=%s；属=%s" % (fam, gen or "未给出"))
            routes = [str(r) for r in (rec.get("transmission_routes") or []) if r]
            if routes:
                lines.append("- 传播途径(实证): %s" % ", ".join(routes[:10]))
            vecs = [str(v) for v in (rec.get("vectors") or []) if v]
            lines.append("- 传毒介体(实证): %s" % (", ".join(vecs[:8]) if vecs else "无已知介体"))
            vhosts = [str(h) for h in (rec.get("hosts") or []) if h]
            if vhosts:
                lines.append("- 传播库寄主: %s" % ", ".join(vhosts[:8]))

        # (b) Explorer 序列库（df_global，约 20 万条 NCBI 记录）
        org_l = df_global["Organism"].astype(str).str.lower()
        sub = df_global[org_l.isin(keys)]
        if not sub.empty:
            fams = [str(x) for x in sub["Family"].dropna().unique() if str(x) not in ("", "Unknown")]
            if fams:
                lines.append("- 科(序列库): %s" % ", ".join(fams[:3]))
            if "Molecule_Type2" in sub.columns:
                mols = [str(x) for x in sub["Molecule_Type2"].dropna().unique()
                        if str(x) not in ("", "Unknown", "nan")]
                if mols:
                    lines.append("- 基因组类型(序列库): %s" % ", ".join(mols[:4]))
            seg = sub["Category_Type"].dropna().unique().tolist()
            if seg:
                seg_zh = {"Segmented": "分节段", "NonSegmented": "不分节段"}
                lines.append("- 基因组分节: %s" % "、".join(seg_zh.get(str(s), str(s)) for s in seg))
            lens = sub["FullSequenceLength"].dropna()
            if len(lens):
                lines.append("- 序列长度范围(库内): %s–%s nt" % (
                    format(int(lens.min()), ","), format(int(lens.max()), ",")))
            hosts = sub[sub["Host_Name"].astype(str) != "Unknown"]["Host_Name"].value_counts()
            if len(hosts):
                lines.append("- 寄主(按测序记录数): %s" % ", ".join(
                    "%s(%s)" % (h, c) for h, c in hosts.head(8).items()))
            countries = sub[sub["Country"].astype(str) != "Unknown"]["Country"].value_counts()
            if len(countries):
                lines.append("- 地理分布(按记录数,共%d国/地区): %s" % (
                    len(countries),
                    ", ".join("%s(%s)" % (c, n) for c, n in countries.head(8).items())))
            cm = NAME_MAP_CACHE.get(sp.strip().lower()) or {}
            alias = [cm.get(k, "").strip() for k in ("ICTV_Name", "Common_Name", "Abbreviation")]
            alias = [a for a in alias if a]
            _zn, _zi, _za, zhname, _zq = _ai_resolve_names(sp)
            if zhname:
                alias.append("中文名：%s" % zhname)
            if alias:
                lines.append("- 物种别名: %s" % "；".join(alias))
            lines.insert(0, "- Explorer 序列记录: %d 条 accession, 年份 %d–%d, 覆盖 %d 个国家/地区" % (
                len(sub), int(sub["Year"].min()), int(sub["Year"].max()),
                len({str(c).strip() for c in sub["Country"].dropna()
                     if str(c).strip().lower() not in ("", "unknown", "na", "n/a")})))

        # (c) 平台资源覆盖
        res = []
        try:
            if _has_profile(sp):
                res.append("参考档案(Profile)已有专页")
        except Exception:
            pass
        try:
            n_primer = len(_primer_rows_for(list(keys)))
            if n_primer:
                res.append("引物库 %d 组引物" % n_primer)
        except Exception:
            pass
        try:
            n_model = _struct_model_count(sp)
            if n_model:
                res.append("结构库收录该物种 3D 模型 %d 个" % int(n_model))
        except Exception:
            pass
        if res:
            lines.append("- 平台资源: %s" % "；".join(res))

        return "\n".join(lines) if lines else ""
    except Exception:
        return ""  # 事实聚合失败不阻塞生成，退回纯知识库模式



# -----------------------------------------------------------------------------
# Evidence-pack compatibility layer (pilot packs in data/site/virus_evidence)
# -----------------------------------------------------------------------------
_EVIDENCE_DIR = os.path.normpath(
    os.path.join(_cur_dir, "..", "..", "..", "data", "site", "virus_evidence")
)


def _ev_norm(value) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


@lru_cache(maxsize=8)
def _evidence_packs(lang: str = "zh"):
    packs = []
    pattern = os.path.join(_EVIDENCE_DIR, "*.%s.json" % ("en" if lang == "en" else "zh"))
    for path in sorted(__import__("glob").glob(pattern)):
        try:
            with open(path, encoding="utf-8") as fh:
                pack = json.load(fh)
        except (OSError, ValueError):
            continue
        names = set()
        nm = pack.get("names") or {}
        for key in ("primary", "acronyms", "synonyms", "dpv_aliases"):
            for name in nm.get(key) or []:
                if name:
                    names.add(_ev_norm(name))
        for key in ("name", "ictv", "slug"):
            if pack.get(key):
                names.add(_ev_norm(pack[key]))
        packs.append((frozenset(names), pack))
    return tuple(packs)


@lru_cache(maxsize=4096)
def _evidence_pack_for(name: str, lang: str = "zh"):
    """Return the committed pilot evidence pack for a virus name, or None."""
    key = _ev_norm(name)
    if not key:
        return None
    for names, pack in _evidence_packs("en" if lang == "en" else "zh"):
        if key in names:
            return pack
    return None


def _evidence_prompt_and_sources(pack, lang: str = "zh"):
    """Build the EVIDENCE PACK prompt block and the [E#] source list."""
    if not pack:
        return "", []
    zh = (lang != "en")
    limit = int((pack.get("quality") or {}).get("text_limit_chars") or 1200)
    title = "%s / %s" % (pack.get("name") or "", pack.get("ictv") or "")
    lines = [("EVIDENCE PACK（%s）" if zh else "EVIDENCE PACK (%s)") % title]
    sources = []
    for index, src in enumerate(pack.get("sources") or [], start=1):
        sid = (src.get("id") or "E%d" % index).strip()
        rec = dict(src)
        rec["id"] = sid
        sources.append(rec)
        text = str(src.get("text") or "")[:limit]
        label = src.get("title") or src.get("source") or src.get("type") or "source"
        lines.append("[%s] %s — %s" % (sid, label, text))
        loc = src.get("url") or (("doi:" + str(src["doi"])) if src.get("doi") else "") or (
            ("pmid:" + str(src["pmid"])) if src.get("pmid") else ""
        )
        if loc:
            lines.append("    source: %s" % loc)
        if src.get("license") or src.get("attribution"):
            lines.append("    license: %s; attribution: %s" % (
                src.get("license") or "", src.get("attribution") or ""))
    claims = pack.get("claims") or []
    if claims:
        lines.append(("CLAIMS（用 [C#] 指代，回答中用 [E#] 引用来源）" if zh
                      else "CLAIMS (use [C#] here; cite [E#] in the answer)"))
        for claim in claims:
            lines.append("[%s] [%s] %s" % (
                claim.get("id") or "C?", claim.get("source_id") or "E?",
                str(claim.get("sentence") or "")[:limit]))
    return "\n".join(lines), sources


def _ai_public_sources(data):
    """Normalise the public source list; KB sources have id=None, evidence E#."""
    return [dict(src, id=src.get("id")) for src in (data.get("sources") or [])]


def _ai_summary_prompt(sp, lang, facts="", evidence_block=""):
    fact_block = ""
    if facts:
        if lang == "en":
            fact_block = (
                "\nAuthoritative DATABASE FACTS from this platform (verified records; for any field "
                "given below you MUST adopt it and must NOT write \"knowledge base has no entry\"; the "
                "knowledge base is only for mechanism/background the facts do not cover):\n%s\n" % facts
            )
        else:
            fact_block = (
                "\n平台数据库权威事实（已核实记录；凡下面给出的字段必须直接采用，不得写“知识库暂无”；"
                "知识库只用于补充这些事实之外的作用机制与背景）：\n%s\n" % facts
            )
    if evidence_block:
        fact_block = (fact_block or "") + "\n" + evidence_block + "\n"
    if lang == "en":
        return (
            "Use the knowledge base to write a detailed, structured dossier of the plant virus \"%s\". "
            "Start with a two-paragraph Overview (what the virus is, why it matters), then output a "
            "compact Fact sheet as a Markdown table with rows: Family | Genus | Genome | Virion | Host range | "
            "Symptoms | Vectors | Geographic distribution. For the Symptoms row, use knowledge-base evidence "
            "(leaf/fruit/root symptoms, severity); write \"no symptom records\" only if neither source has any. "
            "Then use exactly these numbered sections: "
            "1) Taxonomy; 2) Genome and proteins (size, segmentation, ORFs, key proteins and their functions); "
            "3) Hosts and symptoms (describe symptoms explicitly); 4) Transmission and vectors; "
            "5) Epidemiology and geographic distribution; "
            "6) Detection and primers (assay types, target genes, primer/co-probe availability); "
            "7) Management and control; 8) Research and economic importance. "
            "Write 700–1000 words in flowing academic prose; short Markdown lists and the one table are allowed. "
            "Use only knowledge-base fragments, database records and the DATABASE FACTS below; cite every key "
            "claim drawn from the knowledge base as [n], and write \"knowledge base has no entry\" only for "
            "fields where neither source has information. Do not invent facts. NUMERIC RULE: never generate any count yourself; any number of sequences/hosts/countries/primers/papers must be copied verbatim from DATABASE FACTS, and if a count is absent from the facts omit the number entirely.%s"
        ) % (sp, fact_block)
    return (
        "请基于知识库为植物病毒「%s」撰写一份详尽的结构化档案。先写两段「概览」（它是什么、为何重要），"
        "再输出一张「速览表」（Markdown 表格，行：科 | 属 | 基因组 | 病毒粒子 | 寄主范围 | 症状 | 介体 | 地理分布）。"
        "其中「症状」行必须基于知识库证据写实（叶/果/根的具体症状与严重度），两类来源都没有时才写“暂无症状记录”；"
        "之后严格按以下编号小标题展开："
        "1) 分类地位；2) 基因组与蛋白（大小、分节、ORF 数量、关键蛋白及其功能）；"
        "3) 寄主范围与症状（症状必须具体展开：部位、类型、严重度）；4) 传播与介体；5) 流行与地理分布；"
        "6) 检测与引物（检测方法、靶基因、引物/探针可得性）；7) 防控与管理；8) 研究与经济意义。"
        "全文 1000–1500 字，学术散文体，可穿插简短列表与上面唯一一张表格。"
        "速览表各行优先采用下方「平台数据库权威事实」，知识库用于补充叙述；"
        "只有两类来源都没有的字段才标注“知识库暂无”。"
        "只使用知识库片段、库内数据和下方事实，来自知识库的关键结论一律用 [n] 标注；不要编造。数字纪律：不要自行生成任何计数，序列/寄主/国家/引物/文献等数量必须逐字采用下方「平台数据库权威事实」，事实中没有的计数一律不写数字。%s"
    ) % (sp, fact_block)


def _ai_summary_query(sp, lang, refresh=False):
    """Return (payload, error). Cached for 24 h unless refresh is set.
    缓存键带版本号：prompt/事实注入逻辑升级后旧缓存自然失效。"""
    key = ((sp or "").strip().lower(), lang, _AI_SUMMARY_CACHE_VER)
    now = time.time()
    if not refresh:
        hit = _AI_SUMMARY_CACHE.get(key)
        if hit and now - hit[0] < _AI_SUMMARY_TTL:
            return hit[1], None
    try:
        import requests
        pack = _evidence_pack_for(sp, "en" if lang == "en" else "zh")
        ev_block, ev_sources = _evidence_prompt_and_sources(pack, lang)
        resp = requests.post(_KB_QUERY_URL, json={"query": _ai_summary_prompt(sp, lang, _ai_db_facts(sp), ev_block)}, timeout=150)
        if resp.status_code != 200:
            return None, "knowledge base returned HTTP %s" % resp.status_code
        data = resp.json()
        if ev_sources:
            data["sources"] = list(data.get("sources") or []) + ev_sources
            data["evidence_pack"] = pack.get("slug") if pack else ""
    except Exception as exc:
        return None, "knowledge base is unavailable: %s" % exc
    if not isinstance(data, dict) or not (data.get("answer") or "").strip():
        return None, "knowledge base returned no answer"
    if len(_AI_SUMMARY_CACHE) >= _AI_SUMMARY_CACHE_MAX:
        _AI_SUMMARY_CACHE.pop(next(iter(_AI_SUMMARY_CACHE)), None)
    _AI_SUMMARY_CACHE[key] = (now, data)
    return data, None


@server.route("/explorer/api/virus-summary")
def _api_virus_summary():
    """JSON endpoint used by the static /viruspage/ dossier.

    Flow:
      1. /viruspage/ reads data/site/virus_ai_summaries/<slug>.<lang>.json
         directly — a pre-generated summary never touches this endpoint.
      2. If that file is missing (or refresh=1), this endpoint generates once,
         writes the file atomically, and returns it.
      3. Non-local callers are limited to 4 generations/minute; local batch
         jobs (127.0.0.1) are exempt.
    """
    from flask import jsonify, request

    name = (request.args.get("name") or "").strip()
    ictv = (request.args.get("ictv") or "").strip()[:200]
    slug = (request.args.get("slug") or "").strip().lower()
    lang = "en" if (request.args.get("lang") or "").lower() == "en" else "zh"
    refresh = (request.args.get("refresh") or "").lower() in ("1", "true", "yes")
    if not _ai_slug_ok(slug):
        return jsonify({"ok": False, "error": "valid slug is required"}), 400
    bundle_path = os.path.join(os.path.dirname(_AI_SUMMARY_DIR), "virus_pages", slug + ".json")
    if not os.path.exists(bundle_path):
        return jsonify({"ok": False, "error": "unknown virus slug: %s" % slug}), 404

    # 1) disk cache (pre-generated or an earlier on-demand run)
    if not refresh:
        cached = _ai_read_cache(slug, lang)
        if cached:
            resp = jsonify({
                "ok": True,
                "cached": True,
                "source": "disk",
                "slug": slug,
                "name": cached.get("name") or name,
                "ictv": cached.get("ictv") or ictv,
                "lang": lang,
                "generated": cached.get("generated") or "",
                "prompt_ver": cached.get("prompt_ver"),
                "data_version": cached.get("data_version") or "",
                "model": cached.get("model") or AI_SUMMARY_MODEL,
                "answer": cached.get("answer") or "",
                "sources": cached.get("sources") or [],
                "route": cached.get("route") or "",
                "evidence": cached.get("evidence") or {},
            })
            resp.headers["Cache-Control"] = "no-store"
            return resp

    # name 只在需要现场生成时必填；命中磁盘缓存时可直接用缓存里的 name。
    if not name or len(name) > 200:
        return jsonify({"ok": False, "error": "name is required (max 200 chars)"}), 400

    # 2) generation (rate-limited for non-local callers)
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    if ip not in ("127.0.0.1", "::1", "localhost"):
        now = time.time()
        hits = [t for t in _AI_API_HITS.get(ip, []) if now - t < 60]
        if len(hits) >= 4:
            resp = jsonify({"ok": False, "error": "rate limit: 4 summary generations per minute"})
            resp.headers["Cache-Control"] = "no-store"
            return resp, 429
        hits.append(now)
        _AI_API_HITS[ip] = hits

    data, err = _ai_summary_query(name, lang, refresh)
    if err:
        resp = jsonify({"ok": False, "error": err, "name": name, "lang": lang, "slug": slug})
        resp.headers["Cache-Control"] = "no-store"
        return resp, 503
    payload = _ai_write_cache(slug, lang, name, ictv, data) or {}
    resp = jsonify({
        "ok": True,
        "cached": False,
        "source": "generated",
        "slug": slug,
        "name": name,
        "ictv": ictv,
        "lang": lang,
        "generated": payload.get("generated") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "prompt_ver": _AI_SUMMARY_CACHE_VER,
        "data_version": payload.get("data_version") or _ai_data_version(),
        "model": payload.get("model") or AI_SUMMARY_MODEL,
        "answer": data.get("answer") or "",
        "sources": (data.get("sources") or [])[:40],
        "route": data.get("route") or "",
        "evidence": data.get("evidence") or {},
    })
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _ai_summary_markdown(sp, lang, data):
    """Export the summary (answer + sources) as plain Markdown for download."""
    zh = (lang != "en")
    lines = ["# AI Summary — %s" % sp, ""]
    lines.append(data.get("answer") or "")
    lines.append("")
    if data.get("route"):
        lines.append("route: %s" % data["route"])
    lines.append(("%d sources" if not zh else "%d 条来源") % len(data.get("sources") or []))
    lines.append("")
    lines.append("## Sources" if not zh else "## 来源")
    seen = set()
    for i, src in enumerate(data.get("sources") or [], start=1):
        title = (src.get("title") or "").strip()
        if not title:
            continue
        dedupe = (src.get("source"), title)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        url = src.get("url") or ""
        if not url and src.get("doi"):
            url = "https://doi.org/" + str(src["doi"])
        if not url and src.get("pmid"):
            url = "https://pubmed.ncbi.nlm.nih.gov/%s/" % src["pmid"]
        label = ((src.get("source") or "") + " · " + title) if src.get("source") else title
        lines.append("%d. [%s](%s)" % (i, label.replace("[", ""), url) if url else "%d. %s" % (i, label))
    return "\n".join(ln for ln in lines if ln is not None) + "\n"


def _ai_resolve_names(sp):
    """解析物种的各种名字：返回 (ncbi, ictv, abbr, zh, qid)。
    ncbi = Explorer 物种名（NCBI 口）；ictv/abbr 来自 name_mapping.tsv；
    zh/qid 来自维基数据中文映射（可能为空）。"""
    sp = (sp or "").strip()
    m = NAME_MAP_CACHE.get(sp.lower()) or {}
    ictv = (m.get('ICTV_Name') or '').strip()
    abbr = (m.get('Abbreviation') or '').strip()
    ent = ZH_NAME_CACHE.get(sp.lower())
    if not ent:
        for k in (ictv.lower(), abbr.lower()):
            if k and ZH_NAME_CACHE.get(k):
                ent = ZH_NAME_CACHE[k]
                break
    return sp, ictv, abbr, (ent or {}).get("zh", ""), (ent or {}).get("qid", "")


def _ai_quick_links(sp, lang):
    """外部数据库快捷链接（按目标库用对名字）：
    NCBI 系（Taxonomy/GenBank/PubMed）用 NCBI 名；ICTV/ViralZone 优先用 ICTV 学名；
    症状图库用 NCBI 名（图库按 virus_latin/virus 过滤）；中文名挂维基数据项。"""
    zh = (lang != "en")
    ncbi, ictv, _abbr, zhname, qid = _ai_resolve_names(sp)
    q = _urlq

    def chip(label, url, color="blue", border="#d0ebff", bg="#f7fbff"):
        return dmc.Anchor(
            label, href=url, target="_blank", size="xs", c=color,
            style={"border": "1px solid " + border, "borderRadius": "999px",
                   "padding": "1px 10px", "background": bg},
        )
    chips = [dmc.Text(("Quick links" if not zh else "外部数据库") + "：", size="xs", c="dimmed")]
    chips.append(chip("NCBI Taxonomy", "https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/www.cgi?name=" + q(ncbi)))
    chips.append(chip("GenBank", "https://www.ncbi.nlm.nih.gov/nuccore/?term=" + q(ncbi)))
    chips.append(chip("PubMed", "https://pubmed.ncbi.nlm.nih.gov/?term=" + q(ncbi)))
    chips.append(chip(("ICTV · %s" % ictv) if ictv else "ICTV",
                      "https://ictv.global/report/search?q=" + q(ictv or sp)))
    chips.append(chip("ViralZone", "https://viralzone.expasy.org/search?query=" + q(ictv or sp)))
    chips.append(chip(("Symptom photos" if not zh else "症状图库"),
                      "/photos/?q=" + q(ncbi), color="pink", border="#ffdeeb", bg="#fff0f6"))
    if zhname:
        zh_url = ("https://www.wikidata.org/wiki/" + qid) if qid else \
                 ("https://zh.wikipedia.org/wiki/" + q(zhname))
        chips.append(chip("中文 · %s" % zhname, zh_url, color="teal", border="#c3fae8", bg="#e6fcf5"))
    chips.append(dmc.Anchor(
        ("Ask Knowledge RAG →" if not zh else "在知识库追问 →"),
        href="/knowledge/?aq=" + q(ncbi), target="_blank", size="xs", c="blue",
    ))
    return dmc.Group(gap="xs", style={"flexWrap": "wrap", "rowGap": "4px"}, children=chips)


def _ai_summary_view(sp, data, lang):
    zh = (lang != "en")
    import re
    answer = data.get("answer") or ""
    sources = data.get("sources") or []
    # 引用标记 [n] → 页内锚点，点击跳到下方对应来源行（Markdown 表格里不动）。
    def _cite(m):
        n = m.group(1)
        if n.startswith("E"):
            if n not in {str(s.get("id")) for s in sources}:
                return m.group(0)
        else:
            try:
                if not (1 <= int(n) <= len(sources)):
                    return m.group(0)
            except ValueError:
                return m.group(0)
        return "[[%s]](#src-%s)" % (n, n)
    answer = re.sub(r"\[((?:E\d{1,4})|(?:\d{1,3}))\](?!\()", _cite, answer)
    # 注意：不给 dcc.Markdown 传 link_target="_blank" —— 那是全局的，会把 [n] 的
    # 页内锚点(#src-n)也改成新标签页打开，引用跳转直接失效。外部链接的新窗口
    # 行为由 index_string 里的 .ai-md 点击代理脚本接管（只拦 http 开头的链接）。
    out = [html.Div(className="ai-md", children=[
        dcc.Markdown(answer, style={"fontSize": "13px", "lineHeight": "1.7"}),
    ])]

    evidence = data.get("evidence") or {}
    meta = []
    if data.get("route"):
        meta.append("route: %s" % data["route"])
    if evidence.get("coverage") is not None:
        meta.append("coverage: %.2f" % evidence["coverage"])
    meta.append(("%d sources" if not zh else "%d 条来源") % len(sources))
    out.append(dmc.Text(" · ".join(meta), size="xs", c="dimmed", mt="xs"))

    def _src_row(i, src):
        title = (src.get("title") or "").strip()
        if not title:
            return None
        label = ((src.get("source") or "") + " · " + title) if src.get("source") else title
        dedupe = (src.get("source"), title)
        if dedupe in _src_row_seen:
            return None
        _src_row_seen.add(dedupe)
        if len(label) > 150:
            label = label[:149].rstrip() + "…"
        url = src.get("url") or ""
        if not url and src.get("doi"):
            url = "https://doi.org/" + str(src["doi"])
        if not url and src.get("pmid"):
            url = "https://pubmed.ncbi.nlm.nih.gov/%s/" % src["pmid"]
        head = html.Span("[%d] " % i,
                         style={"color": "#1f6fa9", "fontWeight": 600, "marginRight": "4px"})
        if url:
            link = dmc.Anchor(label, href=url, target="_blank", size="xs", c="blue")
        else:
            link = dmc.Text(label, size="xs", c="dimmed", style={"display": "inline"})
        return html.Div([head, link], id="src-%d" % i,
                        style={"scrollMarginTop": "12px"})
    _src_row_seen = set()
    rows, extra_rows = [], []
    for i, src in enumerate(sources, start=1):
        row = _src_row(i, src)
        if row is None:
            continue
        (rows if len(rows) < 8 else extra_rows).append(row)
    if rows:
        out.append(html.Hr(style={"margin": "8px 0", "borderColor": "#e6eef5"}))
        out.append(dmc.Text("Sources" if not zh else "来源", size="xs", fw=600))
        out.append(html.Div(rows, style={"display": "flex", "flexDirection": "column", "gap": "2px"}))
        if extra_rows:
            # dmc 2.8 的 Accordion 无 defaultValue：不传即为全收起
            out.append(dmc.Accordion(chevronSize="xs", children=[
                dmc.AccordionItem(value="more", children=[
                    dmc.AccordionControl(
                        dmc.Text(("More sources (%d)" if not zh else "更多来源（%d）") % len(extra_rows),
                                 size="xs", c="dimmed"),
                    ),
                    dmc.AccordionPanel(html.Div(extra_rows, style={
                        "display": "flex", "flexDirection": "column", "gap": "2px"})),
                ]),
            ], style={"marginTop": "2px"}))
    out.append(dmc.Group(gap="md", mt="xs", style={"flexWrap": "wrap"}, children=[
        dmc.Anchor("Continue in Knowledge RAG →" if not zh else "在知识库中继续提问 →",
                   href="/knowledge/?aq=" + _urlq(sp), target="_blank", size="xs", c="blue"),
        dmc.Anchor("Primers →", href="/primers/search?q=" + _urlq(sp),
                   target="_blank", size="xs", c="blue"),
    ]))
    return out




app.index_string = '''<!DOCTYPE html>
<html>
<head>{%metas%}<title>{%title%}</title><meta name="description" content="Plant Virus Explorer: interactive dashboard to explore plant viruses by taxonomy, genome structure, molecular type, host, vector, symptom, geography and time period."><link rel="canonical" href="https://39.106.101.94/explorer/">{%favicon%}{%css%}
<style>
/* TabsPanel 是 flex 子项，默认 min-width:auto 会被宽内容（DataTable 15 列）
   撑到比容器更宽（实测 1664px vs 容器 1461px），右侧被裁到视口外。
   min-width:0 允许它收缩，表格改为在自身容器内横向滚动。 */
.mantine-Tabs-panel{min-width:0}
/* 横排标签在窄屏允许换行成两行，而不是把标签压扁或溢出。 */
@media(max-width:1200px){
  .mantine-Tabs-list:not([data-orientation="vertical"]){flex-wrap:wrap}
}
/* Plotly 的 SVG 在渲染时按当时容器宽度定尺寸，之后容器变窄（窗口缩小、Tab 从
   display:none 切回、栅格重排）都不会自动重算，实测会撑出横向滚动条。
   这里给图表容器兜底：不允许子元素把版面撑宽。 */
.js-plotly-plot, .js-plotly-plot .plot-container, .js-plotly-plot .svg-container{max-width:100%!important}
/* DataTable markdown 单元格（Accession 链接列）里的 <p> 带 1em 上下默认 margin，
   单元格高度被顶到 ~45px，整表行高跟着变高。清零让行高回归单行文本的自然高度。 */
.dash-spreadsheet .cell-markdown p{margin:0}
/* ── AI Summary 正文（.ai-md）────────────────────────────────────
   dcc.Markdown 渲染的 GFM 表格默认无边框无底色，速览表糊成一片纯文本；
   引用锚点 [n] 需要可辨识的链接样式。以下样式仅作用于 AI Summary 正文。 */
.ai-md table{border-collapse:collapse;margin:10px 0;width:100%;font-size:12.5px;display:table}
.ai-md th,.ai-md td{border:1px solid #e3e9f0;padding:5px 9px;text-align:left;vertical-align:top}
.ai-md thead th{background:#f1f5f9;font-weight:600;white-space:nowrap}
.ai-md tbody tr:nth-child(even){background:#fafcfe}
.ai-md h1{font-size:1.35em;margin:16px 0 8px}
.ai-md h2{font-size:1.18em;margin:14px 0 6px}
.ai-md h3{font-size:1.05em;margin:12px 0 5px}
.ai-md p{margin:7px 0}
.ai-md li{margin:3px 0}
.ai-md a{color:#1f6fa9}
.ai-md a[href^="#"]{font-weight:600;text-decoration:none}
.ai-md blockquote{margin:6px 0;padding:2px 12px;border-left:3px solid #d0ebff;color:#495057}
.ai-md code{background:#f1f3f5;padding:1px 4px;border-radius:3px;font-size:12px}
</style>
</head>
<body><script src="/lib/site-nav.js?v=14"></script>{%app_entry%}<footer>{%config%}{%scripts%}{%renderer%}</footer>
<script>
/* AI Summary 正文（.ai-md）里的外部链接新窗口打开；[n] 的 #src-n 页内引用
   保持本页锚点跳转。dcc.Markdown 的 link_target 是全局开关（会把页内锚点也
   改成 target=_blank），所以这里用点击代理只拦 http(s) 链接。 */
document.addEventListener('click', function(e){
  var t = e.target;
  if (!t || !t.closest) return;
  var a = t.closest('.ai-md a');
  if (!a) return;
  var href = a.getAttribute('href') || '';
  if (href.indexOf('http:') === 0 || href.indexOf('https:') === 0) {
    e.preventDefault();
    window.open(href, '_blank', 'noopener');
  }
});
</script>
<script src="/lib/ai-assistant.js?v=11" data-context="explorer" defer></script>
<script src="/reference/i18n.js"></script>
<script>setTimeout(function(){PVDB_i18n.init({navSelector:"nav"});},800);</script>
<script>
/* 地理图（Choropleth/Scattergeo）world_110m.json 底图
   默认从 https://cdn.plot.ly/ 拉取，国内访问慢或被拦截时地图只剩经纬网。
   改为本地 /lib/world_110m.json（136KB，已随站点部署）。须在图形渲染前设置。 */
(function(){
  function setTopo(){
    try {
      if (window.Plotly && window.Plotly.setPlotConfig) {
        window.Plotly.setPlotConfig({topojsonURL: '/lib/'});
        return true;
      }
    } catch (e) {}
    return false;
  }
  if (!setTopo()) {
    var tries = 0;
    var timer = setInterval(function(){
      if (setTopo() || ++tries > 100) clearInterval(timer);
    }, 100);
  }
})();
</script>
<script>
/* 容器尺寸变化时让 Plotly 重排。responsive=True 只监听 window.resize，
   漏掉「Tab 从 hidden 切回可见」「栅格因侧栏/滚动条变化」两种情况。
   注意：这类图必须用 relayout({width}) —— Plots.resize() 实测对它们无效
   （调用后 _fullLayout.width 仍是旧值，SVG 照样溢出）。 */
(function(){
  if (!window.ResizeObserver) return;
  var pending = null;

  function fit(p){
    if (!p._fullLayout || !p.clientWidth) return;
    if (Math.abs(p._fullLayout.width - p.clientWidth) < 1) return;
    try { window.Plotly.relayout(p, {width: p.clientWidth, autosize: true}); } catch (err) {}
  }

  var ro = new ResizeObserver(function(entries){
    var hit = false;
    entries.forEach(function(e){
      if (e.target.classList && e.target.classList.contains('js-plotly-plot')) hit = true;
    });
    if (!hit || pending) return;
    // 合并同一帧内的多次回调，避免布局抖动引发重排风暴
    pending = requestAnimationFrame(function(){
      pending = null;
      document.querySelectorAll('.js-plotly-plot').forEach(fit);
    });
  });

  function observeAll(){
    document.querySelectorAll('.js-plotly-plot').forEach(function(p){
      if (!p.__roWatched) { p.__roWatched = true; ro.observe(p); }
      fit(p);
    });
  }

  observeAll();
  // 面板内容是回调里异步生成的，需要持续补挂
  new MutationObserver(observeAll).observe(document.body, {childList:true, subtree:true});
  window.addEventListener('resize', observeAll);
  // Tab 切换不改变容器宽度（keepMounted），但会改变可见性 → 手动补一次
  document.addEventListener('click', function(e){
    if (e.target.closest && e.target.closest('[role="tab"]')) {
      setTimeout(observeAll, 120);
    }
  }, true);
})();
</script>
</body>
</html>'''

# Load name mapping into memory (shared cache)
import csv
from collections import Counter, defaultdict, OrderedDict
NAME_MAP_CACHE = {}
_map_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data", "site", "name_mapping.tsv")
if os.path.exists(_map_path):
    with open(_map_path, encoding='utf-8') as _mf:
        for _row in csv.DictReader(_mf, delimiter='\t'):
            NAME_MAP_CACHE[_row.get('Lookup_Key', '')] = _row
    print(f"Name mapping cache: {len(NAME_MAP_CACHE)} entries")

# 中文名映射（data/site/virus_names_zh_wikidata.tsv，维基数据源）：
# en_name/zh_alias -> {zh 中文名, qid 维基数据项}。文件可能尚未部署或缺某物种，全部按缺失处理。
ZH_NAME_CACHE = {}
_zh_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data", "site", "virus_names_zh_wikidata.tsv")
if os.path.exists(_zh_path):
    with open(_zh_path, encoding='utf-8') as _zf:
        for _row in csv.DictReader(_zf, delimiter='\t'):
            _zh = (_row.get('zh_name') or '').strip()
            _en = (_row.get('en_name') or '').strip()
            _note = (_row.get('note') or '').strip()
            _qid = _note.split('wikidata:')[-1].strip() if 'wikidata:' in _note else ''
            if not (_zh and _en):
                continue
            _ent = {"zh": _zh, "qid": _qid}
            ZH_NAME_CACHE.setdefault(_en.lower(), _ent)
            for _al in (_row.get('zh_alias') or '').replace('；', ';').split(';'):
                _al = _al.strip()
                if _al:
                    ZH_NAME_CACHE.setdefault(_al.lower(), _ent)
    print(f"Chinese name cache: {len(ZH_NAME_CACHE)} entries")

def _lookup_names(query):
    """Return [query, ICTV name, common name, abbreviation]"""
    result = {query.lower()}
    m = NAME_MAP_CACHE.get(query.lower(), {})
    for k in ('ICTV_Name', 'Common_Name', 'Abbreviation'):
        v = m.get(k, '').strip()
        if v: result.add(v.lower())
    return result

# ── Vector Transmission data (virus_vector_merged.json, generated by src/tools/plant_insect/build_vector_db.py) ──
import json as _json
VECTOR_DB = {}      # canonical_name -> merged virus record
VECTOR_INDEX = {}   # normalized name -> canonical_name (join key)

def _vnorm(s):
    return " ".join((s or "").strip().lower().split()).strip(".,;")

_vec_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "src/tools/plant_insect", "virus_vector_merged.json")
if os.path.exists(_vec_path):
    try:
        with open(_vec_path, encoding='utf-8') as _vf:
            _vraw = _json.load(_vf)
        for _v in _vraw.get("viruses", []):
            cname = _v["canonical_name"]
            VECTOR_DB[cname] = _v
            for _nm in [cname, _v.get("ictv_name", "")] + _v.get("matched_names", []):
                k = _vnorm(_nm)
                if k and k not in VECTOR_INDEX:
                    VECTOR_INDEX[k] = cname
        print(f"Vector DB: {len(VECTOR_DB)} viruses, {len(VECTOR_INDEX)} name keys")
    except Exception as _e:
        print(f"Vector DB load failed: {_e}")

def _vector_lookup(organism):
    """Look up vector records by Organism name and aliases (including NCBI→ICTV translation)."""
    for name in _lookup_names(organism):
        cn = VECTOR_INDEX.get(_vnorm(name))
        if cn:
            return VECTOR_DB[cn]
    # Supplement NCBI→ICTV name translation (bridge Explorer NCBI names ↔ VH ICTV names)
    ictv = _NCBI2ICTV.get(organism.strip().lower(), "")
    if ictv:
        cn = VECTOR_INDEX.get(_vnorm(ictv))
        if cn:
            return VECTOR_DB[cn]
    return None

# Transmission-route vocabulary (same categories as the Schematic Atlas).
_VEC_ROUTE_CATEGORY = {
    "aphid": "Aphid", "whitefly": "Whitefly", "leafhopper": "Leafhopper",
    "planthopper": "Planthopper", "thrips": "Thrips", "mite": "Mite",
    "beetle": "Beetle", "weevil": "Weevil", "mealybug": "Mealybug",
    "nematode": "Nematode", "plasmodiophorida": "Plasmodiophorid",
    "olpidiaceae": "Fungus/soil", "synchytriaceae": "Fungus/soil",
    "fungus": "Fungus/soil", "cuscuta": "Dodder", "bumblebee": "Pollen/bee",
    "grasshopper": "Grasshopper", "mirid": "Mirid",
}
_VEC_ROUTE_MODE = {
    "vegetative propagation": "Vegetative propagation",
    "sap transmissible": "Sap", "seed borne": "Seed",
    "soil borne": "Soil", "water borne": "Water",
}
_VEC_ROUTE_ORDER = {
    "thysanoptera": "Thrips", "trombidiformes": "Mite",
    "coleoptera": "Beetle", "plasmodiophorida": "Plasmodiophorid",
    "olpidiales": "Fungus/soil", "dorylaimida": "Nematode",
    "hymenoptera": "Pollen/bee",
}
_VEC_ROUTE_VECTOR = (
    ("aphid", "Aphid"), ("aphis", "Aphid"), ("myzus", "Aphid"),
    ("rhopalosiphum", "Aphid"), ("sitobion", "Aphid"), ("brevicoryne", "Aphid"),
    ("whitefl", "Whitefly"), ("bemisia", "Whitefly"), ("trialeurodes", "Whitefly"),
    ("leafhopper", "Leafhopper"), ("cicadell", "Leafhopper"),
    ("planthopper", "Planthopper"), ("delphac", "Planthopper"),
    ("thrips", "Thrips"), ("frankliniella", "Thrips"),
    ("mite", "Mite"), ("acari", "Mite"), ("tetranych", "Mite"),
    ("beetle", "Beetle"), ("nematode", "Nematode"),
    ("polymyxa", "Plasmodiophorid"), ("spongospora", "Plasmodiophorid"),
    ("fungus", "Fungus/soil"), ("olpidium", "Fungus/soil"),
)


def _vector_routes(record):
    """Route labels present in one merged vector record."""
    routes = set()
    vector_found = False
    for category in record.get("vector_categories") or []:
        key = _VEC_ROUTE_CATEGORY.get(str(category).strip().lower())
        if key:
            routes.add(key)
            vector_found = True
    for mode in record.get("transmission_routes") or []:
        low = str(mode).strip().lower()
        if not low or low.startswith("not "):
            continue
        key = _VEC_ROUTE_MODE.get(low)
        if key:
            routes.add(key)
    if not vector_found:
        for vector in record.get("vectors") or []:
            low = str(vector).lower()
            for needle, label in _VEC_ROUTE_VECTOR:
                if needle in low:
                    routes.add(label)
                    vector_found = True
                    break
    if not vector_found:
        for order in record.get("vector_orders") or []:
            key = _VEC_ROUTE_ORDER.get(str(order).strip().lower())
            if key:
                routes.add(key)
    return sorted(routes)


# ── Virus Profile (integrated from 8.virus_profile as an in-Explorer Dash page) ──
import glob, re, json as _pj, unicodedata as _ud
import config as _cfgmod
_PROFILE_BASE = os.path.dirname(os.path.abspath(_cfgmod.__file__))
_REF_TSV = _cfg.get("cluster_info", "")
_GENOME_DIR = os.path.join(_PROFILE_BASE, "data/genome_annotations")
_PAPERS_JSON = os.path.join(_PROFILE_BASE, "src/knowledge/literature_tracker", "papers.json")
_PRIMER_TSV = getattr(_cfgmod, "PRIMER_OUTPUTS", {}).get("reference_tsv", "")


# ── gbdraw 离线 genome map（src/tools/genome_maps 批量产物）──────────────────────────
# index.json 键为 ICTV 物种名；Explorer 的 Organism 是 NCBI 名 → build_profile 用
# canon（Species_ICTV）优先、NCBI 名兜底双查。SVG 由 nginx 在 /data/genome_maps/ 静态提供。
_GM_INDEX_PATH = os.path.join(_PROFILE_BASE, "data", "site", "genome_maps", "index.json")
_GM_BASE_URL = "/data/genome_maps/"
_GM_INDEX = None
_GM_INDEX_LOCK = threading.Lock()
_GM_BY_NAME = {}


def _gm_norm(s):
    """名称归一化（与 src/tools/genome_maps/lookup.py 同一套）。"""
    s = (s or "").lower().replace("_", " ")
    s = re.sub(r"[^a-z0-9\[\]().,\s-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _gm_base(s):
    """剥掉括号注 / strain|isolate|variant 后缀的基名。"""
    s = _gm_norm(s)
    for _ in range(4):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant)\s+.*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def _genome_maps_lookup(name):
    """物种名（ICTV 名 / NCBI 名 / slug）→ genome_maps index 条目；未命中 None。
    index 的 species 键是 slug，首次加载时另建 归一化名→条目 字典，查询 O(1)。"""
    global _GM_INDEX
    if _GM_INDEX is None:
        with _GM_INDEX_LOCK:
            if _GM_INDEX is None:
                try:
                    with open(_GM_INDEX_PATH, encoding="utf-8") as _f:
                        _GM_INDEX = _pj.load(_f)
                    _sp0 = _GM_INDEX.get("species") or {}
                    for _v in _sp0.values():
                        for _nm in (_v.get("name"), _v.get("display"), _v.get("virus_page")):
                            _nk = _gm_norm(_nm)
                            if _nk and _nk not in _GM_BY_NAME:
                                _GM_BY_NAME[_nk] = _v
                    print("genome_maps index: %d species, %d name keys" % (len(_sp0), len(_GM_BY_NAME)))
                except Exception as _e:
                    print("genome_maps index load failed (%s); gbdraw maps off" % _e)
                    _GM_INDEX = {}
    sp = (_GM_INDEX or {}).get("species") or {}
    q = (name or "").strip()
    if not sp or not q:
        return None
    if q in sp:
        return sp[q]
    nk = _gm_norm(q)
    hit = _GM_BY_NAME.get(nk)
    if hit:
        return hit
    bq = _gm_base(q)
    if bq and bq != nk:
        return _GM_BY_NAME.get(bq)
    return None
    return None
# ── /virus/* 兼容路由（8.virus_profile 独立应用已并入 explorer，不再单独部署）──
# 下载路由：build_profile 的注释文件链接仍指向 /virus/files/，由本进程直接服务
@server.route("/virus/files/<path:filepath>")
def _vp_files(filepath):
    import flask
    # 安全（审计 S4 路径穿越，2026-10-03）：必须把原始 filepath 交给 send_from_directory，
    # 由 Werkzeug safe_join 消毒。旧写法 os.path.join(_GENOME_DIR, filepath) 会先把 ".." 规范化，
    # 再对 dirname/basename 调 send_from_directory —— 等于绕过防护，可读任意文件
    # （服务以 root 运行，/etc/shadow、.env 均在射程内）。safe_join 对 ../ 直接抛 NotFound → 404。
    return flask.send_from_directory(_GENOME_DIR, filepath)

# 深链兼容：/virus/<物种> → 统一病毒全档页（/viruspage/）
@server.route("/virus/", defaults={"sub": ""})
@server.route("/virus/<path:sub>")
def _vp_redirect(sub):
    import flask
    from urllib.parse import quote
    if sub.startswith("files/"):
        return flask.redirect("/explorer/")
    target = "/viruspage/?q=" + quote(sub) if sub else "/viruspage/"
    return flask.redirect(target)

def _profile_species_list():
    out, seen = [], set()
    if os.path.exists(_REF_TSV):
        with open(_REF_TSV, encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                sp = (row.get("Species_ICTV", "") or row.get("Species_NCBI", "")).strip()
                if sp and sp not in seen:
                    seen.add(sp); out.append(sp)
    return sorted(out)

PROFILE_SPECIES = _profile_species_list()
print(f"Profile species: {len(PROFILE_SPECIES)}")

# Full.Info.tsv has NCBI→ICTV mapping for profile lookup (Explorer uses NCBI names, Ref uses ICTV names)
_NCBI2ICTV = {}
if os.path.exists(DATA_TSV):
    with open(DATA_TSV, encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            ncbi = (row.get("Species_NCBI", "") or "").strip()
            ictv = (row.get("Species_ICTV", "") or "").strip()
            if ncbi and ictv and ncbi.lower() not in _NCBI2ICTV:
                _NCBI2ICTV[ncbi.lower()] = ictv

# Profile 可选物种集合：ICTV 名 ∪ NCBI 名（Explorer 用 NCBI 名，参考库用 ICTV 名）
_PROFILE_NAME_SET = {s.strip().lower() for s in PROFILE_SPECIES if s}
_PROFILE_NAME_SET |= set(_NCBI2ICTV.keys())          # _NCBI2ICTV 的 key 已是小写 NCBI 名

# ── Coverage matrix + evidence beta (entity-page context) ─────────────
# Both files are produced by scripts/build_insight_pages.py. They are optional:
# if absent, the profile simply omits the corresponding panel.
_COVERAGE_TSV_PATH = os.path.join(_PROFILE_BASE, "src/tools/coverage_audit", "out", "coverage_matrix.tsv")
_EVIDENCE_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "evidence.json")
_CONTEXT_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "outbreak_context.json")
_REGULATORY_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "virus_regulatory_status.json")
_COVERAGE_INDEX = {}
_EVIDENCE_INDEX = {}
_CONTEXT_INDEX = {}
_REGULATORY_INDEX = {}
# Disease-layer index (scripts/build_disease_layers_index.py): reverse hooks from a
# virus profile to disease dossiers and the photo / control / quarantine views.
# Optional: when the file is absent the profile simply omits the panel.
_DISEASE_LAYERS_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "disease_layers_index.json")
_DISEASE_LAYERS = {}
try:
    if os.path.exists(_DISEASE_LAYERS_JSON_PATH):
        with open(_DISEASE_LAYERS_JSON_PATH, encoding="utf-8") as _dl_fh:
            _DISEASE_LAYERS = _json.load(_dl_fh)
except Exception as _dl_exc:
    print("[profile] disease layers index unavailable:", _dl_exc)
    _DISEASE_LAYERS = {}

# Literature-mining index (scripts/build_litmin_index.py): per-virus counts for the
# four sentence-level layers. Optional: absent file -> the profile panel is omitted.
_LITMIN_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "litmin_entity_index.json")
_LITMIN_INDEX = {}
try:
    if os.path.exists(_LITMIN_JSON_PATH):
        with open(_LITMIN_JSON_PATH, encoding="utf-8") as _lm_fh:
            _LITMIN_INDEX = (_pj.load(_lm_fh) or {}).get("entities", {})
except Exception as _lm_exc:
    print("[profile] literature-mining index unavailable:", _lm_exc)
    _LITMIN_INDEX = {}


def _litmin_norm(name):
    s = _ud.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not _ud.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _litmin_for(*names):
    for name in names:
        key = _litmin_norm(name)
        if key and key in _LITMIN_INDEX:
            return _LITMIN_INDEX[key]
    return None
_COVERAGE_DIM_LABELS = [
    ("sequence", "Sequence"), ("complete", "Complete genome"), ("host", "Host range"),
    ("vector", "Vector"), ("primer", "Primer"), ("structure", "Structure"),
    ("photo", "Photo"), ("symptom", "Symptom"), ("dpv", "DPV"), ("literature", "Literature"),
]


def _split_alias_names(value):
    return [x.strip().lower() for x in re.split(r"[;|,，、]", value or "") if x.strip()]


def _load_coverage_index():
    if not os.path.exists(_COVERAGE_TSV_PATH):
        return
    try:
        with open(_COVERAGE_TSV_PATH, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                rec = {
                    "ictv_name": (row.get("ictv_name") or "").strip(),
                    "family": (row.get("family") or "").strip(),
                    "genus": (row.get("genus") or "").strip(),
                    "n_countries": row.get("n_countries") or "",
                    "n_full": row.get("n_full") or "",
                    "n_complete": row.get("n_complete") or "",
                    "n_hosts_metadata": row.get("n_hosts_metadata") or "",
                    "n_hosts_curated": row.get("n_hosts_curated") or "",
                    "primers_count": row.get("primers_count") or "",
                    "structure_proteins": row.get("structure_proteins") or "",
                    "photos_count": row.get("photos_count") or "",
                    "n_papers": row.get("n_papers") or "",
                    "dims_present": [],
                    "priority_score": row.get("priority_score") or "",
                    "evidence_count": 0,
                }
                present = rec["dims_present"]
                if (row.get("n_full") or "").strip() not in ("", "0"):
                    present.append("sequence")
                if (row.get("n_complete") or "").strip() not in ("", "0"):
                    present.append("complete")
                if any((row.get(k) or "").strip() not in ("", "0")
                       for k in ("n_hosts_curated", "n_hosts_metadata")):
                    present.append("host")
                if (row.get("has_vector") or "").strip() == "1":
                    present.append("vector")
                if (row.get("primers_count") or "").strip() not in ("", "0"):
                    present.append("primer")
                if (row.get("structure_proteins") or "").strip() not in ("", "0"):
                    present.append("structure")
                if (row.get("photos_count") or "").strip() not in ("", "0"):
                    present.append("photo")
                if (row.get("has_symptom") or "").strip() == "1":
                    present.append("symptom")
                if (row.get("has_dpv") or "").strip() == "1":
                    present.append("dpv")
                if (row.get("n_papers") or "").strip() not in ("", "0"):
                    present.append("literature")
                rec["n_dims_present"] = len(present)
                for alias in [rec["ictv_name"].lower()] + _split_alias_names(row.get("ncbi_names")):
                    if alias:
                        _COVERAGE_INDEX.setdefault(alias, rec)
    except Exception as exc:
        print(f"Coverage index load failed: {exc}")
        return
    print(f"Coverage index: {len(_COVERAGE_INDEX)} name keys")


def _load_evidence_index():
    if not os.path.exists(_EVIDENCE_JSON_PATH):
        return
    try:
        with open(_EVIDENCE_JSON_PATH, encoding="utf-8") as fh:
            data = _pj.load(fh)
        for rec in data or []:
            sp = (rec.get("species") or "").strip().lower()
            if sp:
                _EVIDENCE_INDEX.setdefault(sp, []).append(rec)
    except Exception as exc:
        print(f"Evidence index load failed: {exc}")
        return
    print(f"Evidence index: {sum(len(v) for v in _EVIDENCE_INDEX.values())} records, "
          f"{len(_EVIDENCE_INDEX)} species")


_load_coverage_index()
_load_evidence_index()


def _load_context_index():
    if not os.path.exists(_CONTEXT_JSON_PATH):
        return
    try:
        with open(_CONTEXT_JSON_PATH, encoding="utf-8") as fh:
            data = _pj.load(fh)
        for rec in data or []:
            for key in (rec.get("virus_ictv_name"), rec.get("pest_name_raw")):
                key = (key or "").strip().lower()
                if key:
                    _CONTEXT_INDEX.setdefault(key, []).append(rec)
        for rows in _CONTEXT_INDEX.values():
            rows.sort(key=lambda r: r.get("date") or "", reverse=True)
    except Exception as exc:
        print(f"Outbreak context index load failed: {exc}")
        return
    print(f"Outbreak context index: {sum(len(v) for v in _CONTEXT_INDEX.values())} events, "
          f"{len(_CONTEXT_INDEX)} keys")


_load_context_index()


def _load_regulatory_index():
    if not os.path.exists(_REGULATORY_JSON_PATH):
        return
    try:
        with open(_REGULATORY_JSON_PATH, encoding="utf-8") as fh:
            data = _pj.load(fh)
        for rec in data or []:
            for key in (rec.get("virus_ictv_name"), rec.get("virus_name_raw")):
                key = (key or "").strip().lower()
                if key:
                    _REGULATORY_INDEX.setdefault(key, []).append(rec)
        for rows in _REGULATORY_INDEX.values():
            rows.sort(key=lambda r: (r.get("jurisdiction_id") or "", r.get("status_group") or ""))
    except Exception as exc:
        print(f"Regulatory index load failed: {exc}")
        return
    print(f"Regulatory index: {sum(len(v) for v in _REGULATORY_INDEX.values())} rows, "
          f"{len(_REGULATORY_INDEX)} keys")


_load_regulatory_index()

# ── Symptom table (data/site/symptom_table.json) ──────────────────────
# 物种页此前只有「Symptom」覆盖率徽章和 /photos/ 外链，看不到症状本身。
# 这里把线上症状表按别名索引进内存，让 Profile 直接展示 virus → symptom 关联。
_SYMPTOM_TABLE_PATH = os.path.join(_PROFILE_BASE, "data", "site", "symptom_table.json")
_SYMPTOM_NORM = _VIRUS_NAMES.norm if _VIRUS_NAMES is not None else (lambda s: (s or "").strip().lower())
_SYMPTOM_INDEX = None
_SYMPTOM_GRADE_RANK = {"A": 0, "A_pdf": 0, "A_epmc": 1, "B": 1, "B_web_high": 1,
                       "C": 2, "C_web_page": 2, "C_web_ctx": 3, "legacy": 4, "": 4}
_SYMPTOM_SOURCE_RANK = {"DPV": 0, "EPPO": 1, "verified_evidence": 2, "PDF": 3}


def _symptom_index():
    """Lazy-load symptom_table.json → {by_id, by_norm, rows}；索引只建一次。"""
    global _SYMPTOM_INDEX
    if _SYMPTOM_INDEX is not None:
        return _SYMPTOM_INDEX
    by_id, by_norm, rows = {}, {}, []
    if os.path.exists(_SYMPTOM_TABLE_PATH):
        try:
            with open(_SYMPTOM_TABLE_PATH, encoding="utf-8") as fh:
                data = _pj.load(fh)
            idx = _VIRUS_NAMES.names if (_VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready) else None
            for rec in data or []:
                if not isinstance(rec, dict):
                    continue
                rows.append(rec)
                keys, ids = set(), set()
                for fld in ("virus", "ictv"):
                    val = (rec.get(fld) or "").strip()
                    if not val:
                        continue
                    keys.add(_SYMPTOM_NORM(val))
                    if idx is not None:
                        ids.update(idx.ids(val))
                for key in keys:
                    by_norm.setdefault(key, []).append(rec)
                for i in ids:
                    by_id.setdefault(i, []).append(rec)
            print(f"Symptom index: {len(rows)} rows, {len(by_id)} alias ids, "
                  f"{len(by_norm)} name keys")
        except Exception as exc:
            print(f"Symptom index load failed: {exc}")
    _SYMPTOM_INDEX = {"by_id": by_id, "by_norm": by_norm, "rows": rows}
    return _SYMPTOM_INDEX


def _symptom_sort_key(rec):
    grade = (rec.get("grade") or rec.get("evidence_grade") or "").strip()
    source = (rec.get("source") or "").strip()
    no_tags = 0 if (rec.get("symptoms_std") or rec.get("symptoms")) else 1
    return (no_tags, _SYMPTOM_GRADE_RANK.get(grade, 5), _SYMPTOM_SOURCE_RANK.get(source, 5),
            (rec.get("host_latin") or rec.get("host_cn") or "").lower(),
            (rec.get("virus") or "").lower())


def _symptom_rows(name):
    """某物种的全部症状记录（NCBI / ICTV / 缩写 / 异名都能命中）。"""
    idx_data = _symptom_index()
    by_id, by_norm = idx_data["by_id"], idx_data["by_norm"]
    names_idx = _VIRUS_NAMES.names if (_VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready) else None
    keys, ids = set(), set()
    for cand in _name_candidates(name):
        if not cand:
            continue
        keys.add(_SYMPTOM_NORM(cand))
        if names_idx is not None:
            ids.update(names_idx.ids(cand))
    found, seen = [], set()
    for rec in ([r for i in ids for r in by_id.get(i, ())]
                + [r for k in keys for r in by_norm.get(k, ())]):
        if id(rec) in seen:
            continue
        seen.add(id(rec))
        found.append(rec)
    found.sort(key=_symptom_sort_key)
    return found


def _symptom_host(rec):
    latin = (rec.get("host_latin") or "").strip()
    cn = (rec.get("host_cn") or "").strip()
    if latin and cn and cn.lower() != latin.lower():
        return "%s (%s)" % (latin, cn)
    return latin or cn or "—"


def _symptom_card(name, disp):
    """Virus Profile 的 Symptoms 卡片：宿主 / 症状 / 部位 / 来源 + 图库深链。"""
    recs = _symptom_rows(name)
    # 图库/症状表的检索词用 Explorer 的物种名（症状表的 virus 字段口径），
    # 不用 Profile 标题上的 ICTV 名，否则常见病毒会搜不到对应行。
    link_name = (name or disp or "").strip()
    gallery_href = "/photos/?q=" + _urlq(link_name)
    table_href = "/photos/?tab=table&q=" + _urlq(link_name)
    if not recs:
        return dmc.Paper(id="profile-symptoms", withBorder=True, p="md", radius="md", mb="md", children=[
            dmc.Group(justify="space-between", align="center", children=[
                dmc.Title("Symptoms & Hosts", order=5),
                dmc.Badge("no records", color="gray", variant="light", size="sm"),
            ]),
            dmc.Text("No curated symptom record for this species in the symptom table. "
                     "Check the symptom gallery / knowledge-base summary for literature-level evidence.",
                     size="sm", c="dimmed", mt=6),
            dmc.Group(gap="md", mt="xs", children=[
                dmc.Anchor("Symptom gallery →", href=gallery_href, target="_blank", size="sm", c="blue"),
                dmc.Anchor("Symptom table →", href=table_href, target="_blank", size="sm", c="blue"),
                dmc.Anchor("Host tree →", href="/relations/?q=" + _urlq(link_name) + "#hosts", target="_blank", size="sm", c="blue"),
                dmc.Anchor("AI summary (knowledge base) →",
                           href="/viruspage/?q=" + _urlq(disp) + "#ai", size="sm", c="blue"),
            ]),
        ])

    hosts = {(r.get("host_latin") or r.get("host_cn") or "").strip().lower()
             for r in recs if (r.get("host_latin") or r.get("host_cn"))}
    rows = []
    for rec in recs[:20]:
        symptoms = (rec.get("symptoms_std") or rec.get("symptoms") or "").strip() or "—"
        parts = (rec.get("parts_std") or rec.get("parts") or "").strip() or "—"
        source = (rec.get("source") or "").strip() or "—"
        entry = (rec.get("entry") or "").strip()
        grade = (rec.get("grade") or rec.get("evidence_grade") or "").strip()
        caption = (rec.get("caption") or "").strip()
        if len(caption) > 220:
            caption = caption[:219].rstrip() + "…"
        rows.append({
            "host": _symptom_host(rec),
            "symptoms": symptoms,
            "parts": parts,
            "source": (source + (" · " + entry if entry else "")
                       + (" · " + grade if grade and grade != "legacy" else "")),
            "note": caption or "—",
        })

    table = dash_table.DataTable(
        data=rows,
        columns=[
            {"name": "Host", "id": "host"},
            {"name": "Symptoms", "id": "symptoms"},
            {"name": "Tissue", "id": "parts"},
            {"name": "Source", "id": "source"},
            {"name": "Description", "id": "note"},
        ],
        page_size=6, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"fontSize": "12px", "padding": "6px 8px", "textAlign": "left",
                    "fontFamily": "Inter, sans-serif", "whiteSpace": "normal",
                    "height": "auto", "verticalAlign": "top"},
        style_cell_conditional=[
            {"if": {"column_id": "host"}, "maxWidth": "170px"},
            {"if": {"column_id": "symptoms"}, "maxWidth": "240px"},
            {"if": {"column_id": "parts"}, "maxWidth": "100px"},
            {"if": {"column_id": "source"}, "maxWidth": "150px"},
            {"if": {"column_id": "note"}, "maxWidth": "360px", "color": "#555"},
        ],
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
    )

    badges = [dmc.Badge("%d record%s" % (len(recs), "" if len(recs) == 1 else "s"),
                        color="pink", variant="light", size="sm")]
    if hosts:
        badges.append(dmc.Badge("%d host%s" % (len(hosts), "" if len(hosts) == 1 else "s"),
                                color="grape", variant="light", size="sm"))

    return dmc.Paper(id="profile-symptoms", withBorder=True, p="md", radius="md", mb="md", children=[
        dmc.Group(justify="space-between", align="center", children=[
            dmc.Group(gap="xs", align="center", children=[dmc.Title("Symptoms & Hosts", order=5)] + badges),
            dmc.Group(gap="md", children=[
                dmc.Anchor("Symptom records →", href=table_href, target="_blank", size="sm", c="blue"),
                dmc.Anchor("Photo gallery →", href=gallery_href, target="_blank", size="sm", c="blue"),
                dmc.Anchor("Host tree →", href="/relations/?q=" + _urlq(link_name) + "#hosts", target="_blank", size="sm", c="blue"),
            ]),
        ]),
        table,
        dmc.Text("Symptoms come from DPV datasheets, EPPO, and curated literature "
                 "(shown with source and evidence grade). Tissue = plant parts mentioned.",
                 size="xs", c="dimmed", mt=6),
    ])


def _name_candidates(name):
    out = []
    for candidate in (name, _NCBI2ICTV.get((name or "").strip().lower(), "")):
        if candidate and candidate not in out:
            out.append(candidate)
    return out


def _coverage_for(name):
    for candidate in _name_candidates(name):
        rec = _COVERAGE_INDEX.get(candidate.strip().lower())
        if rec:
            return rec
    return None


def _evidence_for(name):
    seen, out = set(), []
    for candidate in _name_candidates(name):
        for rec in _EVIDENCE_INDEX.get(candidate.strip().lower(), []):
            rid = rec.get("id") or id(rec)
            if rid not in seen:
                seen.add(rid)
                out.append(rec)
    return out


def _context_for(name):
    seen, out = set(), []
    for candidate in _name_candidates(name):
        for rec in _CONTEXT_INDEX.get(candidate.strip().lower(), []):
            rid = rec.get("event_id") or id(rec)
            if rid not in seen:
                seen.add(rid)
                out.append(rec)
    out.sort(key=lambda r: r.get("date") or "", reverse=True)
    return out


def _regulatory_for(name):
    seen, out = set(), []
    for candidate in _name_candidates(name):
        for rec in _REGULATORY_INDEX.get(candidate.strip().lower(), []):
            rid = rec.get("status_id") or id(rec)
            if rid not in seen:
                seen.add(rid)
                out.append(rec)
    out.sort(key=lambda r: (r.get("jurisdiction_id") or "", r.get("status_group") or ""))
    return out


def _disease_layer_hits(aliases):
    """Resolve a profile's names to disease ids + linked-layer counts."""
    if not _DISEASE_LAYERS:
        return [], {}
    name_map = _DISEASE_LAYERS.get("name_map") or {}
    virus_index = _DISEASE_LAYERS.get("virus_index") or {}

    def canon(value):
        key = re.sub(r"[^a-z0-9]", "", str(value or "").lower())
        return name_map.get(key, key)

    keys = set()
    for alias in aliases:
        for candidate in _name_candidates(alias):
            key = canon(candidate)
            if key:
                keys.add(key)
    nodes = []
    for key in keys:
        node = virus_index.get(key)
        if node and node not in nodes:
            nodes.append(node)
    # One expansion hop: a common name and its ICTV species live under separate keys.
    for node in list(nodes):
        for extra in (node.get("name"), node.get("ictv")):
            peer = virus_index.get(canon(extra))
            if peer and peer not in nodes:
                nodes.append(peer)
    disease_ids = []
    for node in nodes:
        for disease_id in node.get("diseases") or []:
            if disease_id not in disease_ids:
                disease_ids.append(disease_id)
    counts = {}
    for layer in ("photos", "control", "regulatory"):
        counts[layer] = max([int((n.get("counts") or {}).get(layer, 0) or 0) for n in nodes] or [0])
    return disease_ids, counts


def _disease_layer_card(disp, name, info):
    """Virus profile → disease dossiers and the shared layer views."""
    if not _DISEASE_LAYERS:
        return None
    info = info or {}
    disease_ids, counts = _disease_layer_hits(
        [disp, name, info.get("Species_ICTV"), info.get("Species_NCBI")])
    disease_meta = _DISEASE_LAYERS.get("diseases") or {}
    q = _urlq(disp or name)
    chips = []
    for disease_id in disease_ids[:8]:
        meta = disease_meta.get(disease_id) or {}
        chips.append(html.A(
            meta.get("name") or disease_id,
            href="/diseases/dossier.html?disease=" + _urlq(disease_id),
            target="_blank", rel="noopener noreferrer",
            style={"fontSize": "12px", "color": "#173e5c", "background": "#eef7fb",
                   "border": "1px solid #d6e3ee", "borderRadius": "999px",
                   "padding": "3px 10px", "textDecoration": "none"},
        ))
    body = []
    if chips:
        body.append(dmc.Group(gap=5, style={"flexWrap": "wrap", "rowGap": "5px"}, children=chips))
        if len(disease_ids) > 8:
            body.append(dmc.Text("+%d more in the disease view" % (len(disease_ids) - 8), size="xs", c="dimmed"))
    else:
        body.append(dmc.Text(
            "No curated disease entity link yet — the views below still filter by this virus.",
            size="xs", c="dimmed"))
    if any(counts.values()):
        parts = []
        for label, key in (("symptom photos", "photos"), ("control records", "control"),
                           ("regulatory entries", "regulatory")):
            if counts.get(key):
                parts.append("%d %s" % (counts[key], label))
        body.append(dmc.Text("Linked records in the shared disease layer: " + " · ".join(parts),
                             size="xs", c="dimmed", mt=4))
    body.append(dmc.Group(gap="md", mt="sm", style={"flexWrap": "wrap"}, children=[
        dmc.Anchor("Diseases view →", href="/diseases/?virus=" + q, size="sm", c="blue"),
        dmc.Anchor("Symptom photos →", href="/photos/?virus=" + q, size="sm", c="blue"),
        dmc.Anchor("Control & detection →", href="/control/?virus=" + q, size="sm", c="blue"),
        dmc.Anchor("Quarantine →", href="/alerts/?virus=" + q + "#regulatory", size="sm", c="blue"),
    ]))
    return dmc.Paper(id="profile-diseases", withBorder=True, p="md", radius="md", mb="md", children=[
        dmc.Group(justify="space-between", align="center", children=[
            dmc.Title("Diseases & linked layers (%d)" % len(disease_ids), order=5),
            dmc.Text("same entity, different views", size="xs", c="dimmed"),
        ]),
        *body,
    ])


def _intval(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def _overview_stat(label, value):
    return dmc.Group(justify="space-between", gap=6, children=[
        dmc.Text(label, size="xs", c="dimmed"),
        dmc.Text(str(value), size="sm", fw=600),
    ])


def _overview_card(info, cov, reg, ctx, primer_count, disp):
    """QPD-inspired at-a-glance block: taxonomy, data assets, hosts, geography/regulation."""
    cov = cov or {}
    family = (info.get("VMR_Family") or info.get("Family") or cov.get("family") or "—").strip()
    genus = (info.get("VMR_Genus") or info.get("Genus") or cov.get("genus") or "—").strip()
    molecule = (info.get("Molecule_type") or "—").strip()
    topology = (info.get("Topology") or "—").strip()
    length = _intval(info.get("Length"))
    genome_txt = ("%s bp" % format(length, ",")) if length else "—"
    n_full = _intval(cov.get("n_full"))
    n_complete = _intval(cov.get("n_complete"))
    n_hosts_cur = _intval(cov.get("n_hosts_curated"))
    n_hosts_meta = _intval(cov.get("n_hosts_metadata"))
    n_countries = _intval(cov.get("n_countries"))
    n_primers = primer_count or _intval(cov.get("primers_count"))
    n_struct = _intval(cov.get("structure_proteins"))
    n_photos = _intval(cov.get("photos_count"))
    n_papers = _intval(cov.get("n_papers"))
    jurisdictions = sorted({(r.get("jurisdiction_id") or r.get("jurisdiction_name") or "")
                            for r in (reg or []) if (r.get("jurisdiction_id") or r.get("jurisdiction_name"))})
    q = _urlq(disp)

    def card(title, rows, links):
        return dmc.Paper(withBorder=True, p="sm", radius="sm", style={"height": "100%"}, children=[
            dmc.Text(title, fw=700, size="sm", c="#1a5276", mb=6),
            *rows,
            dmc.Group(gap="md", mt="xs", style={"flexWrap": "wrap"}, children=links),
        ])

    grid = dmc.Grid(gutter="sm", children=[
        dmc.GridCol(span={"base": 12, "sm": 6, "lg": 3}, children=[card(
            "Taxonomy / 分类",
            [_overview_stat("Family", family), _overview_stat("Genus", genus),
             _overview_stat("Genome", molecule), _overview_stat("Topology", topology),
             _overview_stat("Length", genome_txt)],
            [dmc.Anchor("Reference entry →", href="/reference/?q=" + q, size="xs", c="blue")],
        )]),
        dmc.GridCol(span={"base": 12, "sm": 6, "lg": 3}, children=[card(
            "Sequence & assets / 数据资产",
            [_overview_stat("GenBank records", format(n_full, ",") if n_full else "—"),
             _overview_stat("Complete genomes", format(n_complete, ",") if n_complete else "—"),
             _overview_stat("Primer pairs", format(n_primers, ",") if n_primers else "—"),
             _overview_stat("3D models", format(n_struct, ",") if n_struct else "—"),
             _overview_stat("Photos / papers", "%s / %s" % (
                 format(n_photos, ",") if n_photos else "—",
                 format(n_papers, ",") if n_papers else "—"))],
            [dmc.Anchor("Coverage matrix →", href="/coverage/?q=" + q, size="xs", c="blue"),
             dmc.Anchor("REST API →", href="/api/v1/search?q=" + q, size="xs", c="blue")],
        )]),
        dmc.GridCol(span={"base": 12, "sm": 6, "lg": 3}, children=[card(
            "Hosts / 寄主",
            [_overview_stat("Curated host range", format(n_hosts_cur, ",") if n_hosts_cur else "—"),
             _overview_stat("Metadata host records", format(n_hosts_meta, ",") if n_hosts_meta else "—"),
             _overview_stat("Host tree", "searchable" if (n_hosts_cur or n_hosts_meta) else "no rows")],
            [dmc.Anchor("Host plant tree →", href="/relations/?q=" + q + "#hosts", size="xs", c="blue"),
             dmc.Anchor("Symptom photos →", href="/photos/?virus=" + q, size="xs", c="blue")],
        )]),
        dmc.GridCol(span={"base": 12, "sm": 6, "lg": 3}, children=[card(
            "Geography & regulation / 地理与法规",
            [_overview_stat("Countries with records", format(n_countries, ",") if n_countries else "—"),
             _overview_stat("Regulatory entries", format(len(reg or []), ",") if reg else "—"),
             _overview_stat("Jurisdictions", format(len(jurisdictions), ",") if jurisdictions else "—"),
             _overview_stat("Outbreak events", format(len(ctx or []), ",") if ctx else "—")],
            [dmc.Anchor("Regulatory registry →", href="/alerts/?virus=" + q + "#regulatory", size="xs", c="blue"),
             dmc.Anchor("Outbreak context →", href="/alerts/?q=" + q, size="xs", c="blue")],
        )]),
    ])
    return dmc.Paper(id="profile-overview", withBorder=True, p="md", radius="md", mb="md", children=[
        dmc.Group(justify="space-between", align="center", mb="xs", children=[
            dmc.Title("At a glance", order=5),
            dmc.Text("summary only · every number links to its evidence layer", size="xs", c="dimmed"),
        ]),
        grid,
    ])


def _profile_toc(has_reg, has_ctx, has_genome, has_papers, has_litmin=False,
                 has_description=True):
    links = [("Overview", "#profile-overview")]
    if has_description:
        links.append(("Description", "#profile-description"))
    links += [("Coverage", "#profile-coverage"), ("Symptoms & hosts", "#profile-symptoms")]
    if has_reg:
        links.append(("Quarantine", "#profile-regulatory"))
    if has_ctx:
        links.append(("Outbreak", "#profile-outbreak"))
    if has_genome:
        links.append(("Genome", "#profile-genome"))
    if has_litmin:
        links.append(("Literature evidence", "#profile-litmin"))
    if has_papers:
        links.append(("Literature", "#profile-literature"))
    links.append(("Resources", "#profile-resources"))
    return dmc.Paper(withBorder=True, p="xs", radius="md", mb="md", children=[
        dmc.Group(gap=2, style={"flexWrap": "wrap", "alignItems": "center"}, children=[
            dmc.Text("On this page / 本页导航", size="xs", fw=700, c="#41576b", mr=6),
            *[dmc.Button(label, id={"type": "profile-toc", "section": href.lstrip("#")},
                         variant="subtle", size="xs", color="blue",
                         style={"padding": "2px 6px", "height": "24px", "fontWeight": 500})
              for label, href in links],
        ]),
    ])


app.clientside_callback(
    """
    function(clicks) {
        const ctx = dash_clientside.callback_context;
        if (!ctx.triggered.length) return "";
        const raw = ctx.triggered[0].prop_id.split(".")[0];
        let section = "";
        try { section = JSON.parse(raw).section; } catch (e) { return ""; }
        const el = document.getElementById(section);
        if (el) el.scrollIntoView({behavior: "smooth", block: "start"});
        return "";
    }
    """,
    Output("profile-toc-dummy", "children"),
    [Input({"type": "profile-toc", "section": ALL}, "n_clicks")],
    prevent_initial_call=True,
)


def _has_profile(name):
    """该物种是否有可展示的实体页：参考库、覆盖矩阵、证据层或法规层任一命中。"""
    key = (name or "").strip().lower()
    return bool(key and (key in _PROFILE_NAME_SET or key in _COVERAGE_INDEX
                         or key in _EVIDENCE_INDEX or key in _CONTEXT_INDEX
                         or key in _REGULATORY_INDEX))


def _profile_info(name):
    """Look up in Ref.Info.tsv by NCBI or ICTV name (via NCBI→ICTV mapping)."""
    if not os.path.exists(_REF_TSV):
        return None
    nl = name.lower().strip()
    candidates = {nl, (_NCBI2ICTV.get(nl, "") or "").lower()}
    candidates.discard("")
    with open(_REF_TSV, encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            sp = (row.get("Species_ICTV", "") or row.get("Species_NCBI", "")).strip().lower()
            if sp in candidates:
                return row
    return None


# ── Detailed descriptions (src/knowledge/virus_descriptions) ───────────────────────
# data/site/dpv_descriptions.json: 363 篇 DPVweb 描述的结构化镜像。
# 档案页优先展示 DPV 原文；DPV 未收录的物种由 _synth_description 从本库
# 的 GenBank 元数据 / 症状 / 介体 / 引物 / 文献层自动整理成同结构说明。
_DPV_JSON_PATH = os.path.join(_PROFILE_BASE, "data", "site", "dpv_descriptions.json")
_DPV_ENTRIES = {}
_DPV_EXACT = {}       # normalized species/acronym -> slug
_DPV_ALIAS = {}       # normalized alias -> slug
_DPV_META = {}


def _dpv_norm(value):
    s = (value or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


try:
    if os.path.exists(_DPV_JSON_PATH):
        with open(_DPV_JSON_PATH, encoding="utf-8") as _dpv_fh:
            _dpv_data = _pj.load(_dpv_fh)
        _DPV_META = _dpv_data.get("meta") or {}
        for _slug, _ent in sorted((_dpv_data.get("entries") or {}).items()):
            _DPV_ENTRIES[_slug] = _ent
            for _nm in (_ent.get("species"), _ent.get("acronym")):
                _k = _dpv_norm(_nm)
                if _k:
                    _DPV_EXACT.setdefault(_k, _slug)
        for _slug, _ent in _DPV_ENTRIES.items():
            for _nm in (_ent.get("aliases") or []):
                _k = _dpv_norm(_nm)
                if _k:
                    _DPV_ALIAS.setdefault(_k, _slug)
        print("DPV descriptions: %d entries / %d aliases (%s)"
              % (len(_DPV_ENTRIES), len(_DPV_ALIAS), _DPV_JSON_PATH))
    else:
        print("DPV descriptions not found: %s" % _DPV_JSON_PATH)
except Exception as _dpv_exc:
    print("DPV descriptions load failed (%s): %s" % (_DPV_JSON_PATH, _dpv_exc))
    _DPV_ENTRIES, _DPV_EXACT, _DPV_ALIAS = {}, {}, {}


def _dpv_for(*names):
    """按物种名/异名/缩写/NCBI→ICTV 翻译查找 DPV 描述。精确物种名优先。"""
    if not _DPV_ENTRIES:
        return None
    for n in names:
        k = _dpv_norm(n)
        if k and k in _DPV_EXACT:
            return _DPV_ENTRIES.get(_DPV_EXACT[k])
    for n in names:
        k = _dpv_norm(n)
        if k and k in _DPV_ALIAS:
            return _DPV_ENTRIES.get(_DPV_ALIAS[k])
    for n in names:
        ictv = _NCBI2ICTV.get((n or "").strip().lower(), "")
        k = _dpv_norm(ictv)
        if k and k in _DPV_ALIAS:
            return _DPV_ENTRIES.get(_DPV_ALIAS[k])
    return None


def _join_limit(items, limit=8, sep=", "):
    items = [str(x).strip() for x in (items or []) if str(x).strip()]
    if not items:
        return ""
    head = sep.join(items[:limit])
    if len(items) > limit:
        head += " and %d more" % (len(items) - limit)
    return head


def _synth_description(name, disp, info, cov, sym_recs, segments, proteins, papers, pc):
    """DPV 未收录物种：用本库现有数据拼一份同结构的物种说明。

    只陈述库内可核对的字段，缺失维度明确写“无记录”，不臆造。
    返回 [(section_title, markdown_text), ...]
    """
    info, cov = info or {}, cov or {}
    disp = disp or name or "This virus"
    family = (info.get("VMR_Family") or info.get("Family") or cov.get("family") or "").strip()
    genus = (info.get("VMR_Genus") or info.get("Genus") or cov.get("genus") or "").strip()
    molecule = (info.get("Molecule_type") or "").strip()
    topology = (info.get("Topology") or "").strip()
    # 库内占位值不写进正文（"unknown" / "unassigned"）
    _PLACEHOLDERS = {"", "unknown", "unassigned", "unclassified", "n/a", "na", "none"}
    if family.lower() in _PLACEHOLDERS:
        family = ""
    if genus.lower() in _PLACEHOLDERS:
        genus = ""
    if molecule.lower() in _PLACEHOLDERS:
        molecule = ""
    if topology.lower() in _PLACEHOLDERS:
        topology = ""
    length = _intval(info.get("Length"))
    n_complete = _intval(cov.get("n_complete"))
    n_countries = _intval(cov.get("n_countries"))

    # 记录级统计：把同一物种的 NCBI/ICTV/异名记录都算进来
    orgs = _expand_organisms([name]) or {name}
    try:
        sub = df_global[df_global["Organism"].isin(orgs)]
    except Exception:
        sub = df_global.iloc[0:0]
    n_rec = len(sub)
    years = pd.to_numeric(sub.get("Year"), errors="coerce").dropna() if n_rec else []
    y_min = int(years.min()) if len(years) else 0
    y_max = int(years.max()) if len(years) else 0
    country_counts = (sub["Country"].replace("", pd.NA).dropna().value_counts()
                      if n_rec and "Country" in sub.columns else pd.Series(dtype=int))
    country_counts = country_counts[country_counts.index != "Unknown"]
    host_counts = (sub["Host_Name"].replace("", pd.NA).dropna().value_counts()
                   if n_rec and "Host_Name" in sub.columns else pd.Series(dtype=int))
    host_counts = host_counts[host_counts.index != "Unknown"]

    seg_rows = []
    for seg in (segments or []):
        glen = seg.get("glen") or 0
        feats = seg.get("feats") or []
        seg_rows.append("- %s: %s bp, %d CDS%s" % (
            ("Segment " + seg.get("seg_label")) if seg.get("seg_label") else "Sequence",
            format(glen, ",") if glen else "length n/a", len(feats),
            (" (%s)" % _join_limit([f.get("label") for f in feats], 8)) if feats else ""))
    seg_rows = list(dict.fromkeys(seg_rows))
    cds_products = list(dict.fromkeys(
        p.get("product") for p in (proteins or []) if p.get("product")))[:15]

    vec = _vector_lookup(name) or _vector_lookup(disp) or {}
    vec_names = list(dict.fromkeys(vec.get("vectors") or []))
    vec_modes = list(dict.fromkeys((vec.get("transmission_modes") or [])
                                   + (vec.get("transmission_routes") or [])
                                   + (vec.get("transmission_categories") or [])))
    vec_orders = list(dict.fromkeys(vec.get("vector_orders") or []))

    sym_hosts, sym_txt = [], []
    for rec in (sym_recs or []):
        h = (rec.get("host_latin") or rec.get("host_cn") or "").strip()
        s = (rec.get("symptoms_std") or rec.get("symptoms") or "").strip()
        if h and h not in sym_hosts:
            sym_hosts.append(h)
        if h and s:
            sym_txt.append("%s (%s)" % (h, s))
    sym_txt = list(dict.fromkeys(sym_txt))

    secs = []

    # 1. Introduction / 概述
    org_bits = []
    if family:
        org_bits.append("family *%s*" % family)
    if genus:
        org_bits.append("genus *%s*" % genus)
    tax = (" It is classified in " + " / ".join(org_bits) + ".") if org_bits else ""
    genome_bits = []
    if molecule:
        genome_bits.append(molecule)
    if topology:
        genome_bits.append(topology)
    if length:
        genome_bits.append("%s bp" % format(length, ","))
    genome_txt = (" The reference genome is " + ", ".join(genome_bits) + ".") if genome_bits else ""
    rec_txt = ""
    if n_rec:
        rec_txt = " The current database holds %s GenBank record%s" % (
            format(n_rec, ","), "" if n_rec == 1 else "s")
        if n_complete:
            rec_txt += " (%s complete genome%s)" % (
                format(n_complete, ","), "" if n_complete == 1 else "s")
        if n_countries:
            rec_txt += " from %d countr%s" % (n_countries, "y" if n_countries == 1 else "ies")
        if y_min:
            rec_txt += (", collected/submitted in %d" % y_min) if y_min == y_max else \
                       (", with collection/submission years %d–%d" % (y_min, y_max))
        rec_txt += "."
    intro = ("**%s** is a plant virus species.%s%s%s" % (disp, tax, genome_txt, rec_txt)).strip()
    if not (family or genus or molecule or n_rec):
        intro = ("**%s** is listed in this database, but the current snapshot holds no "
                 "taxonomy or sequence record for it." % disp)
    secs.append(("Introduction", intro))

    # 2. Main Diseases & Symptoms
    if sym_txt:
        body = ("Symptom records curated from DPV/EPPO/literature link this virus to "
                "the following host–symptom combinations:\n\n"
                + "\n".join("- %s" % x for x in sym_txt[:12]))
        if len(sym_txt) > 12:
            body += "\n- …and %d more records (see Symptoms & Hosts below)." % (len(sym_txt) - 12)
    elif sym_hosts:
        body = ("Hosts with symptom records: %s. Detailed symptom descriptions are "
                "available in the Symptoms & Hosts section below." % _join_limit(sym_hosts, 12))
    else:
        body = ("No curated symptom record in the current database. Symptom information "
                "may still exist in the literature layer; see Related Literature below.")
    secs.append(("Main Diseases and Symptoms", body))

    # 3. Geographical Distribution
    if len(country_counts):
        top = ["%s (%s records)" % (c, format(int(n), ",")) for c, n in country_counts.head(10).items()]
        body = ("GenBank records in this database originate from %d countr%s. "
                "Most frequent: %s." % (len(country_counts),
                                        "y" if len(country_counts) == 1 else "ies",
                                        "; ".join(top)))
        if y_min:
            body += (" All records are dated %d." % y_min) if y_min == y_max else \
                    (" Record years span %d–%d." % (y_min, y_max))
    else:
        body = ("No georeferenced GenBank record in the current snapshot "
                "(country field empty or not parsed).")
    secs.append(("Geographical Distribution", body))

    # 4. Host Range
    host_bits = []
    if len(host_counts):
        host_bits.append("GenBank host metadata: " + _join_limit(
            ["%s (%s)" % (h, format(int(n), ",")) for h, n in host_counts.head(10).items()], 10))
    if sym_hosts:
        host_bits.append("Curated symptom hosts: " + _join_limit(sym_hosts, 10))
    n_hosts_cur = _intval(cov.get("n_hosts_curated"))
    n_hosts_meta = _intval(cov.get("n_hosts_metadata"))
    if n_hosts_cur or n_hosts_meta:
        host_bits.append("Coverage audit counts: %s curated / %s metadata host records."
                         % (format(n_hosts_cur, ",") if n_hosts_cur else "—",
                            format(n_hosts_meta, ",") if n_hosts_meta else "—"))
    body = ("\n\n".join(host_bits) if host_bits else
            "No host record in the current database (host field empty for all records).")
    secs.append(("Host Range", body))

    # 5. Transmission
    if vec_names or vec_modes:
        bits = []
        if vec_names:
            bits.append("Reported vectors/associations: **%s**." % _join_limit(vec_names, 10))
        if vec_orders:
            bits.append("Vector orders: %s." % _join_limit(vec_orders, 6))
        if vec_modes:
            bits.append("Transmission mode terms recorded in the vector database: %s."
                        % _join_limit(vec_modes, 8))
        body = " ".join(bits)
        body += (" Transmission evidence is literature-mined and has not been manually "
                 "verified for this page.")
    else:
        body = ("No vector/transmission record in the current vector database. "
                "This is a data gap, not evidence that the virus is not transmitted by vectors.")
    secs.append(("Transmission", body))

    # 6. Genome Properties
    if seg_rows or cds_products or genome_txt:
        bits = []
        if genome_txt:
            bits.append("Reference genome:" + genome_txt.replace(" The reference genome is ", " "))
        if seg_rows:
            bits.append("Annotated segment(s)/sequence(s):\n\n" + "\n".join(seg_rows[:8]))
        if cds_products:
            bits.append("CDS products annotated in the reference GenBank records: %s."
                        % _join_limit(cds_products, 15))
        body = "\n\n".join(bits)
    else:
        body = ("No annotated genome available in genome_annotations for this species; "
                "sequence records may still be browsable in the sequence database.")
    secs.append(("Genome Properties", body))

    # 7. Detection & Diagnostics
    if pc:
        body = ("The primer database contains **%d primer pair record%s** for this species. "
                "Open the Primer Database to inspect sequences, targets and sources."
                % (pc, "" if pc == 1 else "s"))
    else:
        body = ("No primer pair is indexed for this species in the current primer database. "
                "Conserved-region design can be started from the primer panel.")
    secs.append(("Detection and Diagnostics", body))

    # 8. Relationships / taxonomy context
    rel = []
    if genus or family:
        rel.append("Assigned to %s." % " / ".join(x for x in (
            ("genus *%s*" % genus) if genus else "",
            ("family *%s*" % family) if family else "") if x))
    if _intval(cov.get("structure_proteins")):
        rel.append("The coverage audit counts %s linked protein structure model(s) "
                   "for this species." % format(_intval(cov.get("structure_proteins")), ","))
    body = " ".join(rel) if rel else "No taxonomic context available in the current snapshot."
    secs.append(("Relationships", body))

    # 9. References & evidence
    refs = []
    tokens = [t for t in re.split(r"\W+", (disp or "").lower()) if len(t) >= 4]
    for p in (papers or []):
        title = str(p.get("title") or "")
        if tokens and any(t in title.lower() for t in tokens):
            refs.append(p)
        if len(refs) >= 6:
            break
    if not refs:
        refs = list(papers or [])[:4]
    if refs:
        lines = []
        for p in refs:
            pmid = str(p.get("pmid") or "").strip()
            link = ("https://pubmed.ncbi.nlm.nih.gov/%s" % pmid) if pmid else ""
            cite = "%s (%s). %s. *%s*." % (
                p.get("first_author") or "—", p.get("year") or "—",
                p.get("title") or "", p.get("journal") or "")
            lines.append("- %s%s" % (cite, (" [PubMed](%s)" % link) if link else ""))
        body = ("Related literature in the project corpus (title/abstract match, not a "
                "curated reference list):\n\n" + "\n".join(lines))
    else:
        body = "No matched literature record in the project corpus for this species."
    secs.append(("References and Evidence", body))

    return secs


def _desc_fig_ext_url(fname):
    """本地未镜像的 DPV 图：从文件名 d039f05.jpg 反推官方图床 URL。"""
    stem, ext = os.path.splitext(fname or "")
    m = re.search(r"_(d\d+f\d+)$", stem, re.I)
    return ("https://www.dpvweb.net/dpvfigs/%s%s" % (m.group(1), ext)) if m else ""


def _desc_nav(items, prefix):
    """卡片内左侧内容导航（原生锚点，不触发 Dash 路由）。"""
    links = []
    for label, aid in items:
        short = label if len(label) <= 34 else label[:33].rstrip() + "…"
        links.append(html.A(
            short, href="#" + aid, title=label,
            style={"display": "block", "padding": "3px 8px", "marginBottom": "2px",
                   "fontSize": "12px", "lineHeight": "1.45", "color": "#31576f",
                   "textDecoration": "none", "borderLeft": "2px solid #dbe4ea",
                   "borderRadius": "0 4px 4px 0", "background": "#fbfcfd"}))
    return html.Div(style={"position": "sticky", "top": "74px", "alignSelf": "flex-start",
                           "padding": "2px 0"}, children=[
        dmc.Text("Contents / 内容导航", size="xs", fw=700, c="#41576b", mb=6),
        html.Div(id=prefix + "-nav-dummy", style={"display": "none"}),
        *links,
    ])


def _desc_heading(title, marker):
    return dmc.Group(gap=8, align="center", mb=6, children=[
        dmc.Badge(str(marker), color="blue", variant="light", size="sm", radius="xl",
                  style={"minWidth": "22px"}),
        dmc.Text(title, fw=700, size="md", c="#1a5276"),
    ])


def _desc_section_block(title, text, anchor_id, idx, last=False):
    return html.Div(id=anchor_id, style={
        "scrollMarginTop": "80px",
        "paddingBottom": "4px" if last else "16px",
        "marginBottom": "0px" if last else "14px",
        "borderBottom": "none" if last else "1px solid #f1f3f5",
    }, children=[
        _desc_heading(title, idx),
        dcc.Markdown(text, style={"fontSize": "13.5px", "lineHeight": "1.72",
                                  "color": "#2b3a45"}),
    ])


def _desc_figures_block(figs, anchor_id, dpv_url):
    """DPV 图表：本地镜像直接展示；未镜像的给占位卡 + 官方链接。"""
    cards = []
    n_local = 0
    for i, f in enumerate(figs):
        fname = f.get("file") or ""
        caption = re.sub(r"\s+", " ", (f.get("caption") or "")).strip()
        cap_short = caption if len(caption) <= 260 else caption[:259].rstrip() + "…"
        src = "/photos/data/dpv_images/" + _urlq(fname)
        if f.get("exists"):
            n_local += 1
            media = html.A(href=src, target="_blank", rel="noopener noreferrer",
                           style={"display": "block", "lineHeight": "0"}, children=[
                html.Img(src=src, style={
                    "width": "100%", "height": "170px", "objectFit": "contain",
                    "background": "#fff", "border": "1px solid #e9ecef",
                    "borderRadius": "6px"})])
        else:
            ext = _desc_fig_ext_url(fname) or dpv_url
            media = html.A(href=ext, target="_blank", rel="noopener noreferrer",
                           style={"display": "flex", "height": "170px",
                                  "flexDirection": "column", "alignItems": "center",
                                  "justifyContent": "center", "gap": "3px",
                                  "border": "1px dashed #ced4da", "borderRadius": "6px",
                                  "background": "#f8f9fa", "color": "#6c757d",
                                  "textDecoration": "none", "fontSize": "11.5px"}, children=[
                html.Span("🖼", style={"fontSize": "20px", "opacity": "0.55"}),
                html.Span("not mirrored locally"),
                html.Span("open on DPVweb ↗", style={"color": "#1f6fa9"}),
            ])
        cards.append(dmc.GridCol(span={"base": 12, "sm": 6}, children=[
            html.Div(style={"height": "100%", "padding": "8px", "background": "#fcfdfe",
                            "border": "1px solid #eef1f3", "borderRadius": "8px"}, children=[
                media,
                dcc.Markdown(
                    "**Fig. %d**%s" % (i + 1, (" · " + cap_short) if cap_short else ""),
                    style={"fontSize": "11.5px", "color": "#7a8a95", "marginTop": "6px",
                           "lineHeight": "1.5"}),
            ]),
        ]))
    return html.Div(id=anchor_id, style={"scrollMarginTop": "80px", "marginBottom": "22px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs", children=[
            _desc_heading("Figures (%d)" % len(figs), "F"),
            dmc.Text("%d mirrored locally · click a thumbnail for full size" % n_local,
                     size="xs", c="dimmed"),
        ]),
        dmc.Grid(gutter="sm", children=cards),
    ])


def _description_card(name, disp, info, cov, sym_recs, segments, proteins, papers, pc):
    """档案页“详细描述”卡片：DPV 原文优先，否则自动整理。

    版式：左侧 sticky 内容导航 + 右侧图版/正文/参考文献，全部默认展开。
    """
    dpv = _dpv_for(name, disp, (info or {}).get("Species_ICTV", ""),
                   (info or {}).get("Species_NCBI", ""))
    prefix = "desc-" + hashlib.md5(
        ((name or "") + "|" + (disp or "")).encode("utf-8")).hexdigest()[:10]

    if dpv:
        sections = [(s.get("title") or ("Section %d" % (i + 1)), s.get("text") or "")
                    for i, s in enumerate(dpv.get("sections") or [])]
        figs = dpv.get("figures") or []
        refs = dpv.get("references") or []
        url = dpv.get("url") or "https://www.dpvweb.net/dpv/"
        author = (dpv.get("authors") or "").strip()
        date = (dpv.get("date") or "").strip()
        entry_name = (dpv.get("species") or "").strip()
        badge_txt = ("DPV No. %s" % dpv.get("dpv_no")) if dpv.get("dpv_no") else "DPVweb"
        if date:
            badge_txt += " · " + date
        cite_bits = ["DPV No. %s%s" % (dpv.get("dpv_no") or "?",
                                      (" — " + entry_name) if entry_name else "")]
        if date:
            cite_bits.append(date)
        if author:
            cite_bits.append(author)
        header_right = html.A("Original DPV entry ↗", href=url, target="_blank",
                              rel="noopener noreferrer",
                              style={"fontSize": "12px", "color": "#1f6fa9",
                                     "textDecoration": "none", "whiteSpace": "nowrap"})
        meta_text = ("Verbatim DPVweb description, split into its original sections. "
                     "Citation: %s." % ", ".join(cite_bits))
        # DPV 记录里的 family/genus 是发表时的分类（如 TSWV 当年写作 Bunyaviridae），
        # 与页头的现行分类并列会误导，所以只在正文里保留，不再做成徽章。
        meta_badges = []
        footer = ("Source: DPVweb — Descriptions of Plant Viruses (Association of Applied "
                  "Biologists). Reproduced for research use with attribution; see the "
                  "original entry for the authoritative version.")
    else:
        sections = _synth_description(name, disp, info, cov, sym_recs, segments,
                                      proteins, papers, pc)
        figs, refs = [], []
        url = "https://www.dpvweb.net/dpv/"
        header_right = html.A("Search DPVweb ↗", href=url, target="_blank",
                              rel="noopener noreferrer",
                              style={"fontSize": "12px", "color": "#1f6fa9",
                                     "textDecoration": "none", "whiteSpace": "nowrap"})
        meta_text = ("DPVweb has no description indexed for this species under the names "
                     "known to this database. The sections below are compiled from GenBank "
                     "metadata, curated symptom records, the vector database, primer records "
                     "and the project literature corpus; every statement is limited to what "
                     "those layers contain.")
        meta_badges = [dmc.Badge("auto-compiled", color="gray", variant="light", size="sm"),
                       dmc.Badge("GenBank metadata", color="gray", variant="outline", size="sm"),
                       dmc.Badge("Symptoms", color="gray", variant="outline", size="sm"),
                       dmc.Badge("Vectors", color="gray", variant="outline", size="sm"),
                       dmc.Badge("Primers", color="gray", variant="outline", size="sm"),
                       dmc.Badge("Literature", color="gray", variant="outline", size="sm")]
        footer = ("Data layers: Ref.Info (GenBank), symptom_table.json, "
                  "virus_vector_merged.json, primer_reference.tsv, papers.json. "
                  "Missing dimensions are stated explicitly and never imputed.")

    nav_items = []
    if figs:
        nav_items.append(("Figures (%d)" % len(figs), prefix + "-figs"))
    for i, (title, _text) in enumerate(sections):
        nav_items.append((title, "%s-sec-%d" % (prefix, i)))
    if refs:
        nav_items.append(("References (%d)" % len(refs), prefix + "-refs"))

    content = []
    if figs:
        content.append(_desc_figures_block(figs, prefix + "-figs", url))
    for i, (title, text) in enumerate(sections):
        content.append(_desc_section_block(
            title, text, "%s-sec-%d" % (prefix, i), i + 1,
            last=(i == len(sections) - 1 and not refs)))
    if refs:
        content.append(html.Div(id=prefix + "-refs",
                                style={"scrollMarginTop": "80px"}, children=[
            _desc_heading("References (%d)" % len(refs), "R"),
            html.Div(dcc.Markdown(
                "\n\n".join(refs),
                style={"fontSize": "12px", "lineHeight": "1.6"}),
                style={"maxHeight": "460px", "overflowY": "auto",
                       "border": "1px solid #eef1f3", "borderRadius": "6px",
                       "background": "#fcfdfe", "padding": "10px 14px"}),
        ]))

    return dmc.Paper(id="profile-description", withBorder=True, p="md", radius="md", mb="md",
                     children=[
        dmc.Group(justify="space-between", align="flex-start", mb=4, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("Detailed Description", order=4),
                dmc.Badge(badge_txt if dpv else "auto-compiled from project data",
                          color="teal" if dpv else "gray", variant="light", size="sm"),
            ]),
            header_right,
        ]),
        dmc.Group(gap=6, mb=6, style={"flexWrap": "wrap", "rowGap": "4px"},
                  children=meta_badges),
        dmc.Text(meta_text, size="xs", c="dimmed"),
        dmc.Divider(mt="sm", mb="md"),
        dmc.Grid(gutter="md", children=[
            dmc.GridCol(span={"base": 12, "lg": 3}, children=[_desc_nav(nav_items, prefix)]),
            dmc.GridCol(span={"base": 12, "lg": 9}, children=content),
        ]),
        dmc.Divider(mt="md", mb="xs"),
        dmc.Text(footer, size="xs", c="dimmed"),
    ])


# ── Protein structure (curated best-per-protein library, same as /reference) ──
# 旧实现读 src/tools/rvpsd_structures/webapp/data/structures_index.json：53k 条片段级
# 模型（同一个 polyprotein 拆成几十段），其中还有 NCBI 已查不到的 accession，
# 点 3D 时查看器按 fas 找不到模型就会落到该物种的第一个蛋白 —— 看起来就是
# "结构不对/根本没有"。这里改用 /reference/protein 同源的
# structures_best.json（每蛋白一个最优模型），并且只按 protein accession 精确
# 关联；找不到精确模型时不冒充某个蛋白，只提供明确标注的物种级入口。
_STRUCTURE_BEST_PATH = os.environ.get(
    "VP_STRUCTURES_BEST",
    os.path.join(_PROFILE_BASE, "src/tools/rvpsd_structures", "webapp", "data", "structures_best.json"),
)
_STRUCTURE_PLDDT_PATH = os.environ.get(
    "VP_STRUCTURES_PLDDT",
    os.path.join(os.path.dirname(_STRUCTURE_BEST_PATH), "structures_best_plddt.json"),
)
_STRUCTURE_VIEWER = "/structures3d/rvpsd.html"

MODEL_BY_ACC = {}               # protein accession -> best model (with species)
MODEL_SPECIES = {}              # normalized species -> {name, n, plddt_max}
_MODEL_META = {}


def _struct_norm(name):
    """Normalize a virus name for cross-module matching: lowercase, drop
    parenthetical strain/abbrev qualifiers, collapse whitespace."""
    s = (name or "").lower().strip()
    s = re.sub(r"\([^)]*\)", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .,;")


def _name_candidates(name):
    """Deterministic name candidates, most specific first.

    Explorer uses NCBI/common names while the reference uses ICTV names and the
    structure library uses common/strain names. NAME_MAP_CACHE supplies the
    crosswalk, but we only take its canonical fields — not every alias — so a
    stray synonym cannot pull in a different virus (e.g. a bad common-name row).
    """
    out = []

    def add(value):
        value = (value or "").strip()
        if value and value not in out:
            out.append(value)

    add(name)
    row = (NAME_MAP_CACHE.get((name or "").strip().lower())
           or NAME_MAP_CACHE.get(_struct_norm(name)) or {})
    for key in ("ICTV_Name", "Common_Name", "Abbreviation", "Lookup_Key"):
        add(row.get(key))
    return out


def _load_best_models():
    global _MODEL_META
    path = _STRUCTURE_BEST_PATH
    if not os.path.exists(path):
        print("Best structure library not found: %s (3D links disabled)" % path)
        return
    try:
        with open(path, encoding="utf-8") as fh:
            idx = _json.load(fh)
    except Exception as exc:
        print("Best structure library load failed (%s): %s" % (path, exc))
        return
    _MODEL_META = {
        k: idx.get(k) for k in
        ("generated", "rule", "count_species", "count_proteins", "count_models")
        if k in idx
    }
    for rec in idx.get("species") or []:
        name = (rec.get("name") or "").strip()
        if not name:
            continue
        key = _struct_norm(name)
        if not key:
            continue
        proteins = rec.get("proteins") or []
        plddts = [p.get("plddt") for p in proteins if isinstance(p.get("plddt"), (int, float))]
        item = MODEL_SPECIES.setdefault(key, {"name": name, "n": 0, "plddt_max": None})
        item["n"] += len(proteins)
        if plddts:
            item["plddt_max"] = max(plddts) if item["plddt_max"] is None else max(item["plddt_max"], max(plddts))
        for protein in proteins:
            acc = (protein.get("acc") or "").strip()
            if not acc:
                continue
            MODEL_BY_ACC.setdefault(acc, {
                "acc": acc,
                "species": name,
                "product": protein.get("product") or "",
                "plddt": protein.get("plddt"),
                "src": protein.get("src") or "",
                "full": protein.get("full"),
                "url": protein.get("url") or "",
                "fmt": protein.get("fmt") or "",
            })
    # structures_best.json leaves plddt null for RVPSD/AF3 rows whose model file
    # still carries pLDDT in its B-factor column. Use the optional cache built by
    # scripts/build_best_plddt.py to fill only the missing values.
    filled = 0
    if os.path.exists(_STRUCTURE_PLDDT_PATH):
        try:
            with open(_STRUCTURE_PLDDT_PATH, encoding="utf-8") as fh:
                cache = (_json.load(fh) or {}).get("plddt") or {}
            for acc, value in cache.items():
                rec = MODEL_BY_ACC.get(acc)
                if rec and rec.get("plddt") is None and isinstance(value, (int, float)):
                    rec["plddt"] = value
                    filled += 1
        except Exception as exc:
            print("pLDDT cache load failed (%s): %s" % (_STRUCTURE_PLDDT_PATH, exc))
    print("Best protein models: %d accessions / %d species (+%d pLDDT from cache) (%s)"
          % (len(MODEL_BY_ACC), len(MODEL_SPECIES), filled, path))


_load_best_models()


def _model_for_acc(protein_id):
    """Exact accession -> best model. No fuzzy matching: a wrong model is worse
    than no model (the old species-level table did exactly that)."""
    pid = (protein_id or "").strip()
    return MODEL_BY_ACC.get(pid) if pid else None


def _model_species(organism):
    """Resolve an Explorer organism to a species record in the best library."""
    if not organism or not MODEL_SPECIES:
        return None
    for candidate in _name_candidates(organism):
        rec = MODEL_SPECIES.get(_struct_norm(candidate))
        if rec:
            return rec
    return None


def _struct_model_count(organism):
    rec = _model_species(organism)
    return int(rec.get("n") or 0) if rec else 0


def _structure_cell(protein_id, organism):
    """Markdown cell for the Structure column.

    Exact accession -> that protein in the viewer. Otherwise a clearly labelled
    species-level link (the viewer opens its own protein list; we never pass an
    unverified accession).
    """
    model = _model_for_acc(protein_id)
    if model:
        href = "%s?species=%s&acc=%s" % (
            _STRUCTURE_VIEWER, _urlq(model["species"]), _urlq(model["acc"]))
        return "[3D ↗](%s)" % href
    rec = _model_species(organism)
    if rec:
        return "[Species 3D](%s?species=%s)" % (_STRUCTURE_VIEWER, _urlq(rec["name"]))
    return "—"


# ── Reference protein index (/reference/protein) ───────────────────────────
# 参考库 22k 蛋白的 protein_id -> orf_id 索引，只在第一次画 Quick view 时读一次。
# Explorer 的蛋白大多不在参考库里（参考库是 42 科基线各取代表基因组），所以
# 精确命中给详情页；否则退到物种筛选页，并明确写成 "Species" 而不是冒充命中。
_REFERENCE_CDS_PATH = os.environ.get(
    "VP_REFERENCE_CDS",
    os.path.join(_PROFILE_BASE, "src/db_builder/orf_annotation", "static_data", "reference_cds.tsv"),
)
_REF_INDEX = None
_REF_INDEX_LOCK = threading.Lock()


def _reference_index():
    global _REF_INDEX
    if _REF_INDEX is not None:
        return _REF_INDEX
    with _REF_INDEX_LOCK:
        if _REF_INDEX is not None:
            return _REF_INDEX
        protein, species = {}, {}
        if os.path.exists(_REFERENCE_CDS_PATH):
            try:
                with open(_REFERENCE_CDS_PATH, encoding="utf-8", newline="") as fh:
                    reader = csv.reader(fh, delimiter="\t")
                    try:
                        header = next(reader)
                    except StopIteration:
                        header = []
                    try:
                        i_pid = header.index("protein_id")
                        i_orf = header.index("orf_id")
                        i_sp = header.index("species")
                    except ValueError:
                        i_pid = i_orf = i_sp = -1
                    if i_pid >= 0 and i_orf >= 0:
                        for row in reader:
                            if len(row) <= max(i_pid, i_orf):
                                continue
                            pid = row[i_pid].strip()
                            orf = row[i_orf].strip()
                            if pid and orf:
                                protein.setdefault(pid, orf)
                            if i_sp >= 0 and len(row) > i_sp:
                                sp = row[i_sp].strip()
                                key = _struct_norm(sp)
                                if key:
                                    species.setdefault(key, sp)
                print("Reference protein index: %d proteins / %d species (%s)"
                      % (len(protein), len(species), _REFERENCE_CDS_PATH))
            except Exception as exc:
                print("Reference protein index load failed (%s): %s"
                      % (_REFERENCE_CDS_PATH, exc))
        _REF_INDEX = {"protein": protein, "species": species,
                      "available": bool(protein or species)}
        return _REF_INDEX


def _reference_species(organism):
    """Resolve an Explorer organism to the reference library's species label."""
    idx = _reference_index()
    for candidate in _name_candidates(organism):
        hit = idx["species"].get(_struct_norm(candidate))
        if hit:
            return hit
    return None


def _reference_cell(protein_id, organism):
    """Markdown cell linking a Quick-view protein to /reference/protein."""
    idx = _reference_index()
    pid = (protein_id or "").strip()
    orf = idx["protein"].get(pid) if pid else None
    if orf:
        return "[Ref ↗](/reference/protein/reference/orf/%s)" % _urlq(orf, safe="")
    sp = _reference_species(organism)
    if sp:
        return "[Species](%s?species=%s)" % ("/reference/protein/", _urlq(sp))
    return "—"


def _reference_species_url(organism):
    sp = _reference_species(organism)
    if sp:
        return "/reference/protein/?species=" + _urlq(sp)
    return "/reference/protein/"


def _genome_map_fig(feats, genome_len):
    """Single segment/sequence CDS map: colored arrows, top row = plus strand / bottom row = minus strand."""
    fig = go.Figure()
    if not genome_len:
        genome_len = max((f["end"] for f in feats), default=1)
    pal = px.colors.qualitative.Set2
    fig.add_shape(type="line", x0=0, x1=genome_len, y0=0, y1=0, line=dict(color="#adb5bd", width=2))
    for i, f in enumerate(feats):
        y = 0.18 if f["strand"] > 0 else -0.18
        s, e = f["start"], f["end"]
        aw = min((e - s) * 0.25, genome_len * 0.012)
        if f["strand"] > 0:
            xs, ys = [s, e - aw, e, e - aw, s, s], [y - 0.11, y - 0.11, y, y + 0.11, y + 0.11, y - 0.11]
        else:
            xs, ys = [e, s + aw, s, s + aw, e, e], [y - 0.11, y - 0.11, y, y + 0.11, y + 0.11, y - 0.11]
        fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", mode="lines",
            line=dict(width=0.5, color="#495057"), fillcolor=pal[i % len(pal)],
            hovertext="%s<br>%d..%d (%s)" % (f["label"], s, e, "+" if f["strand"] > 0 else "-"),
            hoverinfo="text", showlegend=False))
        if (e - s) > genome_len * 0.06:
            fig.add_annotation(x=(s + e) / 2, y=y, text=f["label"][:22], showarrow=False, font=dict(size=8, color="#212529"))
    fig.update_layout(height=180, margin=dict(l=8, r=8, t=6, b=26), plot_bgcolor="white",
        yaxis=dict(visible=False, range=[-0.5, 0.5], fixedrange=True),
        xaxis=dict(title="Position (nt)", rangemode="tozero", tickfont=dict(size=10)))
    return fig


# ── Profile 缓存 ──────────────────────────────────────────────────────
# build_profile 每次调用都要解析 genome_annotations 的 .gb、扫 19MB 引物表和 Ref.Info.tsv，
# 实测单个物种 2.5–4.8s；文献卡移出 Quick view 后不再读 73MB papers.json。
# 这些文件在进程生命周期内不会变，所以把结果按物种名缓存；同一物种再次选中直接命中。
_PROFILE_CACHE = {}
_PROFILE_CACHE_MAX = 64          # 控制 RSS：一个 profile 组件树约 1–3MB

# 引物/参考表在启动时读一次，之后按物种过滤，避免每次调用重新解析文件。
# 文献卡已移出 Quick view（保留在 /viruspage/ 全档），不再常驻加载 73MB papers.json。
_PRIMER_COUNTS = {}              # 物种名(小写) -> 引物条数
_PRIMER_OFFSETS = {}             # 物种名(小写) -> [该物种每行的字节偏移]
_PRIMER_HEADER = []
if os.path.exists(_PRIMER_TSV):
    try:
        # 建一次字节偏移索引：19MB / 10 万行的表，原先每次切到 Primer Tab 都全表扫描
        # （服务器上实测约 2s），而实际只需要某一个物种的几十行。
        with open(_PRIMER_TSV, "rb") as _pf:
            _first = True
            _off = 0
            for _line in _pf:
                if _first:
                    _PRIMER_HEADER = _line.decode("utf-8", "replace").rstrip("\r\n").split("\t")
                    _first = False
                else:
                    _sp = _line.decode("utf-8", "replace").split("\t", 1)[0].strip().lower()
                    if _sp:
                        _PRIMER_COUNTS[_sp] = _PRIMER_COUNTS.get(_sp, 0) + 1
                        _PRIMER_OFFSETS.setdefault(_sp, []).append(_off)
                _off += len(_line)
        print("Primer index: %d species, %d rows"
              % (len(_PRIMER_OFFSETS), sum(len(v) for v in _PRIMER_OFFSETS.values())))
    except Exception as _e:
        print("primer_reference.tsv load failed: %s" % _e)

_REF_SEG_BY_SPECIES = {}         # 物种名(小写) -> {accession: segment}
_REF_INFO_BY_SPECIES = {}        # 物种名(小写) -> {accession: Ref.Info row}
if os.path.exists(_REF_TSV):
    try:
        with open(_REF_TSV, encoding="utf-8", errors="replace") as _rf:
            for _row in csv.DictReader(_rf, delimiter="\t"):
                for _k in ("Species_ICTV", "Species_NCBI"):
                    _sp = (_row.get(_k, "") or "").strip().lower()
                    if _sp:
                        _acc_full = (_row.get("Accession", "") or "").strip()
                        _REF_SEG_BY_SPECIES.setdefault(_sp, {})[
                            _acc_full.split(".")[0]] = (_row.get("Segment", "") or "").strip()
                        _REF_INFO_BY_SPECIES.setdefault(_sp, {})[_acc_full] = _row
    except Exception as _e:
        print("Ref.Info.tsv load failed: %s" % _e)

# Complete reference genome table (5,773 RefSeq/GenBank reference genomes).
# Quick view is restricted to these reference records; the Data tab keeps all sequences.
_COMPLETE_REF_TSV = _cfg.get("complete_info", "")
_COMPLETE_REF_BY_SPECIES = {}
if os.path.exists(_COMPLETE_REF_TSV):
    try:
        with open(_COMPLETE_REF_TSV, encoding="utf-8", errors="replace") as _cf:
            for _row in csv.DictReader(_cf, delimiter="	"):
                _acc = (_row.get("Accession") or "").strip()
                if not _acc:
                    continue
                for _k in ("Species_ICTV", "Species_NCBI"):
                    _sp = (_row.get(_k) or "").strip().lower()
                    if _sp:
                        _COMPLETE_REF_BY_SPECIES.setdefault(_sp, {})[_acc] = _row
        print("Complete reference index: %d species" % len(_COMPLETE_REF_BY_SPECIES))
    except Exception as _e:
        print("complete_ref_info.tsv load failed: %s" % _e)


def _reference_genomes(name, canon=""):
    """Reference rows for a species: RefSeq rows when available, else all complete-ref rows."""
    rows = []
    for _key in (canon, name):
        _key = (_key or "").strip().lower()
        if _key and _key in _COMPLETE_REF_BY_SPECIES:
            rows = list(_COMPLETE_REF_BY_SPECIES[_key].values())
            if rows:
                break
    if not rows:
        # Fall back to the Ref.Info table for species absent from complete_ref.
        for _key in (canon, name):
            _key = (_key or "").strip().lower()
            if _key and _key in _REF_INFO_BY_SPECIES:
                rows = list(_REF_INFO_BY_SPECIES[_key].values())
                if rows:
                    break
    if not rows:
        return [], ""
    def _one_per_segment(items):
        picked = {}
        for r in items:
            seg = (r.get("Segment") or "").strip()
            cur = picked.get(seg)
            try:
                rlen = int(r.get("Length") or 0)
            except (TypeError, ValueError):
                rlen = 0
            try:
                clen = int(cur.get("Length") or 0) if cur else -1
            except (TypeError, ValueError):
                clen = -1
            if cur is None or rlen > clen:
                picked[seg] = r
        return list(picked.values())

    refseq = [r for r in rows if (r.get("Sequence_Type") or "").strip().lower() == "refseq"]
    if refseq:
        return _one_per_segment(refseq), "RefSeq"
    return _one_per_segment(rows), "Reference"


# ── Reference DB / omics layers used by the Ref virus tab ───────────────
_OMICS_DIR = os.path.join(_PROFILE_BASE, "data", "site", "virus_omics")
_RNA_DIR = os.path.join(_PROFILE_BASE, "data", "site", "virus_rna")
_SCANFOLD_TSV_PATH = os.path.join(_PROFILE_BASE, "data", "site", "scanfold_full_summary.tsv")
_VIRUS_PAGE_INDEX_PATH = os.path.join(_PROFILE_BASE, "data", "site", "virus_pages", "index.json")

_SCANFOLD_BY_ACC = {}
if os.path.exists(_SCANFOLD_TSV_PATH):
    try:
        with open(_SCANFOLD_TSV_PATH, encoding="utf-8", errors="replace") as _sf_fh:
            for _row in csv.DictReader(_sf_fh, delimiter="\t"):
                _acc = (_row.get("acc") or "").strip()
                if _acc:
                    _SCANFOLD_BY_ACC[_acc] = _row
                    _SCANFOLD_BY_ACC.setdefault(_acc.split(".")[0], _row)
        print("ScanFold index: %d accessions" % len(_SCANFOLD_BY_ACC))
    except Exception as _e:
        print("scanfold_full_summary.tsv load failed: %s" % _e)

_VIRUS_SLUG_BY_NAME = {}
if os.path.exists(_VIRUS_PAGE_INDEX_PATH):
    try:
        with open(_VIRUS_PAGE_INDEX_PATH, encoding="utf-8") as _vi_fh:
            _vi = json.load(_vi_fh)
        for _ent in _vi.get("entities") or []:
            _slug = (_ent.get("s") or "").strip()
            if not _slug:
                continue
            for _key in (_ent.get("n"), _ent.get("i")):
                _norm = _struct_norm(_key)
                if _norm:
                    _VIRUS_SLUG_BY_NAME.setdefault(_norm, _slug)
        print("Virus page index: %d names" % len(_VIRUS_SLUG_BY_NAME))
    except Exception as _e:
        print("virus_pages/index.json load failed: %s" % _e)

_OMICS_CACHE = {}
_OMICS_CACHE_MAX = 48


def _virus_slug(name, canon=""):
    for _key in (name, canon):
        _hit = _VIRUS_SLUG_BY_NAME.get(_struct_norm(_key))
        if _hit:
            return _hit
    for _key in (canon, name):
        _slug = re.sub(r"[^a-z0-9]+", "-", (_key or "").lower()).strip("-")
        if _slug and os.path.exists(os.path.join(_OMICS_DIR, _slug + ".genome.json")):
            return _slug
    return ""


def _load_json_cached(path):
    if not path or not os.path.exists(path):
        return None
    try:
        _mtime = os.path.getmtime(path)
    except OSError:
        return None
    _hit = _OMICS_CACHE.get(path)
    if _hit and _hit[0] == _mtime:
        return _hit[1]
    try:
        with open(path, encoding="utf-8") as _fh:
            _data = json.load(_fh)
    except Exception as _e:
        print("omics JSON load failed (%s): %s" % (path, _e))
        return None
    if len(_OMICS_CACHE) >= _OMICS_CACHE_MAX:
        _OMICS_CACHE.pop(next(iter(_OMICS_CACHE)), None)
    _OMICS_CACHE[path] = (_mtime, _data)
    return _data


def _omics_genome(slug):
    return _load_json_cached(os.path.join(_OMICS_DIR, slug + ".genome.json")) if slug else None


def _omics_rna(slug):
    return _load_json_cached(os.path.join(_RNA_DIR, slug + ".json")) if slug else None


def _ref_kpi(label, value):
    return dmc.Paper(withBorder=True, p="xs", radius="sm", children=[
        dmc.Text(str(label), size="10px", c="dimmed", tt="uppercase", fw=700),
        dmc.Text(str(value), size="lg", fw=700, c="#1a5276"),
    ])


def _ref_link(text, href):
    return dmc.Anchor(text, href=href, target="_blank", size="sm", c="blue")


def _ref_table(rows, columns, page_size=12):
    return dash_table.DataTable(
        data=rows, columns=columns, page_size=page_size,
        style_table={"overflowX": "auto"},
        style_cell={"fontSize": "12px", "padding": "6px", "textAlign": "left"},
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
        markdown_options={"link_target": "_blank"},
    )


def _ref_sequences_card(ref_rows, ref_kind, seq_map, files_by_acc, ref_url):
    if not ref_rows:
        return None
    items = []
    for _i, _r in enumerate(ref_rows):
        _acc = (_r.get("Accession") or "").strip()
        _seg = (_r.get("Segment") or "genome").strip()
        try:
            _len = int(_r.get("Length") or 0)
        except (TypeError, ValueError):
            _len = 0
        _seq = seq_map.get(_acc) or seq_map.get(_acc.split(".")[0]) or ""
        _files = files_by_acc.get(_acc.split(".")[0]) or files_by_acc.get(_acc) or {}
        _badges = [dmc.Badge(ref_kind or "Reference",
                             color="teal" if ref_kind == "RefSeq" else "blue",
                             variant="light", size="xs")]
        if _r.get("Nuc_Completeness"):
            _badges.append(dmc.Badge(str(_r.get("Nuc_Completeness")), color="gray",
                                     variant="light", size="xs"))
        _links = [_ref_link("NCBI ↗", "https://www.ncbi.nlm.nih.gov/nuccore/" + _urlq(_acc))]
        if _files.get("genome"):
            _links.append(_ref_link("FASTA ↓", _files["genome"]))
        _panel = [dmc.Group(gap="xs", align="center", mb="xs",
                            style={"flexWrap": "wrap", "rowGap": "4px"},
                            children=_badges + _links)]
        _title = _r.get("GenBank_Title") or ""
        if _title:
            _panel.append(dmc.Text(_title, size="xs", c="dimmed", mb="xs"))
        if _seq:
            _fasta = ">%s" % _acc + chr(10) + _seq
            _panel.append(html.Pre(_fasta, style={
                "fontSize": "11px", "lineHeight": "1.35", "maxHeight": "240px",
                "overflow": "auto", "background": "#f8f9fa", "border": "1px solid #e9ecef",
                "borderRadius": "6px", "padding": "10px", "whiteSpace": "pre-wrap",
                "wordBreak": "break-all", "margin": 0}))
            _panel.append(dmc.Text("%s nt" % "{:,}".format(len(_seq)), size="xs",
                                   c="dimmed", mt=4))
        else:
            _panel.append(dmc.Text("Sequence not present in the local FASTA index.",
                                   size="xs", c="dimmed"))
        items.append(dmc.AccordionItem([
            dmc.AccordionControl("%s · %s · %s bp" % (
                _seg, _acc, "{:,}".format(_len) if _len else "?")),
            dmc.AccordionPanel(_panel),
        ], value=_acc or str(_i)))
    _first = (ref_rows[0].get("Accession") or "") if ref_rows else ""
    return dmc.Paper(id="ref-sequences", withBorder=True, p="md", radius="md", mb="md",
                     style={"scrollMarginTop": "80px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("Reference sequences", order=5),
                dmc.Badge("Reference DB", color="teal", variant="light", size="sm"),
                dmc.Badge("%d segment%s" % (len(ref_rows), "" if len(ref_rows) == 1 else "s"),
                          color="gray", variant="light", size="sm"),
            ]),
            _ref_link("Open Reference DB ↗", ref_url),
        ]),
        dmc.Text("Full reference sequences from the Reference DB. Expand a segment to view "
                 "or copy FASTA; all GenBank records are in the Data tab.",
                 size="xs", c="dimmed", mb="sm"),
        dmc.Accordion(items, value=[_first] if _first else [], multiple=True,
                      variant="separated", chevronPosition="left"),
    ])


def _ref_proteins_card(proteins, ref_url, org_names):
    if not proteins:
        return None
    rows = []
    for _p in proteins:
        _pid = (_p.get("protein_id") or "").strip()
        _model = _model_for_acc(_pid)
        _plddt = _model.get("plddt") if _model else None
        _structure = "—"
        _reference = "—"
        for _org in org_names:
            if _structure == "—":
                _structure = _structure_cell(_pid, _org)
            if _reference == "—":
                _reference = _reference_cell(_pid, _org)
        rows.append({
            "segment": _p.get("segment") or "",
            "type": _p.get("type") or "CDS",
            "product": _p.get("product") or "",
            "position": _p.get("position") or "",
            "protein_id": _pid,
            "nt_aa": "%s / %s" % (
                _p.get("nt_len") if _p.get("nt_len") is not None else "—",
                _p.get("aa_len") if _p.get("aa_len") is not None else "—"),
            "plddt": _plddt,
            "structure": _structure,
            "reference": _reference,
        })
    return dmc.Paper(id="ref-proteins", withBorder=True, p="md", radius="md", mb="md",
                     style={"scrollMarginTop": "80px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("Reference proteins · CDS/PEP", order=5),
                dmc.Badge("%d CDS" % len(proteins), color="teal", variant="light", size="sm"),
            ]),
            _ref_link("Open Reference Proteins ↗", ref_url),
        ]),
        dmc.Text("CDS/PEP features annotated on the reference segments. pLDDT and 3D links "
                 "come from the curated best-per-protein library; exact-accession matches are "
                 "shown as 3D, otherwise the species list is linked.",
                 size="xs", c="dimmed", mb="sm"),
        _ref_table(rows, [
            {"name": "Segment/Sequence", "id": "segment"},
            {"name": "Type", "id": "type"},
            {"name": "Product", "id": "product"},
            {"name": "Position", "id": "position"},
            {"name": "Protein ID", "id": "protein_id"},
            {"name": "NT / PEP", "id": "nt_aa"},
            {"name": "pLDDT", "id": "plddt", "type": "numeric"},
            {"name": "3D", "id": "structure", "presentation": "markdown"},
            {"name": "Reference", "id": "reference", "presentation": "markdown"},
        ], page_size=20),
    ])


def _fmt_mfe(r):
    _mfe = r.get("mfe")
    if _mfe is not None:
        try:
            return "%.1f" % float(_mfe)
        except (TypeError, ValueError):
            return str(_mfe)
    _m5, _m3 = r.get("mfe_5"), r.get("mfe_3")
    if _m5 is not None or _m3 is not None:
        def _one(x):
            try:
                return "%.1f" % float(x) if x is not None else "—"
            except (TypeError, ValueError):
                return str(x)
        return "5′ %s / 3′ %s" % (_one(_m5), _one(_m3))
    return "—"


def _ref_rna_card(ref_rows, rna_json, features_url, scanfold_url, slug=""):
    if not rna_json:
        return None
    ref_bases = {(r.get("Accession") or "").split(".")[0]
                 for r in ref_rows if (r.get("Accession") or "").strip()}
    recs = []
    for _r in rna_json.get("records") or []:
        _base = (_r.get("accession") or "").split(".")[0]
        if not ref_bases or _base in ref_bases:
            recs.append(_r)
    if rna_json.get("not_applicable"):
        return dmc.Paper(id="ref-rna", withBorder=True, p="md", radius="md", mb="md",
                         style={"scrollMarginTop": "80px"}, children=[
            dmc.Title("RNA secondary structure", order=5, mb="xs"),
            dmc.Alert("RNA secondary structure is not applicable — DNA genome.",
                      color="yellow", variant="light"),
            _ref_link("Open Sequence Features & RNA ↗", features_url),
        ])
    if not recs:
        return None
    rows = []
    for _r in recs:
        _acc = _r.get("accession") or ""
        rows.append({
            "segment": _r.get("segment") or "",
            "accession": _acc,
            "length": _r.get("length"),
            "mode": {"full_length": "full-length",
                     "terminal_windows": "terminal windows"}.get(
                         _r.get("mode") or "", _r.get("mode") or ""),
            "mfe": _fmt_mfe(_r),
            "bp": _r.get("bp_mean_pairs"),
            "cluster": _r.get("srfm_cluster"),
            "links": "[Features](%s) · [ScanFold](%s)" % (
                "/features/?acc=" + _urlq(_acc),
                "/features/?sfacc=" + _urlq(_acc)),
        })
    _forna_blocks = []
    if slug:
        for _r in recs:
            if not (_r.get("dbn") and _r.get("sequence")):
                continue
            if (_r.get("mode") or "") != "full_length":
                continue
            _acc = _r.get("accession") or ""
            try:
                _forna_src = app.get_asset_url("rna_forna_viewer.html")
            except Exception:
                _forna_src = "/assets/rna_forna_viewer.html"
            _forna_src += "?slug=%s&acc=%s" % (_urlq(slug), _urlq(_acc))
            _forna_blocks.append(html.Div(style={"marginBottom": "10px"}, children=[
                dmc.Group(justify="space-between", align="center", mb="xs",
                          style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
                    dmc.Group(gap="xs", align="center", children=[
                        dmc.Text("forna force-directed 2D", size="xs", fw=700),
                        dmc.Badge("interactive", color="teal", variant="light", size="xs"),
                        dmc.Text("%s · %s nt" % (_acc, "{:,}".format(len(_r.get("sequence") or ""))),
                                 size="xs", c="dimmed"),
                    ]),
                    _ref_link("Open standalone ↗", _forna_src),
                ]),
                html.Iframe(src=_forna_src, title="forna RNA 2D structure %s" % _acc,
                            style={"width": "100%", "height": "560px",
                                   "border": "1px solid #e3e8ee", "borderRadius": "8px",
                                   "background": "#fff"}),
            ]))
            break

    _details = []
    for _r in recs[:3]:
        _acc = _r.get("accession") or ""
        if _r.get("dbn"):
            _details.append(html.Details([
                html.Summary("Dot-bracket · %s · %s nt" % (_acc, "{:,}".format(len(_r["dbn"])))),
                html.Pre(_r["dbn"], style={"fontSize": "10px", "whiteSpace": "pre-wrap",
                                           "wordBreak": "break-all", "maxWidth": "100%",
                                           "maxHeight": "180px", "overflow": "auto",
                                           "background": "#f8f9fa", "padding": "8px",
                                           "borderRadius": "6px"}),
            ], style={"marginTop": "8px"}))
        if _r.get("svg"):
            _details.append(html.Details([
                html.Summary("RNAplot SVG · %s · drag / zoom / rotate" % _acc),
                dmc.Group(gap="md", mt="xs", mb="xs", children=[
                    _ref_link("Open SVG ↗", _r["svg"]),
                    dmc.Text("Drag to pan, wheel/pinch to zoom, rotate in 90° steps, "
                             "double-click to fit. Viroid sequences are folded linearly; "
                             "the native circular/rod-like form is not modelled.",
                             size="xs", c="dimmed"),
                ]),
                html.Div(className="rna-live-viewer", **{"data-svg": _r["svg"]},
                         children=[html.Div("Loading interactive SVG…",
                                            className="rna-live-loading")]),
            ], style={"marginTop": "8px"}))
    return dmc.Paper(id="ref-rna", withBorder=True, p="md", radius="md", mb="md",
                     style={"scrollMarginTop": "80px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("RNA secondary structure", order=5),
                dmc.Badge("%d records" % len(recs), color="teal", variant="light", size="sm"),
            ]),
            _ref_link("Sequence Features & RNA ↗", features_url),
        ]),
        dmc.Text("Predicted RNA structure for the reference segments (RNAfold/BPfold). "
                 "Computational prediction, not experimental validation.",
                 size="xs", c="dimmed", mb="sm"),
        _ref_table(rows, [
            {"name": "Segment", "id": "segment"},
            {"name": "Accession", "id": "accession"},
            {"name": "Length", "id": "length", "type": "numeric"},
            {"name": "Mode", "id": "mode"},
            {"name": "MFE (kcal/mol)", "id": "mfe"},
            {"name": "BPfold pairs", "id": "bp", "type": "numeric"},
            {"name": "SRFM cluster", "id": "cluster", "type": "numeric"},
            {"name": "Links", "id": "links", "presentation": "markdown"},
        ], page_size=10),
        *_forna_blocks,
        *_details,
    ])


def _ref_structures_card(structures, ref_pids, disp, atlas_url):
    if not structures:
        return dmc.Paper(id="ref-structures", withBorder=True, p="md", radius="md", mb="md",
                         style={"scrollMarginTop": "80px"}, children=[
            dmc.Group(justify="space-between", align="center", mb="xs", children=[
                dmc.Title("Protein structures", order=5),
                dmc.Badge("0 models", color="gray", variant="light", size="sm"),
            ]),
            dmc.Text("No protein structure model is indexed for this virus. Browse the full "
                     "structure atlas for related models.", size="xs", c="dimmed", mb="sm"),
            _ref_link("Open Structure Atlas ↗", atlas_url),
        ])
    matched = [s for s in structures if (s.get("acc") or "") in ref_pids]
    _total_models = len(structures)
    shown = sorted(matched or structures,
                   key=lambda s: float(s.get("plddt") or 0), reverse=True)[:10]
    rows = []
    for _s in shown:
        _fas = _s.get("fas") or ""
        _href = ("/structures3d/rvpsd.html?species=%s&fas=%s"
                 % (_urlq(_s.get("viewer_species") or disp), _urlq(_fas))) if _fas else ""
        _plddt = _s.get("plddt")
        if _plddt is None:
            _m = _model_for_acc(_s.get("acc") or "")
            _plddt = _m.get("plddt") if _m else None
        rows.append({
            "product": _s.get("product") or "",
            "acc": _s.get("acc") or "",
            "plddt": _plddt,
            "host": _s.get("host") or "—",
            "view3d": ("[Open 3D ↗](%s)" % _href) if _href else "—",
        })
    if matched:
        note = ("Models matched to the exact reference proteins (%d). The full atlas has "
                "%d model%s for this species." % (len(matched), _total_models,
                                                   "" if _total_models == 1 else "s"))
        _badge = "%d matched / %d total" % (len(matched), _total_models)
    else:
        note = ("No model is indexed for the exact reference protein; showing the best models "
                "for this species. The full atlas has %d models." % _total_models)
        _badge = "%d models" % _total_models
    return dmc.Paper(id="ref-structures", withBorder=True, p="md", radius="md", mb="md",
                     style={"scrollMarginTop": "80px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("Protein structures", order=5),
                dmc.Badge(_badge, color="teal", variant="light", size="sm"),
            ]),
            _ref_link("Open Structure Atlas ↗", atlas_url),
        ]),
        dmc.Text(note, size="xs", c="dimmed", mb="sm"),
        _ref_table(rows, [
            {"name": "Product", "id": "product"},
            {"name": "Protein", "id": "acc"},
            {"name": "pLDDT", "id": "plddt", "type": "numeric"},
            {"name": "Host", "id": "host"},
            {"name": "3D", "id": "view3d", "presentation": "markdown"},
        ], page_size=10),
    ])


def _ref_scanfold_card(ref_rows, sf_by_acc, features_url):
    rows = []
    for _r in ref_rows:
        _acc = (_r.get("Accession") or "").strip()
        _sf = sf_by_acc.get(_acc) or sf_by_acc.get(_acc.split(".")[0])
        if not _sf:
            continue
        _cov = _sf.get("cover_frac")
        try:
            _cov = "%.1f%%" % (float(_cov) * 100)
        except (TypeError, ValueError):
            _cov = "—"
        rows.append({
            "segment": _r.get("Segment") or "genome",
            "acc": _acc,
            "len": _sf.get("len"),
            "windows": _sf.get("windows"),
            "zmin": _sf.get("zmin"),
            "z2": _sf.get("n_z2"),
            "regions": _sf.get("regions"),
            "coverage": _cov,
            "mean_ed": _sf.get("mean_ed"),
            "min_mfe": _sf.get("min_mfe"),
            "links": "[ScanFold ↗](%s)" % ("/features/?sfacc=" + _urlq(_acc)),
        })
    if not rows:
        return None
    return dmc.Paper(id="ref-scanfold", withBorder=True, p="md", radius="md", mb="md",
                     style={"scrollMarginTop": "80px"}, children=[
        dmc.Group(justify="space-between", align="center", mb="xs",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title("ScanFold RNA structure", order=5),
                dmc.Badge("%d accessions" % len(rows), color="teal", variant="light", size="sm"),
            ]),
            dmc.Group(gap="md", children=[
                _ref_link("ScanFold tool ↗", "/scanfold/"),
                _ref_link("Features & RNA ↗", features_url),
            ]),
        ]),
        dmc.Text("ScanFold 2.0 fast-screen: 120 nt windows, shuffle background, per-window "
                 "z-score, ensemble diversity and stable-region calls. Computational prediction, "
                 "not experimental validation.", size="xs", c="dimmed", mb="sm"),
        _ref_table(rows, [
            {"name": "Segment", "id": "segment"},
            {"name": "Accession", "id": "acc"},
            {"name": "Length", "id": "len", "type": "numeric"},
            {"name": "Windows", "id": "windows", "type": "numeric"},
            {"name": "min z", "id": "zmin", "type": "numeric"},
            {"name": "z≥2 windows", "id": "z2", "type": "numeric"},
            {"name": "Stable regions", "id": "regions", "type": "numeric"},
            {"name": "Coverage", "id": "coverage"},
            {"name": "Mean ED", "id": "mean_ed", "type": "numeric"},
            {"name": "Min MFE", "id": "min_mfe", "type": "numeric"},
            {"name": "Links", "id": "links", "presentation": "markdown"},
        ], page_size=10),
    ])


def build_profile(name):
    """Cached entry point — see _build_profile_uncached for the actual assembly."""
    key = (name or "").strip().lower()
    hit = _PROFILE_CACHE.get(key)
    if hit is not None:
        return hit
    built = _build_profile_uncached(name)
    if len(_PROFILE_CACHE) >= _PROFILE_CACHE_MAX:
        # Drop the oldest entry; profiles are cheap to rebuild and rarely revisited in bulk.
        _PROFILE_CACHE.pop(next(iter(_PROFILE_CACHE)), None)
    _PROFILE_CACHE[key] = built
    return built


def _build_profile_uncached(name):
    """Build single-virus detail Dash components (downloads/maps/proteins/literature/primers)."""
    info = _profile_info(name) or {}
    # Genome_annotations dir uses Species_ICTV naming; may differ from Explorer Organism (NCBI-priority)
    canon = (info.get("Species_ICTV", "") or info.get("Species_NCBI", "") or name).strip()
    sp_safe = canon.replace("/", "_")
    sp_dir = os.path.join(_GENOME_DIR, sp_safe)

    # 1. Download links (local genome_annotations, served via /virus/files/)
    accs = []
    if os.path.isdir(sp_dir):
        for gb in sorted(glob.glob(os.path.join(sp_dir, "*.gb"))):
            ac = os.path.splitext(os.path.basename(gb))[0]
            cand = {"genome": ac + "_genome.fasta", "cds": ac + "_cds.fasta",
                    "protein": ac + "_protein.fasta", "gff3": ac + ".gff3", "gb": ac + ".gb"}
            files = {k: "/virus/files/%s/%s" % (sp_safe, fn) for k, fn in cand.items()
                     if os.path.exists(os.path.join(sp_dir, fn))}
            accs.append({"name": ac, "files": files})

    # Quick view is reference-only: prefer the species' RefSeq rows, else the
    # complete-reference GenBank rows. The Data tab keeps the full sequence set.
    _ref_rows, _ref_kind = _reference_genomes(name, canon)
    _ref_rows.sort(key=lambda r: ((r.get("Segment") or "").strip(),
                                  (r.get("Accession") or "").strip()))
    _ref_bases = {(r.get("Accession") or "").split(".")[0]
                  for r in _ref_rows if (r.get("Accession") or "").strip()}
    if _ref_bases:
        _ref_accs = [a for a in accs if a["name"].split(".")[0] in _ref_bases]
        if _ref_accs:
            _ref_order = {(r.get("Accession") or "").split(".")[0]: i
                          for i, r in enumerate(_ref_rows)}
            accs = sorted(_ref_accs, key=lambda a: _ref_order.get(a["name"].split(".")[0], 999))

    # 2. Parse structure per accession; deduplicate by (len//100, CDS product set) signature.
    #    Multiple isolates of the same segment → single plot; different segments (DNA-A/DNA-B, RNA1/2/3) → separate plots.
    # Ref.Info.tsv 用 ICTV 名，Explorer 传进来的是 NCBI 名（如 Cucumber mosaic virus vs Cucumovirus CMV）
    # → 两个名字都要查，否则 acc_seg 恒为空、节段标签全丢。表在启动时已索引，这里只做查表。
    acc_seg = {}
    for _sp in (name.lower(), canon.lower()):
        acc_seg.update(_REF_SEG_BY_SPECIES.get(_sp, {}))

    proteins = []
    groups = {}  # group_key -> {rep, seg_label, glen, feats, n}
    submitters = {}  # 提交单位 -> 记录数（从 gb 的 JOURNAL Submitted 块解析）
    for a in accs[:80]:
        gbp = os.path.join(sp_dir, a["name"] + ".gb")
        if not os.path.exists(gbp):
            continue
        txt = open(gbp, encoding="utf-8", errors="replace").read()
        for sm in re.finditer(r'JOURNAL\s+Submitted\s*\([^)]*\)\s*(.*?)(?=\n[A-Z/]|\Z)', txt, re.S):
            inst = re.sub(r'\s+', ' ', sm.group(1)).strip().rstrip(',').strip()
            if inst:
                submitters[inst] = submitters.get(inst, 0) + 1
        lm = re.search(r'^LOCUS\s+\S+\s+(\d+)\s+bp', txt, re.M)
        glen = int(lm.group(1)) if lm else 0
        cds = []
        for m in re.finditer(r'\n     CDS\s+([^\n]+)', txt):
            loc = m.group(1).strip()
            posm = re.search(r'(\d+\.\.\d+)', loc)
            seg = txt[m.end():m.end() + 1500]
            nf = re.search(r'\n     [A-Za-z]', seg)
            if nf:
                seg = seg[:nf.start()]
            prodm = re.search(r'/product="([^"]*)"', seg, re.S)
            pidm = re.search(r'/protein_id="([^"]*)"', seg)
            prod = re.sub(r"\s+", " ", prodm.group(1)) if prodm else "CDS"
            nums = re.findall(r'\d+', loc)
            cds.append({"product": prod, "position": posm.group(1) if posm else loc,
                        "protein_id": pidm.group(1) if pidm else "",
                        "start": int(nums[0]) if len(nums) >= 2 else 0,
                        "end": int(nums[-1]) if len(nums) >= 2 else 0,
                        "strand": -1 if "complement" in loc else 1})
        if not glen and cds:
            glen = max(c["end"] for c in cds)
        # group key: Segment name first (normalized), else by structure signature
        raw_seg = acc_seg.get(a["name"], "").strip().replace(" ", "").replace("-", "")
        gkey = raw_seg if raw_seg else ("L%d|%s" % (glen // 100, tuple(sorted(c["product"] for c in cds))))
        if gkey not in groups:
            feats = [{"start": c["start"], "end": c["end"], "strand": c["strand"], "label": c["product"]}
                     for c in cds if c["end"]]
            groups[gkey] = {"rep": a["name"], "seg_label": (acc_seg.get(a["name"], "") or "") if raw_seg else "",
                            "glen": glen, "feats": feats, "n": 0}
            for c in cds:
                proteins.append({"segment": acc_seg.get(a["name"], "") or a["name"], "product": c["product"],
                                 "position": c["position"], "protein_id": c["protein_id"]})
        groups[gkey]["n"] += 1
    segments = sorted(groups.values(), key=lambda g: -g["glen"])

    # 3. Literature lives in the full profile; Quick view stays reference-only.

    # 4. Primer count（启动时已按物种聚合，此处只查表）
    pc = _PRIMER_COUNTS.get(name.lower(), 0)

    # ── Reference DB / omics data for the Ref virus tab ──
    disp = info.get("Species_ICTV", "") or info.get("Species_NCBI", "") or name
    _slug = _virus_slug(name, canon)
    _genome_json = _omics_genome(_slug)
    _rna_json = _omics_rna(_slug)
    _ref_order = {(r.get("Accession") or "").split(".")[0]: i
                  for i, r in enumerate(_ref_rows)}
    _ref_seg_by_base = {(r.get("Accession") or "").split(".")[0]:
                        (r.get("Segment") or "").strip() for r in _ref_rows}
    _ref_genome_accs = []
    if _genome_json and (_ref_bases or not _ref_rows):
        _g_by_base = {(a.get("accession") or "").split(".")[0]: a
                      for a in _genome_json.get("accessions") or []}
        _wanted = _ref_bases or set(_g_by_base)
        _ref_genome_accs = [_g_by_base[_b] for _b in _wanted if _b in _g_by_base]
        _ref_genome_accs.sort(key=lambda a: _ref_order.get(
            (a.get("accession") or "").split(".")[0], 999))
    if _ref_genome_accs:
        _prot_rows = []
        for _a in _ref_genome_accs:
            _base = (_a.get("accession") or "").split(".")[0]
            _seg = _ref_seg_by_base.get(_base) or (_a.get("segment") or _base)
            for _c in _a.get("cds") or []:
                _start, _end = _c.get("start"), _c.get("end")
                _pos = ("%s..%s" % (_start, _end)) if _start is not None and _end is not None else ""
                _nt = _c.get("nt") or ""
                _aa = _c.get("aa") or ""
                _prot_rows.append({
                    "segment": _seg,
                    "type": _c.get("feature_type") or "CDS",
                    "product": _c.get("product") or "CDS",
                    "position": _pos,
                    "protein_id": _c.get("protein_id") or "",
                    "nt_len": len(_nt) if _nt else None,
                    "aa_len": len(_aa) if _aa else None,
                })
        proteins = _prot_rows
        _seg_rows = []
        for _a in _ref_genome_accs:
            _base = (_a.get("accession") or "").split(".")[0]
            _seg = _ref_seg_by_base.get(_base) or (_a.get("segment") or _base)
            _feats = []
            for _c in _a.get("cds") or []:
                if (_c.get("feature_type") or "CDS") == "mat_peptide":
                    continue
                try:
                    _start = int(_c.get("start") or 0)
                    _end = int(_c.get("end") or 0)
                except (TypeError, ValueError):
                    continue
                if _end <= 0:
                    continue
                _feats.append({"start": _start, "end": _end,
                               "strand": -1 if str(_c.get("strand") or "+").startswith("-") else 1,
                               "label": _c.get("product") or "CDS"})
            _glen = int(_a.get("length") or 0) or max((f["end"] for f in _feats), default=0)
            _seg_rows.append({"rep": _base, "seg_label": _seg, "glen": _glen,
                              "feats": _feats, "n": 1})
        segments = sorted(_seg_rows, key=lambda g: -g["glen"])
    if not accs and _ref_genome_accs:
        for _a in _ref_genome_accs:
            _dir = _a.get("dir") or canon
            _files = {}
            for _typ, _fn in (_a.get("files") or {}).items():
                _key = {"genome_fasta": "genome", "cds_fasta": "cds",
                        "protein_fasta": "protein", "gff3": "gff3",
                        "gb": "gb"}.get(_typ)
                if _key and _fn:
                    _files[_key] = "/virus/files/%s/%s" % (_urlq(_dir), _urlq(_fn))
            if _files:
                accs.append({"name": _a.get("accession") or "", "files": _files})
    _files_by_acc = {a["name"]: a.get("files") or {} for a in accs}
    _ref_seq_map = {}
    _ref_accs_full = [(r.get("Accession") or "").strip() for r in _ref_rows]
    if _ref_accs_full:
        try:
            _ref_seq_map = SEQ_INDEX.get_many(_ref_accs_full)
        except Exception as _e:
            print("reference sequence lookup failed: %s" % _e)
    _rna_recs = []
    if _rna_json:
        for _rec in _rna_json.get("records") or []:
            _base = (_rec.get("accession") or "").split(".")[0]
            if not _ref_bases or _base in _ref_bases:
                _rna_recs.append(_rec)
    _structs = (_genome_json.get("structures") or []) if _genome_json else []
    _ref_pids = {p.get("protein_id") for p in proteins if p.get("protein_id")}
    _sf_pairs = []
    for _r in _ref_rows:
        _acc = (_r.get("Accession") or "").strip()
        _sf = _SCANFOLD_BY_ACC.get(_acc) or _SCANFOLD_BY_ACC.get(_acc.split(".")[0])
        if _sf:
            _sf_pairs.append((_r, _sf))
    _primary_acc = ((_ref_rows[0].get("Accession") or "").strip() if _ref_rows
                    else (accs[0]["name"] if accs else ""))
    _features_url = "/features/?acc=" + _urlq(_primary_acc) if _primary_acc else "/features/"
    _scanfold_url = "/features/?sfacc=" + _urlq(_primary_acc) if _primary_acc else "/scanfold/"
    _atlas_url = "/structures3d/rvpsd.html?species=" + _urlq(disp)

    # ── Assemble Dash components ──
    _fam = info.get("VMR_Family") or info.get("Family") or ""
    _gen = info.get("VMR_Genus") or info.get("Genus") or ""
    if _ref_rows:
        _ref_total = 0
        for _r in _ref_rows:
            try:
                _ref_total += int(_r.get("Length") or 0)
            except (TypeError, ValueError):
                pass
        _nseg = len(_ref_rows)
        _has_segments = any((r.get("Segment") or "").strip() for r in _ref_rows)
        if _ref_kind == "RefSeq":
            _seg_label = ("%d RefSeq segments" % _nseg) if _nseg > 1 else "RefSeq genome"
        elif _has_segments:
            _seg_label = ("%d reference segments" % _nseg) if _nseg > 1 else "reference segment"
        else:
            _seg_label = ("%d reference genomes" % _nseg) if _nseg > 1 else "reference genome"
        meta = " · ".join([x for x in [
            _fam, _gen,
            _ref_rows[0].get("Molecule_type", "") or info.get("Molecule_type", ""),
            _ref_rows[0].get("Topology", "") or info.get("Topology", ""),
            _seg_label,
            ("{:,} bp total".format(_ref_total) if _ref_total else ""),
        ] if x])
    else:
        meta = " · ".join([x for x in [_fam, _gen, info.get("Molecule_type", ""),
                                       info.get("Topology", ""),
                                       (info.get("Length", "") + " bp") if info.get("Length", "") else "",
                                       "%d reference genomes" % len(accs)] if x])
    if not meta:
        meta = "Coverage / evidence entity — no reference-genome profile in the current snapshot."
    _ref_total = 0
    for _r in _ref_rows:
        try:
            _ref_total += int(_r.get("Length") or 0)
        except (TypeError, ValueError):
            pass
    _n_segments = len(_ref_rows) if _ref_rows else len(accs)
    _n_sf = len(_sf_pairs)
    _kpis = [
        _ref_kpi("Reference segments", _n_segments),
        _ref_kpi("Total length", ("{:,} bp".format(_ref_total) if _ref_total else "—")),
        _ref_kpi("CDS / proteins", len(proteins)),
        _ref_kpi("3D models (ref/all)",
                 ("%d / %d" % (len([s for s in _structs if (s.get("acc") or "") in _ref_pids]),
                               len(_structs))) if _structs else "0"),
        _ref_kpi("RNA records", len(_rna_recs)),
        _ref_kpi("ScanFold", _n_sf),
    ]
    _data_href = "/explorer/?virus=%s&tab=table" % _urlq(name)
    _full_href = ("/viruspage/sequence.html?v=" + _urlq(_slug)) if _slug else (
        "/viruspage/sequence.html?q=" + _urlq(disp))
    _action_links = [
        _ref_link("Reference DB ↗", "/reference/?q=" + _urlq(disp)),
        _ref_link("Reference Proteins ↗", _reference_species_url(disp)),
        _ref_link("Sequence Features & RNA ↗", _features_url),
        _ref_link("Protein Structures ↗", _atlas_url),
        _ref_link("ScanFold ↗", _scanfold_url),
        _ref_link("Full sequence page ↗", _full_href),
        dmc.Anchor("All sequences in Data →", href=_data_href, size="sm", c="blue"),
    ]
    _hero_children = [
        dmc.Group(justify="space-between", align="center",
                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
            dmc.Group(gap="xs", align="center", children=[
                dmc.Title(disp, order=3, c="#1a5276"),
                dmc.Badge("Reference DB", color="teal", variant="filled", size="sm"),
                dmc.Badge(_ref_kind or "Reference",
                          color="teal" if _ref_kind == "RefSeq" else "blue",
                          variant="light", size="sm"),
            ]),
            dmc.Text("Ref virus · reference-only view", size="xs", c="dimmed", fw=600),
        ]),
        dmc.Text(meta, size="sm", c="dimmed", mt=4),
    ]
    if _ref_rows:
        _hero_children.append(dmc.Group(
            gap=6, mt="xs", style={"flexWrap": "wrap", "rowGap": "4px"},
            children=[dmc.Badge("%s · %s" % ((r.get("Segment") or "genome"),
                                             (r.get("Accession") or "")),
                                color="gray", variant="light", size="sm")
                      for r in _ref_rows[:12]]))
    _hero_children.extend([
        dmc.SimpleGrid(cols={"base": 2, "sm": 3, "md": 6}, spacing="xs", mt="sm",
                       children=_kpis),
        dmc.Group(gap="md", mt="sm", style={"flexWrap": "wrap", "rowGap": "6px"},
                  children=_action_links),
        dmc.Text("Ref virus shows the Reference DB record only. Full GenBank records, filters "
                 "and exports are in the Data tab; the complete cited dossier is in the full profile.",
                 size="xs", c="dimmed", mt=6),
    ])
    _nav_style = {"display": "inline-flex", "alignItems": "center",
                  "padding": "3px 10px", "borderRadius": "999px",
                  "fontSize": "12px", "fontWeight": 600, "color": "#1f6fa9",
                  "background": "#eef4fb", "border": "1px solid #cfe0f2",
                  "textDecoration": "none"}
    _nav_defs = [("Reference DB", "ref-sequences")]
    _nav_defs.append(("Genome map", "ref-genome"))
    if proteins:
        _nav_defs.append(("Proteins", "ref-proteins"))
    if _rna_recs:
        _nav_defs.append(("RNA structure", "ref-rna"))
    if _structs:
        _nav_defs.append(("Protein 3D", "ref-structures"))
    if _sf_pairs:
        _nav_defs.append(("ScanFold", "ref-scanfold"))
    _nav = dmc.Group(gap="xs", style={"flexWrap": "wrap", "rowGap": "6px"},
                     children=[html.A(_label, href="#" + _anchor, style=_nav_style)
                               for _label, _anchor in _nav_defs])
    out = [
        dmc.Paper(id="profile-header", withBorder=True, p="md", radius="md", mb="md",
                  children=_hero_children),
        dmc.Paper(withBorder=True, p="xs", radius="md", mb="md", children=[
            dmc.Group(gap="xs", align="center", style={"flexWrap": "wrap", "rowGap": "6px"},
                      children=[dmc.Text("Jump to:", size="xs", c="dimmed", fw=700), _nav]),
        ]),
    ]

    # VGV reference genome browser (curated tracks; primary = longest segment)
    vgv_card = None
    _vrows = (_VGV_ROWS_BY_SPECIES.get(canon.strip().lower())
              or _VGV_ROWS_BY_SPECIES.get(name.strip().lower()) or [])
    if _vrows:
        _vrows = sorted(_vrows, key=lambda r: int(r.get("length") or 0), reverse=True)

        def _vgv_url(r):
            _a = r.get("acc")
            return ("/tools/vgv/gb/?spe=%s&loc=%s:1..%d&track=seq+ref+pro+prodom&embed=1"
                    % (_urlq(_a), _urlq(_a), int(r.get("length") or 0)))

        _vrow = _vrows[0]
        _vurl = _vgv_url(_vrow)
        _vgv_children = [
            dmc.Group(justify="space-between", align="center", mb="xs",
                      style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
                dmc.Group(gap="xs", align="center", children=[
                    dmc.Title("Reference Genome Browser", order=5),
                    dmc.Badge("VGV", color="teal", variant="light", size="sm"),
                    dmc.Badge("interactive", color="blue", variant="light", size="sm"),
                ]),
                dmc.Anchor("open in new tab ↗", href=_vurl, target="_blank", size="sm", c="blue"),
            ]),
            dmc.Text("Curated reference track: %s · %s · %s bp. Sequence / CDS / Protein / Pfam / GC tracks; "
                     "zoom, crosshairs, Save Image. VGV tracks may use a different reference isolate "
                     "than the RefSeq record above."
                     % (_vrow.get("segment") or "genome", _vrow.get("acc") or "",
                        "{:,}".format(int(_vrow.get("length") or 0))),
                     size="xs", c="dimmed", mb="xs"),
            html.Iframe(src=_vurl, title="VGV reference genome browser",
                        style={"width": "100%", "height": "680px", "border": "1px solid #e3e8ee",
                               "borderRadius": "8px", "background": "#fff"}),
        ]
        if len(_vrows) > 1:
            _vgv_children.append(dmc.Group(
                gap=6, mt="xs", align="center", style={"flexWrap": "wrap", "rowGap": "5px"},
                children=[dmc.Text("Other reference segments:", size="xs", c="dimmed")] + [
                    dmc.Anchor("%s · %s ↗" % (r.get("segment") or "genome", r.get("acc") or ""),
                               href=_vgv_url(r), target="_blank",
                               style={"fontSize": "11.5px", "fontWeight": 600, "color": "#1f6fa9",
                                      "background": "#e7f1fa", "border": "1px solid #bcd8f0",
                                      "borderRadius": "4px", "padding": "2px 8px",
                                      "textDecoration": "none"})
                    for r in _vrows[1:]]))
        vgv_card = dmc.Paper(withBorder=True, p="md", radius="md", mb="md",
                             children=_vgv_children)



    download_card = None
    if accs:
        rows = []
        # 下载按钮：每种文件给一个可辨识的颜色（旧版 gff3/gb 用 gray，看起来像禁用）。
        # 用带样式的 <a> 而不是 <a><button> 嵌套 —— 后者是非法 HTML，点击行为依赖浏览器容错。
        _DL_STYLE = {
            "genome":  ("#1864ab", "#e7f1fa", "#bcd8f0"),
            "cds":     ("#0b7285", "#e3f4f7", "#b6e0e8"),
            "protein": ("#2b8a3e", "#e9f7ec", "#c0e6c8"),
            "gff3":    ("#5f3dc4", "#f0ebfa", "#d5c9f0"),
            "gb":      ("#a15c00", "#fdf3e3", "#f0dcb8"),
        }
        for a in accs:
            btns = []
            for typ, url in a["files"].items():
                fg, bg, bd = _DL_STYLE.get(typ, ("#495057", "#f1f3f5", "#dee2e6"))
                btns.append(dmc.Anchor(
                    "%s %s" % (a["name"], typ), href=url, target="_blank",
                    style={
                        "display": "inline-flex", "alignItems": "center",
                        "padding": "3px 10px", "borderRadius": "4px",
                        "fontSize": "11.5px", "fontWeight": 600,
                        "color": fg, "background": bg,
                        "border": "1px solid " + bd,
                        "textDecoration": "none", "lineHeight": "1.5",
                    }))
            rows.append(dmc.Group(gap=6, children=btns, mb=4))
        download_card = dmc.Paper(withBorder=True, p="md", radius="md", mb="md", children=[
            dmc.Title("Reference Genome Downloads (%d)" % len(accs), order=5, mb="xs"),
            dmc.Text("Genome / CDS / protein / GFF3 / GenBank for the reference segment(s).",
                     size="xs", c="dimmed", mb="sm"),
            *rows])

    # Genome Map: gbdraw 离线 SVG 优先（src/tools/genome_maps 批量产物，nginx /data/genome_maps/ 提供）。
    # 拓扑按 GenBank LOCUS 圈/线不混；节段各一张 SVG；多节段物种另有 panel 合图。
    # index 键为 ICTV 名而 Explorer 传 NCBI 名 → canon（Species_ICTV）优先、name 兜底；
    # 两查都未命中才回落到下面的 plotly 现画。
    map_card = None
    _gm = _genome_maps_lookup(canon) or _genome_maps_lookup(name)
    _segs = (_gm.get("segments") or []) if _gm else []
    _gm_main = (_gm.get("panel") or (_segs[0].get("svg") if _segs else "")) if _gm else ""
    if _gm_main:
        _segs = _gm.get("segments") or []
        _chips = []
        for _s in _segs:
            if not _s.get("svg"):
                continue
            _cap = "%s · %s · %s bp · %d CDS · %s" % (
                _s.get("segment") or "genome",
                _s.get("accession") or "?",
                "{:,}".format(_s["length"]) if _s.get("length") else "?",
                _s.get("n_cds") or 0,
                _s.get("mode") or _s.get("topology") or "?")
            if _s.get("topology_override"):
                _cap += " (majority)"
            _chips.append(html.A(_cap, href=_GM_BASE_URL + _s["svg"], target="_blank",
                                 style={"display": "inline-flex", "padding": "2px 8px",
                                        "borderRadius": "4px", "fontSize": "11px", "fontWeight": 600,
                                        "color": "#5f3dc4", "background": "#f0ebfa",
                                        "border": "1px solid #d5c9f0", "textDecoration": "none"}))
        _badges = [
            dmc.Badge("gbdraw", color="grape", variant="light", size="sm"),
            dmc.Badge("Circular" if _gm.get("topology") == "circular" else "Linear",
                      color="blue", variant="light", size="sm"),
        ]
        if _gm.get("segmented"):
            _badges.append(dmc.Badge("%d segments" % len(_segs), color="teal", variant="light", size="sm"))
        if _gm.get("topology_conflict"):
            _badges.append(dmc.Badge("topology unified", color="orange", variant="light", size="sm"))
        _tip = ("Topology follows each GenBank LOCUS — circular/linear never forced. Click a chip to open the full-size SVG."
                if _gm.get("segmented") else
                "Topology follows the GenBank LOCUS — circular and linear are never forced.")
        map_card = dmc.Paper(id="profile-genome", withBorder=True, p="md", radius="md", mb="md", children=[
            dmc.Group(justify="space-between", align="center", style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
                dmc.Group(gap="xs", align="center", children=[dmc.Title("Genome map & annotation", order=5), *_badges]),
                html.A("open SVG ↗", href=_GM_BASE_URL + _gm_main, target="_blank",
                       style={"fontSize": "12px", "color": "#1f6fa9"}),
            ]),
            dmc.Text(_tip, size="xs", c="dimmed", mb="xs"),
            html.Img(src=_GM_BASE_URL + _gm_main, alt="gbdraw genome map",
                     style={"maxWidth": ("min(680px, 100%)" if _gm.get("segmented")
                                         else ("min(460px, 100%)" if _gm.get("topology") == "circular"
                                               else "min(600px, 100%)")),
                            "width": "100%", "height": "auto", "maxHeight": "520px",
                            "objectFit": "contain",
                            "display": "block", "margin": "6px auto 10px"}),
            dmc.Group(gap=5, style={"flexWrap": "wrap", "rowGap": "5px"}, children=_chips),
        ])
    else:
        # Genome Map: one per distinct structure (segment), deduplicated by isolate. Viroids (no CDS) show genome backbone only.
        seg_with_feats = segments
        has_any_cds = any(s["feats"] for s in segments)
        if segments:
            graphs = []
            for s in segments:
                seglab = (" · " + s["seg_label"]) if s["seg_label"] else ""
                iso = (" · %d isolates" % s["n"]) if s["n"] > 1 else ""
                graphs.append(dmc.Text("%s%s · %s bp · %d CDS%s" % (s["rep"], seglab, s["glen"] or "?", len(s["feats"]), iso),
                                       size="xs", fw=600, mt="xs"))
                if s["feats"]:
                    graphs.append(dcc.Graph(responsive=True, figure=_genome_map_fig(s["feats"], s["glen"]),
                                            config={"displayModeBar": False, "responsive": True}, style={"height": "180px"}))
                else:
                    # No CDS (viroid etc.): circular map
                    import math
                    n = min(s["glen"] or 1, 2000)  # sampling for smooth circle
                    r = 1
                    theta = [2 * math.pi * i / n for i in range(n + 1)]
                    cx, cy = [r * math.cos(t) for t in theta], [r * math.sin(t) for t in theta]
                    fig = go.Figure()
                    fig.add_trace(go.Scatter(x=cx, y=cy, mode="lines", line=dict(color="#adb5bd", width=3),
                        hovertext="%s bp circular" % (s["glen"] or "?"), hoverinfo="text", showlegend=False))
                    fig.add_annotation(x=0, y=0, text="Circular · %s bp<br>No CDS (viroid/non-coding)" % (s["glen"] or "?"),
                        showarrow=False, font=dict(size=9, color="#888"))
                    fig.update_layout(height=220, margin=dict(l=8, r=8, t=4, b=4), plot_bgcolor="white",
                        xaxis=dict(visible=False, scaleanchor="y", scaleratio=1, fixedrange=True),
                        yaxis=dict(visible=False, fixedrange=True))
                    graphs.append(dcc.Graph(responsive=True, figure=fig, config={"displayModeBar": False, "responsive": True}, style={"height": "240px"}))
            gtitle = ("Genome map & annotation (%d segments)" % len(segments)
                      if len(segments) > 1 else "Genome map & annotation")
            tip = "Colored arrows = CDS, top row = plus strand / bottom row = minus strand. Hover for product and position. Multiple isolates of the same segment merged." if has_any_cds else "Viroid — no CDS features; genome backbone only."
            map_card = dmc.Paper(id="profile-genome", withBorder=True, p="md", radius="md", mb="md", children=[
                dmc.Title(gtitle, order=5, mb="xs"),
                dmc.Text(tip, size="xs", c="dimmed", mb="xs"),
            *graphs])

    protein_card = _ref_proteins_card(
        proteins, _reference_species_url(disp),
        [x for x in (disp, canon, name) if x])
    from urllib.parse import quote as _q
    links = [
        dmc.Anchor("Vector-Host Relations (/vector/) →",
                   href="/vector/?virus=" + _q(disp), target="_blank", size="sm", c="blue"),
        dmc.Anchor("3D structures (/structures3d/) →",
                   href="/structures3d/rvpsd.html?species=" + _q(disp), target="_blank", size="sm", c="blue"),
        dmc.Anchor("Reference proteins (/reference/protein/) →",
                   href=_reference_species_url(disp), target="_blank", size="sm", c="blue"),
        dmc.Anchor("REST API (/api/v1/search) →",
                   href="/api/v1/search?q=" + _q(disp), target="_blank", size="sm", c="blue"),
    ]
    if pc > 0:
        links.insert(1, dmc.Anchor("Primer Database (%d records) →" % pc,
                                   href="/primers/search?q=" + _q(disp), target="_blank", size="sm", c="blue"))
    resources_card = dmc.Paper(id="profile-resources", withBorder=True, p="md", radius="md", children=[
        dmc.Title("Related Resources", order=5, mb="xs"),
        dmc.Text("Literature, symptoms and the complete cited dossier are in the full profile.",
                 size="xs", c="dimmed", mb="sm"),
        dmc.Group(gap="md", style={"flexWrap": "wrap", "rowGap": "6px"}, children=links)])

    # Ref virus layout: summary → modules → reference browser/map → CDS/PEP →
    # RNA → protein 3D → ScanFold → downloads/resources.
    ref_seq_card = _ref_sequences_card(
        _ref_rows, _ref_kind, _ref_seq_map, _files_by_acc,
        "/reference/?q=" + _urlq(disp))
    rna_card = _ref_rna_card(_ref_rows, _rna_json, _features_url, _scanfold_url, _slug)
    struct_card = _ref_structures_card(_structs, _ref_pids, disp, _atlas_url)
    sf_card = _ref_scanfold_card(_ref_rows, _SCANFOLD_BY_ACC, _features_url)
    _genome_children = [c for c in (map_card, vgv_card) if c]
    genome_section = (html.Div(id="ref-genome", style={"scrollMarginTop": "80px"},
                               children=_genome_children) if _genome_children else None)

    for _card in (ref_seq_card, genome_section, protein_card, rna_card,
                  struct_card, sf_card):
        if _card is not None:
            out.append(_card)
    if download_card or resources_card:
        out.append(dmc.Grid(gutter="md", children=[
            dmc.GridCol(span={"base": 12, "lg": 7},
                        children=[download_card] if download_card else []),
            dmc.GridCol(span={"base": 12, "lg": 5},
                        children=[resources_card]),
        ]))
    return out

_LAYOUT_DEFAULT_VIRUS = "Potato spindle tuber viroid"

# ── 维度探索入口（/explore/ 静态页的元数据）────────────────────────────────
# 全库探索按国家/宿主/分子类型/节段/症状/科属/媒介/传播/管控拆成独立页面；
# Explorer 首屏不再默认落在「一个病毒的多个模块」，而是这张维度导航。
_EXPLORE_INDEX = {}
try:
    with open(os.path.join(_PROFILE_BASE, "data", "site", "explore", "explore_index.json"),
              encoding="utf-8") as _efh:
        _EXPLORE_INDEX = json.load(_efh)
except Exception as _e:
    print("Explore index unavailable (run src/web/explore_hub/build_index.py):", _e)


def _explore_launch_cards():
    """Eleven dimension cards for the Explorer landing tab (static links)."""
    dims = _EXPLORE_INDEX.get("dimensions", {})
    totals = _EXPLORE_INDEX.get("totals", {})

    def _n(dim):
        return len((dims.get(dim) or {}).get("rows") or [])

    items = [
        ("taxonomy", "taxonomy", "📚", "Family / genus", "病毒科 / 属",
         ("%s families · %s genera" % (format(totals.get("families", 0), ","),
                                        format(totals.get("genera", 0), ",")))
         if totals else "ICTV taxonomy"),
        ("structure", "structure", "🧩", "Genome structure", "节段 / 非节段",
         ("%d classes" % _n("structure")) if _n("structure") else "segmented vs not"),
        ("genome", "genome", "🧬", "Molecular type", "分子类型",
         ("%d types" % _n("genome")) if _n("genome") else "dsDNA / ssRNA …"),
        ("time", "time", "⏳", "Time period", "时间段",
         ("%d years" % _n("time")) if _n("time") else "year · decade"),
        ("country", "countries", "🌍", "Country / region", "国家 / 地区",
         ("%d countries" % _n("country")) if _n("country") else "map + table"),
        ("host", "hosts", "🌱", "Host plant", "宿主植物",
         ("%d hosts" % _n("host")) if _n("host") else "host range"),
        ("symptom", "symptoms", "🍂", "Symptom", "症状",
         ("%d labels" % _n("symptom")) if _n("symptom") else "field symptoms"),
        ("vector", "vectors", "🐛", "Vector", "媒介",
         ("%d vectors" % _n("vector")) if _n("vector") else "arthropods / nematodes"),
        ("transmission", "transmission", "🔁", "Transmission mode", "传播方式",
         ("%d routes" % _n("transmission")) if _n("transmission") else "vector · seed · sap"),
        ("control", "control", "🛡️", "Control & regulation", "管控方式",
         ("%d strategies" % _n("control")) if _n("control") else "control · quarantine"),
        ("quarantine", "quarantine", "🚨", "Quarantine viruses", "检疫病毒",
         ("%d viruses" % _n("quarantine")) if _n("quarantine") else "quarantine · RNQP"),
    ]
    cards = [
        dmc.Anchor(
            href="/explore/%s/" % path, target="_blank", underline="never",
            style={"display": "block", "color": "inherit"},
            children=dmc.Card(
                withBorder=True, shadow="xs", p="md", radius="md",
                style={"height": "100%", "cursor": "pointer"},
                children=[
                    dmc.Text(icon + "  " + title, fw=700, size="sm"),
                    dmc.Text(zh, size="xs", c="dimmed"),
                    dmc.Text(count, size="xs", c="teal", mt="xs"),
                ],
            ),
        )
        for _dim, path, icon, title, zh, count in items
    ]
    return dmc.SimpleGrid(cols={"base": 1, "sm": 2, "md": 3}, spacing="sm", children=cards)


app.layout = dmc.MantineProvider(
    theme={
        "fontFamily": "Inter, sans-serif",
        "primaryColor": "blue",
    },

    children=dmc.AppShell(
        padding="md",
        children=[
            dcc.Location(id="url", refresh=False),
            # 全量筛选结果（不受 DataTable 截断影响），供各分析面板使用：
            #   filtered-virus-counts = [[物种, 记录数], ...]（按记录数降序）
            #   Trends 的物种×年×国聚合（旧 filtered-trends-agg store 已迁出：
            #   打开 Trends 页时按当前筛选现算，按签名缓存于 _TRENDS_AGG_CACHE）
            dcc.Store(id="filtered-virus-counts"),
            # 本次重算实际使用的筛选条件指纹：用于丢弃乱序到达的旧回调响应
            dcc.Store(id="filter-signature"),
            # 侧边栏收起状态（纯前端切换，页面内导航不丢；刷新回到展开）
            dcc.Store(id="sidebar-collapsed", data=False),
            # URL 同步落点（clientside 只写 history）
            dcc.Store(id="url-sync-store"),
            html.Div(id="profile-toc-dummy", style={"display": "none"}),

            # 数据版本徽章（右上）
            html.Div(
                dmc.Group(
                    justify="flex-end", gap="xs",
                    children=[
                        dmc.Badge(str(N_SPECIES) + " species", color="gray", variant="filled"),
                        dmc.Badge(str(len(df_global)) + " sequences", color="blue", variant="filled"),
                        dmc.Badge(DATA_VERSION.split(" | ")[0] if " | " in DATA_VERSION else DATA_VERSION, color="green", variant="light")
                    ]
                ),
                style={"padding": "2px 6px 8px 0"},
            ),

            # ── 侧边栏检索模式：左侧筛选栏（sticky，可收起）+ 右侧标签页内容 ──
            #    控件 id 全部不变，回调无感知；侧栏收起/展开走客户端回调，零服务端往返。
            dmc.AppShellMain(
                children=[
                    html.Div(
                        id="explorer-layout",
                        style={"display": "flex", "alignItems": "flex-start", "gap": "16px"},
                        children=[
                            # 收起后的窄条：保留展开按钮，避免侧栏收起后无法恢复
                            html.Div(
                                id="sidebar-rail",
                                style={"display": "none", "flexDirection": "column",
                                       "alignItems": "center", "gap": "10px",
                                       "padding": "10px 2px", "position": "sticky",
                                       "top": "54px", "flexShrink": "0"},
                                children=[
                                    dmc.Tooltip(
                                        label="Expand search & filters",
                                        children=dmc.ActionIcon(
                                            "❯", id="sidebar-expand-btn", variant="light",
                                            color="blue", radius="md", size="md"
                                        )
                                    ),
                                    dmc.Text("Filters", size="xs", c="dimmed",
                                             style={"writingMode": "vertical-rl", "letterSpacing": "2px"})
                                ]
                            ),
                            # Sidebar: Search & Filters（sticky；控件列表过长时栏内滚动）
                            html.Div(
                                id="sidebar-pane",
                                style={"width": "340px", "flexShrink": "0", "minWidth": "0"},
                                children=[
                                    dmc.Paper(
                                        id="search-filters-paper",
                                        withBorder=True, shadow="sm", p="md", radius="md",
                                        style={"position": "sticky", "top": "54px", "zIndex": 20,
                                               "maxHeight": "calc(100vh - 70px)", "overflowY": "auto"},
                                        children=[
                                            dmc.Group(
                                                justify="space-between", mb="xs", wrap="nowrap",
                                                children=[
                                                    dmc.Title("Search & Filters", order=4, style={"color": "#2c2e33"}),
                                                    dmc.Group(gap="xs", wrap="nowrap", children=[
                                                        dmc.Tooltip(
                                                            label="Reset all filters",
                                                            children=dmc.ActionIcon(
                                                                "↺", id="reset-btn", variant="default",
                                                                radius="md", size="md"
                                                            )
                                                        ),
                                                        dmc.Tooltip(
                                                            label="Collapse sidebar",
                                                            children=dmc.ActionIcon(
                                                                "❮", id="sidebar-collapse-btn", variant="default",
                                                                radius="md", size="md"
                                                            )
                                                        ),
                                                    ])
                                                ]
                                            ),
                                            dmc.Text("—", id="filter-status", size="xs", c="dimmed", mb="xs"),
                                            # 全局搜索：Enter/失焦提交检索（提交值经 global-q-committed Store 驱动重回调）；
                                            # 打字过程 debounce=350ms 防抖后实时供联想补全回调（global-q-suggest）。
                                            dcc.Input(
                                                id="global-q",
                                                type="search",
                                                debounce=350,
                                                placeholder="Search virus / host / country / accession… (Enter 或选下方联想词)",
                                                style={"width": "100%", "padding": "6px 10px",
                                                       "border": "1px solid #cfdae4", "borderRadius": "6px",
                                                       "fontSize": "13px", "fontFamily": "inherit",
                                                       "marginBottom": "8px"},
                                            ),
                                            # 启发式补全：打字停顿 350ms 后出现候选词（点击 = 以该词检索，走 ?q= 深链）
                                            html.Div(id="global-q-suggest",
                                                     style={"display": "flex", "flexWrap": "wrap", "gap": "4px",
                                                            "marginBottom": "8px", "alignItems": "center"}),
                                            dcc.Store(id="global-q-committed"),
                                            html.Div(
                                                id="active-filter-chips",
                                                style={"display": "flex", "flexWrap": "wrap",
                                                       "gap": "6px", "alignItems": "center",
                                                       "marginBottom": "10px"},
                                            ),
                                            dmc.MultiSelect(
                                                id="virus-filter",
                                                label="Target Virus Species",
                                                placeholder="Search species to add…",
                                                data=[{"value": "Potato spindle tuber viroid", "label": "Potato spindle tuber viroid (PSTVd)"}],  # noqa: 与 _LAYOUT_DEFAULT_VIRUS 一致
                                                value=[_LAYOUT_DEFAULT_VIRUS],
                                                searchable=True,
                                                clearSearchOnChange=False,
                                                clearable=True,
                                                nothingFoundMessage="No matching species",
                                                mb=4
                                            ),
                                            dmc.Tooltip(
                                                label="Clear the species filter and search all species",
                                                children=dmc.Button(
                                                    "All species", id="clear-species-btn",
                                                    variant="subtle", color="gray",
                                                    size="compact-xs", radius="md", mb="md"
                                                ),
                                            ),
                                            dmc.TextInput(
                                                id="batch-search",
                                                placeholder="Batch select: TOBRFV / Tomato brown…",
                                                size="xs", mb=4
                                            ),
                                            dmc.Button(
                                                "＋ Select all matching names",
                                                id="select-matches-btn",
                                                fullWidth=True, size="xs", variant="subtle",
                                                color="gray", mb="md"
                                            ),
                                            dmc.MultiSelect(
                                                id="host-filter",
                                                label="Filter by Host Species",
                                                placeholder="Search hosts to add…",
                                                data=HOST_FILTER_OPTIONS,
                                                searchable=True,
                                                clearSearchOnChange=False,
                                                clearable=True,
                                                nothingFoundMessage="No matching hosts",
                                                mb="md"
                                            ),
                                            dmc.MultiSelect(
                                                id="country-select",
                                                label="Filter by Country/Region",
                                                placeholder="Search regions to add…",
                                                data=DYNAMIC_COUNTRY_OPTIONS,
                                                value=None,
                                                searchable=True,
                                                clearSearchOnChange=False,
                                                clearable=True,
                                                nothingFoundMessage="No matching regions",
                                                mb="md"
                                            ),
                                            dmc.Text("Year Range", size="sm", style={"fontWeight": 600}, mb="xs"),
                                            html.Div(
                                                dcc.RangeSlider(
                                                    id="year-slider",
                                                    min=int(df_global['Year'].min()),
                                                    max=int(df_global['Year'].max()),
                                                    step=1,
                                                    value=[int(df_global['Year'].min()), int(df_global['Year'].max())],
                                                    marks=_build_year_marks(
                                                        int(df_global['Year'].min()),
                                                        int(df_global['Year'].max())
                                                    ),
                                                    allowCross=False,
                                                    updatemode="mouseup",
                                                    tooltip={"placement": "bottom", "always_visible": True}
                                                ),
                                                style={"padding": "0 26px 4px 10px", "marginTop": "4px", "marginBottom": "40px"}
                                            ),
                                            dmc.Text("Year Data Source", size="sm", style={"fontWeight": 600}, mb="xs"),
                                            dmc.SegmentedControl(
                                                id="year-source",
                                                value="auto",
                                                data=[
                                                    {"value": "auto", "label": "Auto"},
                                                    {"value": "collection", "label": "Collection"},
                                                    {"value": "release", "label": "Release"}
                                                ],
                                                fullWidth=True
                                            ),
                                            dmc.Text("Auto = collection year, fallback to release year", size="xs", c="dimmed", mt=4, mb="md"),
                                            dmc.Switch(
                                                id="filter-na",
                                                label="Exclude Records w/o Collection Date (NA)",
                                                checked=False,  # 2026-11-29: 默认关闭 —— 开启时 PSTVd 3,001→367 且与 KPI 数不一致
                                                mb="md"
                                            ),
                                            dmc.Divider(my="md"),
                                            dmc.Accordion(
                                                multiple=True,
                                                value=[],
                                                mb="md",
                                                children=[
                                                    dmc.AccordionItem(
                                                        value="advanced",
                                                        children=[
                                                            dmc.AccordionControl(
                                                                "More Filters (structure · family · completeness)",
                                                                style={"fontSize": "13px"}
                                                            ),
                                                            dmc.AccordionPanel(
                                                                children=[
                                                                    dmc.MultiSelect(
                                                                        id="category-filter",
                                                                        label="Genome Structure (Segmented / Non-Segmented)",
                                                                        placeholder="All Types",
                                                                        data=[{"value": "Segmented", "label": f"Segmented  (Segmented) ({int(df_global['Category_Type'].value_counts().get('Segmented', 0)):,})"},
                                                                              {"value": "NonSegmented", "label": f"Non‑Segmented  (Non-Segmented) ({int(df_global['Category_Type'].value_counts().get('NonSegmented', 0)):,})"}],
                                                                        value=["Segmented", "NonSegmented"],
                                                                        mb="md"
                                                                    ),
                                                                    dmc.Select(
                                                                        id="family-filter",
                                                                        label="Virus Family",
                                                                        placeholder="All Families (selectable)",
                                                                        data=sorted(
                                                                            [{"value": v, "label": f"{v} ({int(c):,})"}
                                                                             for v, c in df_global['Family'].value_counts().items() if v != 'Unknown'],
                                                                            key=lambda x: x['value']
                                                                        ),
                                                                        searchable=True,
                                                                        clearable=True,
                                                                        mb="md"
                                                                    ),
                                                                    dmc.MultiSelect(
                                                                        id="completeness-filter",
                                                                        label="Sequence Completeness",
                                                                        placeholder="All",
                                                                        data=[
                                                                            {"value": "complete", "label": f"Complete  (Complete) ({int(df_global['Completeness'].value_counts().get('complete', 0)):,})"},
                                                                            {"value": "partial", "label": f"Partial  (Partial) ({int(df_global['Completeness'].value_counts().get('partial', 0)):,})"}
                                                                        ],
                                                                        value=["complete", "partial"],
                                                                        mb="md"
                                                                    ),
                                                                ]
                                                            )
                                                        ]
                                                    )
                                                ]
                                            ),
                                            dmc.Button(
                                                "Apply Filters & Refresh",
                                                id="query-btn",
                                                fullWidth=True, variant="light", color="teal",
                                                leftSection="↻", mb="xs"
                                            ),
                                        ]
                                    ),
                                ]
                            ),
                            # ── 右侧主内容：标签页（占满剩余宽度）──
                            html.Div(
                                style={"flex": "1", "minWidth": "0"},
                                children=[
                        dmc.Paper(
                            withBorder=True, shadow="sm", p="md", radius="md",
                            children=[
                            # 维度探索入口：Explorer 保留「检索 + 单病毒下钻」，但全库
                            # 探索按国家/宿主/分子类型/节段/症状/科属/媒介/传播/管控
                            # 拆成独立页面，单病毒详情交给 /viruspage/ 与 /taxa/。
                            dmc.Alert(
                                dmc.Group(
                                    justify="space-between", align="center",
                                    style={"flexWrap": "wrap", "rowGap": "6px"},
                                    children=[
                                        dmc.Text(
                                            "Browse by dimension instead of by virus: country · time period · "
                                            "host · molecular type · genome structure · symptom · family/genus · "
                                            "vector · transmission · control.",
                                            size="sm"),
                                        dmc.Anchor("Open Explore hub →", href="/explore/",
                                                   target="_blank", size="sm", fw=700),
                                    ],
                                ),
                                color="teal", variant="light", mb="sm",
                            ),
                            # 多物种检索提示条：Variation / Primers 是单物种视图，
                            # 这里明确指向 Compare 对照表，避免用户以为面板坏了。
                            html.Div(id="multi-virus-banner"),
                            dmc.Tabs(
                                        id="main-tabs",
                                        value="explore",
                                        # 横排标签用短名以适配右侧内容列宽度（<1280 屏会换行，
                                        # 完整语义保留在各面板标题里）。
                                        keepMounted=True,
                                        children=[
                                            dmc.TabsList(
                                                mb="md",
                                                children=[
                                                    # 标签用短名，完整语义保留在各面板标题里
                                                    # 默认落在「维度探索」而不是某个病毒的模块；
                                                    # 单病毒内容由 Ref virus / Data / … 下钻或跳 /viruspage/。
                                                    dmc.TabsTab("Explore", value="explore", leftSection="🧭"),
                                                    dmc.TabsTab("Ref virus", value="profile", leftSection="🦠"),
                                                    dmc.TabsTab("Compare", value="compare", leftSection="⚖️"),
                                                    dmc.TabsTab("Data", value="table", leftSection="📋"),
                                                    dmc.TabsTab("Trends", value="trends", leftSection="📊"),
                                                    dmc.TabsTab("Variation", value="mutation", leftSection="🧬"),
                                                    dmc.TabsTab("Primers", value="primers", leftSection="🧪"),
                                                    dmc.TabsTab("Hosts", value="host", leftSection="🌿"),
                                                    dmc.TabsTab("Vectors", value="vector", leftSection="🐛")
                                                ]
                                            ),

                                            # ── 维度探索首屏 ──────────────────────────────
                                            # 读 /explore/ 的同一份索引，保证 Explorer 里的
                                            # 数字与静态维度页一致；索引缺失时只显示入口不发假数。
                                            dmc.TabsPanel(
                                                value="explore",
                                                id="explore-panel",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between", align="center",
                                                        mb="xs", style={"flexWrap": "wrap", "rowGap": "6px"},
                                                        children=[
                                                            dmc.Title("Explore by dimension", order=3),
                                                            dmc.Badge("Start here", color="teal",
                                                                      variant="light", size="sm"),
                                                        ],
                                                    ),
                                                    dmc.Text(
                                                        "Start from a dimension — country, time period, host, "
                                                        "molecular type, genome structure, symptom, family/genus, "
                                                        "vector, transmission or control — instead of from one virus. "
                                                        "Each page aggregates the whole database and links back "
                                                        "to the viruses behind every number. Single-virus dossiers "
                                                        "live in /viruspage/; taxonomy pages live in /taxa/.",
                                                        size="sm", c="dimmed", mb="md"),
                                                    _explore_launch_cards(),
                                                    dmc.Divider(my="lg"),
                                                    dmc.Text(
                                                        "Advanced multi-virus query and per-virus drill-down "
                                                        "(Ref virus / Data / Trends / Variation / Primers / Hosts / "
                                                        "Vectors) remain in the tabs to the right of Explore.",
                                                        size="xs", c="dimmed"),
                                                ],
                                            ),

                                            # Spatiotemporal Trends Panel
                                            dmc.TabsPanel(
                                                value="trends",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between",
                                                        mb="md",
                                                        children=[
                                                            dmc.Title("Spatiotemporal & Geographic Distribution", order=3),
                                                            dmc.Badge("Stacked + Map", color="gray")
                                                        ]
                                                    ),
                                                    dmc.MultiSelect(
                                                        id="trends-virus-select",
                                                        label="Display Virus Species (charts show only the selected; defaults to the most abundant)",
                                                        placeholder="All filtered species (pick one or more to narrow the charts)",
                                                        data=[],
                                                        value=[],
                                                        searchable=True,
                                                        clearable=True,
                                                        mb="md",
                                                        style={"maxWidth": 820}
                                                    ),
                                                    dcc.Loading(
                                                        type="cube", color="#12b886",
                                                        children=[
                                                            # 统计卡置顶：先给总量/物种数/最丰富病毒/主要贡献国
                                                            dmc.Grid(
                                                                gutter="md",
                                                                children=[
                                                                    dmc.GridCol(
                                                                        span=3,
                                                                        children=dmc.Card(
                                                                            withBorder=True,
                                                                            shadow="xs",
                                                                            p="sm",
                                                                            radius="md",
                                                                            children=[
                                                                                dmc.Text("Filtered Sequences (Accessions)", size="xs", c="dimmed"),
                                                                                dmc.Title(id="stat-total-seqs", order=3, c="teal")
                                                                            ]
                                                                        )
                                                                    ),
                                                                    dmc.GridCol(
                                                                        span=3,
                                                                        children=dmc.Card(
                                                                            withBorder=True,
                                                                            shadow="xs",
                                                                            p="sm",
                                                                            radius="md",
                                                                            children=[
                                                                                dmc.Text("Unique Species", size="xs", c="dimmed"),
                                                                                dmc.Title(id="stat-n-species", order=3, c="green")
                                                                            ]
                                                                        )
                                                                    ),
                                                                    dmc.GridCol(
                                                                        span=3,
                                                                        children=dmc.Card(
                                                                            withBorder=True,
                                                                            shadow="xs",
                                                                            p="sm",
                                                                            radius="md",
                                                                            children=[
                                                                                dmc.Text("Most Abundant Virus", size="xs", c="dimmed"),
                                                                                dmc.Title(id="stat-common-virus", order=4, c="indigo", style={"whiteSpace": "nowrap", "overflow": "hidden", "textOverflow": "ellipsis"})
                                                                            ]
                                                                        )
                                                                    ),
                                                                    dmc.GridCol(
                                                                        span=3,
                                                                        children=dmc.Card(
                                                                            withBorder=True,
                                                                            shadow="xs",
                                                                            p="sm",
                                                                            radius="md",
                                                                            children=[
                                                                                dmc.Text("Top Contributing Region", size="xs", c="dimmed"),
                                                                                dmc.Title(id="stat-top-country", order=3, c="orange")
                                                                            ]
                                                                        )
                                                                    )
                                                                ]
                                                            ),
                                                            dmc.Space(h="md"),
                                                            dmc.Grid(
                                                                gutter="md",
                                                                children=[
                                                                    # (1)(2) 并排：趋势线图 + 国家柱状图
                                                                    dmc.GridCol(span={"base": 12, "lg": 6}, children=[
                                                                        dmc.Title("(1) Temporal Distribution (Line Chart)", order=4, mb="xs"),
                                                                        dmc.Text("X=Year, Y=Sequence Count, Color=Virus Species; hover shows the countries behind each point", size="xs", c="dimmed", mb="xs"),
                                                                        dcc.Graph(responsive=True, id="chart-time-stacked", config={"responsive": True}, style={"height": "330px"}),
                                                                    ]),
                                                                    dmc.GridCol(span={"base": 12, "lg": 6}, children=[
                                                                        dmc.Title("(2) Geographic Distribution (Horizontal Bar Chart)", order=4, mb="xs"),
                                                                        dmc.Text("Y=Country (top 15 + Other, most → least), X=Sequence Count, stacked by collection period (darker = earlier); [Unlabeled] = missing geo info", size="xs", c="dimmed", mb="xs"),
                                                                        dcc.Graph(responsive=True, id="chart-country-stacked", config={"responsive": True}, style={"height": "330px"}),
                                                                    ]),
                                                                ]
                                                            ),
                                                            dmc.Space(h="md"),
                                                            # (3) 地图独占一行
                                                            dmc.Title("(3) Geographic Map (Background=Has Records | Bubble Color=Sequences)", order=4, mb="xs"),
                                                            dmc.Text("Background shading only marks countries with records. Bubbles are uniform size (won't cover neighbours); bubble color depth = sequence count — darker means more. [Unlabeled] records are not plotted.", size="xs", c="dimmed", mb="xs"),
                                                            dcc.Graph(responsive=True, id="geo-map", config={"responsive": True}, style={"height": "400px"}),
                                                            dmc.Space(h="md"),
                                                            dmc.Title("(4) Top 10 Countries (Record Count)", order=4, mb="xs"),
                                                            dmc.Text("Country totals below the map, ranked; bar colour uses the same Blues scale as the map bubbles (darker = more sequences).", size="xs", c="dimmed", mb="xs"),
                                                            dcc.Graph(responsive=True, id="geo-top10", config={"responsive": True}, style={"height": "330px"})
                                                        ]
                                                    )
                                                ]
                                            ),
                                            
                                            # Genome-Wide Alignment & Variation
                                            dmc.TabsPanel(
                                                value="mutation",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between",
                                                        mb="md",
                                                        children=[
                                                            dmc.Title("Alignment Matrix & Mutation Rate Curve", order=3),
                                                            dmc.Select(
                                                                id="mutation-virus-select",
                                                                label="Select Target Species for MSA",
                                                                data=[],
                                                                value="",
                                                                style={"width": 380}
                                                            )
                                                        ]
                                                    ),
                                                    # 多物种比对表：跨物种不能共用一套坐标，先把各物种的
                                                    # 序列数 / 完整度 / 长度摆在一起，再让用户挑一个开 MSA。
                                                    html.Div(id="variation-compare"),
                                                    dmc.Text(
                                                        "Based on real GenBank full-genome sequences. Global pairwise alignment maps multiple "
                                                        "sequences of the same species onto a reference coordinate system. "
                                                        "Base frequencies (A/T/G/C) and polymorphism rates are computed per site. "
                                                        "Drag to zoom, double-click to reset. Capped at 100 sequences for interactive performance.",
                                                        size="sm",
                                                        c="dimmed",
                                                        mb="lg"
                                                    ),
                                                    dcc.Loading(
                                                        type="cube", color="#12b886",
                                                        children=[
                                                            dmc.Title("Per-Site Base Abundance (A/T/G/C Heatmap)", order=5, mb="xs"),
                                                            dcc.Graph(responsive=True, id="alignment-heatmap", config={"responsive": True}, style={"height": "320px"}),
                                                            dmc.Space(h="md"),
                                                            dmc.Title("Nucleotide Mutation Rate & Top 10 Hotspot Legend", order=5, mb="xs"),
                                                            dcc.Graph(responsive=True, id="variation-line-chart", config={"responsive": True}, style={"height": "350px"}),
                                                        ]
                                                    ),
                                                    # 设计器放 Loading 外 + 自带小 spinner：
                                                    # 点击后只有下方一个点状动画，不会把两张图卷进全面板 loading
                                                    dmc.Divider(my="md"),
                                                    dmc.Group(
                                                        gap="sm", align="center", mb="xs",
                                                        children=[
                                                            dmc.Button(
                                                                "🧬 Auto-design primers (avoid hotspots)",
                                                                id="design-hotspot-btn",
                                                                size="sm", color="teal", variant="light",
                                                                leftSection="🧪"
                                                            ),
                                                            dmc.Text("PCR primers designed on the conserved consensus of the current MSA; Top-10 hotspots ±15 bp are masked (N) so no primer overlaps them.", size="xs", c="dimmed"),
                                                        ]
                                                    ),
                                                    dcc.Loading(
                                                        type="dot", color="#12b886",
                                                        children=html.Div(id="hotspot-primer-content")
                                                    ),
                                                    dmc.Paper(withBorder=True, p="md", radius="md", mb="md", children=[
                                                        dmc.Group(justify="space-between", align="center", mb="xs",
                                                                  style={"flexWrap": "wrap", "rowGap": "6px"}, children=[
                                                            dmc.Group(gap="xs", align="center", children=[
                                                                dmc.Title("VGV Multiple Alignment & Phylogenetic Tree", order=5),
                                                                dmc.Badge("VGV", color="teal", variant="light", size="sm"),
                                                            ]),
                                                            dmc.Anchor("open full viewer ↗", id="variation-vgv-open",
                                                                       href="#", target="_blank", size="sm", c="blue"),
                                                        ]),
                                                        dmc.Text("Conservation / diversity tracks and phylogenetic tree rendered by the embedded VGV multi-alignment module, "
                                                                 "built from the current species' GenBank sequences (MAFFT + FastTree). Loading may take a few seconds for 30 sequences.",
                                                                 size="xs", c="dimmed", mb="xs"),
                                                        html.Iframe(id="variation-vgv-frame", title="VGV multiple alignment and tree",
                                                                    style={"width": "100%", "height": "900px",
                                                                           "border": "1px solid #e3e8ee",
                                                                           "borderRadius": "8px", "background": "#fff"}),
                                                    ]),
                                                ]
                                            ),

                                            # Data Browser
                                            dmc.TabsPanel(
                                                value="table",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between",
                                                        mb="md",
                                                        children=[
                                                            dmc.Title("SeqIO Processed Dataset Archive", order=3),
                                                            dmc.Tooltip(
                                                                label="精简：CSV 核心列 / FASTA 简洁头（>accession）。全量：CSV 全部列 / FASTA 原始完整头。两种模式都导出当前筛选的全部记录（超过上限时截断并提示）",
                                                                withArrow=True,
                                                                multiline=True,
                                                                children=dmc.SegmentedControl(
                                                                    id="export-mode",
                                                                    value="slim",
                                                                    size="xs",
                                                                    data=[
                                                                        {"value": "slim", "label": "精简"},
                                                                        {"value": "full", "label": "全量"},
                                                                    ],
                                                                ),
                                                            ),
                                                            dmc.Button("Export CSV (Metadata)", id="export-btn", size="xs", color="teal", variant="light"),
                                                            dmc.Button("Export FASTA (Sequences)", id="export-fasta-btn", size="xs", color="green", variant="light"),
                                                            # 导出截断提示位（审计 P1 CSV 静默截断）：由 export_table_csv 回调填充
                                                            html.Div(id="export-note", style={"fontSize": "12px", "color": "#e8590c", "maxWidth": "460px", "textAlign": "right"})
                                                        ]
                                                    ),
                                                    dcc.Download(id="download-dataframe-csv"),
                                                    dcc.Download(id="download-fasta"),
                                                    dash_table.DataTable(
                                                        id='records-table',
                                                        columns=[
                                                            {"name": "Accession", "id": "Accession_md", "presentation": "markdown"},
                                                            {"name": "Species", "id": "Organism"},
                                                            {"name": "Family", "id": "Family"},
                                                            {"name": "Segment", "id": "Segment"},
                                                            {"name": "Segment (std)", "id": "Segment_std"},
                                                            {"name": "Molecule", "id": "Molecule_type"},
                                                            {"name": "Length", "id": "FullSequenceLength"},
                                                            {"name": "Completeness", "id": "Completeness"},
                                                            {"name": "Country", "id": "Country"},
                                                            {"name": "Geo_Location", "id": "Geo_Location"},
                                                            {"name": "Host", "id": "Host_Name"},
                                                            {"name": "Isolation Source", "id": "Isolation_Source"},
                                                            {"name": "Collection Date", "id": "Collection_Date"},
                                                            {"name": "Release Date", "id": "Release_Date"},
                                                            {"name": "Year", "id": "Year"},
                                                            {"name": "Definition", "id": "Definition"}
                                                        ],
                                                        data=[],
                                                        page_size=12,
                                                        # 允许点表头排序、按列过滤 —— 5000 行已在前端，
                                                        # 这两个动作完全在浏览器内完成，不再打服务器。
                                                        sort_action="native",
                                                        filter_action="native",
                                                        style_table={'overflowX': 'auto'},
                                                        style_cell={
                                                            'fontFamily': 'Inter, sans-serif',
                                                            'fontSize': '13px',
                                                            'textAlign': 'left',
                                                            'padding': '10px'
                                                        },
                                                        style_header={
                                                            'backgroundColor': '#f1f3f5',
                                                            'fontWeight': 'bold',
                                                            'borderBottom': '2px solid #dee2e6'
                                                        },
                                                        style_cell_conditional=[
                                                            # Definition/Isolation_Source 内容长，窄列下折行会把行高
                                                            # 撑到 200px+（实测 16 列挤压时 Definition 被压到 93px、
                                                            # 75 字符标题折 10 行）。改单行省略号截断，行高恒定。
                                                            {'if': {'column_id': 'Definition'}, 'maxWidth': '340px', 'whiteSpace': 'nowrap', 'overflow': 'hidden', 'textOverflow': 'ellipsis'},
                                                            {'if': {'column_id': 'Geo_Location'}, 'minWidth': '150px'},
                                                            {'if': {'column_id': 'Isolation_Source'}, 'maxWidth': '160px', 'whiteSpace': 'nowrap', 'overflow': 'hidden', 'textOverflow': 'ellipsis'},
                                                            {'if': {'column_id': 'Accession_md'}, 'whiteSpace': 'nowrap'},
                                                        ]
                                                    )
                                                ]
                                            ),
                                            
                                            # Primer Database
                                            dmc.TabsPanel(
                                                value="primers",
                                                id="primers-panel",
                                                children=[
                                                    dmc.Title("Virus Primer Design Results", order=3, mb="md"),
                                                    dmc.Text(
                                                        "Primers designed from the reference set. The table below follows the left-hand "
                                                        "filter and ranks species by curated primer coverage; pick one species for its full pair table.",
                                                        size="sm", c="dimmed", mb="md"
                                                    ),
                                                    # 多物种引物覆盖表：逐物种单选用一个 Select 时，其余物种
                                                    # 的引物数量完全不可见；这里先把覆盖度摆出来再下钻。
                                                    html.Div(id="primers-summary"),
                                                    # 原先这个面板没有自己的选择器，靠 Genome-Wide Variation
                                                    # 的 mutation-virus-select 驱动 —— 用户在 Primer Tab 上
                                                    # 根本看不到那个控件。改为独立选择器，由筛选联动同步。
                                                    dmc.Select(
                                                        id="primers-virus-select",
                                                        label="Virus species (pick one for the full pair table)",
                                                        placeholder="Pick a species — coverage summary above",
                                                        data=[], value=None,
                                                        searchable=True, clearable=True, mb="md",
                                                        style={"maxWidth": 620}
                                                    ),
                                                    html.Div(id="primers-content", children=[
                                                        dmc.Text("Loading primer data...", size="sm", c="dimmed")
                                                    ])
                                                ]
                                            ),

                                            # Relations & Evidence（2026-11-17: 原 Hosts + Vectors 两 tab 合并
                                            # 为单 tab —— 病毒/媒介/传播方式/宿主/文献一条线看完）
                                            dmc.TabsPanel(
                                                value="host",
                                                id="host-panel",
                                                children=[
                                                    dmc.Title("Virus Host Range Analysis", order=3, mb="md"),
                                                    dmc.MultiSelect(
                                                        id="host-virus-select",
                                                        label="Display Virus Species (defaults to the most abundant; pick one or more)",
                                                        placeholder="All filtered species",
                                                        data=[], value=[],
                                                        searchable=True, clearable=True, mb="md",
                                                        style={"maxWidth": 820}
                                                    ),
                                                    html.Div(id="host-content", children=[
                                                        dmc.Text("Loading host data...", size="sm", c="dimmed")
                                                    ])
                                                ]
                                            ),

                                            # Vector Transmission
                                            dmc.TabsPanel(
                                                value="vector",
                                                id="vector-panel",
                                                children=[
                                                    dmc.Title("Vector Transmission Analysis", order=3, mb="xs"),
                                                    dmc.Text(
                                                        "Experimentally validated virus×vector×host relationships (VH) plus WUR literature supplement. Follows left-side filters.",
                                                        size="sm", c="dimmed", mb="md"
                                                    ),
                                                    dmc.MultiSelect(
                                                        id="vector-virus-select",
                                                        label="Display Virus Species (defaults to the most abundant; pick one or more)",
                                                        placeholder="All filtered species",
                                                        data=[], value=[],
                                                        searchable=True, clearable=True, mb="md",
                                                        style={"maxWidth": 820}
                                                    ),
                                                    html.Div(id="vector-content", children=[
                                                        dmc.Text("Loading vector data...", size="sm", c="dimmed")
                                                    ])
                                                ]
                                            ),

                                            # AI Summary（独立面板，前置于 Profile；引用知识库 RAG，按需生成）
                                            dmc.TabsPanel(
                                                value="ai",
                                                id="ai-panel",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between", align="center", gap="xs",
                                                        mb="xs", style={"flexWrap": "wrap", "rowGap": "6px"},
                                                        children=[
                                                            dmc.Group(gap="xs", align="center", children=[
                                                                dmc.Title("AI Summary", order=3),
                                                                dmc.Badge("Knowledge base", color="blue", variant="light", size="sm"),
                                                                dmc.Badge("cited", color="teal", variant="light", size="sm"),
                                                                dmc.Badge("on demand", color="gray", variant="light", size="sm"),
                                                            ]),
                                                            dmc.Group(gap="xs", align="center", children=[
                                                                dmc.Select(
                                                                    id="ai-summary-lang",
                                                                    data=[{"value": "zh", "label": "中文"},
                                                                          {"value": "en", "label": "English"}],
                                                                    value="zh", size="xs", style={"width": "92px"},
                                                                ),
                                                                dmc.Switch(id="ai-summary-refresh", label="Regenerate", size="xs"),
                                                                dmc.Button("Generate summary", id="ai-summary-btn",
                                                                           size="xs", color="blue", variant="filled"),
                                                                dmc.Button("Copy", id="ai-copy-btn",
                                                                           size="xs", color="gray", variant="light"),
                                                                dmc.Button("Download .md", id="ai-dl-btn",
                                                                           size="xs", color="gray", variant="light"),
                                                                dcc.Download(id="ai-summary-dl"),
                                                                html.Span(id="ai-copy-status", style={"fontSize": "12px", "color": "#2f9e44"}),
                                                            ]),
                                                        ],
                                                    ),
                                                    dmc.Text(
                                                        "Runs a cited knowledge-base query for the selected virus "
                                                        "(overview, taxonomy, genome, hosts, symptoms, transmission, "
                                                        "epidemiology, detection, management). Independent of the Profile tab; "
                                                        "deep-link with ?ai=<species>. Summaries are cached — reopening the tab "
                                                        "reuses them instantly, and Regenerate forces a fresh query.",
                                                        size="xs", c="dimmed", mb="xs",
                                                    ),
                                                    dmc.Select(
                                                        id="ai-virus-select",
                                                        label="Virus species",
                                                        placeholder="Search species name...",
                                                        data=[], value=None,
                                                        searchable=True, clearable=False,
                                                        style={"maxWidth": 620}, mb="md",
                                                    ),
                                                    html.Div(id="ai-quick-links"),
                                                    dmc.Group(gap="xs", mt="xs", mb="md",
                                                              style={"flexWrap": "wrap", "rowGap": "4px"}, children=[
                                                        dmc.Text("Jump to：", size="xs", c="dimmed"),
                                                        dmc.Button("Profile", id="jump-ai-profile", size="compact-xs",
                                                                   variant="light", color="blue", radius="xl"),
                                                        dmc.Button("Data", id="jump-ai-table", size="compact-xs",
                                                                   variant="light", color="cyan", radius="xl"),
                                                        dmc.Button("Trends", id="jump-ai-trends", size="compact-xs",
                                                                   variant="light", color="teal", radius="xl"),
                                                        dmc.Button("Variation", id="jump-ai-mutation", size="compact-xs",
                                                                   variant="light", color="grape", radius="xl"),
                                                        dmc.Button("Primers", id="jump-ai-primers", size="compact-xs",
                                                                   variant="light", color="green", radius="xl"),
                                                                                                        dmc.Button("Hosts", id="jump-ai-hosts", size="compact-xs",
                                                                   variant="light", color="lime", radius="xl"),
                                                        dmc.Button("Vectors", id="jump-ai-vectors", size="compact-xs",
                                                                   variant="light", color="lime", radius="xl"),
                                                        dmc.Anchor("Symptoms ↗", id="jump-ai-symptoms",
                                                                   href="/photos/", target="_blank", size="xs",
                                                                   variant="light", c="pink",
                                                                   style={"border": "1px solid #ffdeeb",
                                                                          "borderRadius": "999px",
                                                                          "padding": "2px 10px",
                                                                          "background": "#fff0f6"}),
                                                    ]),
                                                    dcc.Loading(
                                                        type="dot", color="#1f6fa9",
                                                        children=html.Div(
                                                            id="ai-summary-content",
                                                            children=[dmc.Text(
                                                                "Select a virus, then click Generate summary. Opening this tab "
                                                                "again reuses the cached summary instantly.",
                                                                size="sm", c="dimmed")],
                                                        ),
                                                    ),
                                                ]
                                            ),

                                            # Virus Profile
                                            dmc.TabsPanel(
                                                value="profile",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between", align="center",
                                                        mb="xs", style={"flexWrap": "wrap", "rowGap": "6px"},
                                                        children=[
                                                            dmc.Group(gap="xs", align="center", children=[
                                                                dmc.Title("Ref virus", order=3),
                                                                dmc.Badge("Reference DB", color="teal", variant="filled", size="sm"),
                                                            ]),
                                                            dmc.Anchor(
                                                                "Open full profile · 病毒全档 ↗",
                                                                id="profile-open-full",
                                                                href="/viruspage/",
                                                                target="_blank",
                                                                size="sm",
                                                                c="blue",
                                                            ),
                                                        ],
                                                    ),
                                                    dmc.Text("Reference DB record for this virus: reference sequences, genome map & annotation, CDS/PEP, RNA secondary structure, protein structures and ScanFold summary. Full GenBank records, filters and exports are in the Data tab; the complete cited dossier is in the full profile.",
                                                             size="sm", c="dimmed", mb="md"),
                                                    html.Div(id="ai-redirect-dummy", style={"display": "none"}),
                                                    dmc.MultiSelect(
                                                        id="profile-select",
                                                        label="Display reference virus (defaults to the most abundant; add more to compare reference genomes)",
                                                        placeholder="Search species name...",
                                                        data=[],
                                                        value=[],
                                                        searchable=True, clearable=True, mb="md",
                                                        style={"maxWidth": 620}
                                                    ),
                                                    html.Div(id="profile-content", children=[
                                                        dmc.Text("Please select a virus species above.", size="sm", c="dimmed")
                                                    ])
                                                ]
                                            ),

                                            # ── Multi-virus comparison（differential 式结果对照）──
                                            # 左侧选中多个物种时，逐个 Tab 各看一个物种会丢失整体；
                                            # 这里把每个物种的序列量、年份/国家覆盖、宿主、媒介、
                                            # 引物、MSA 可用性并排，并提供单物种深链下钻。
                                            dmc.TabsPanel(
                                                value="compare",
                                                id="compare-panel",
                                                children=[
                                                    dmc.Group(
                                                        justify="space-between", align="center",
                                                        mb="xs", style={"flexWrap": "wrap", "rowGap": "6px"},
                                                        children=[
                                                            dmc.Title("Multi-virus comparison", order=3),
                                                            dmc.Badge("Differential-style result view", color="teal",
                                                                      variant="light", size="sm"),
                                                        ],
                                                    ),
                                                    dmc.Text(
                                                        "One row per virus in the current filter (alias spellings are merged). "
                                                        "Records, years, countries and completeness come from the filtered GenBank dataset; "
                                                        "hosts from virus_host_range.tsv; vectors from virus_vector_merged.json; primers from "
                                                        "primer_reference.tsv. Variation (MSA) is per species — open a row's MSA link to "
                                                        "analyze that species; cross-species alignment to one reference is not attempted.",
                                                        size="sm", c="dimmed", mb="md",
                                                    ),
                                                    dcc.Loading(
                                                        type="cube", color="#12b886",
                                                        children=html.Div(id="compare-content", children=[
                                                            dmc.Text("Open this tab to build the comparison table…",
                                                                     size="sm", c="dimmed"),
                                                        ]),
                                                    ),
                                                ]
                                            )
                                        ]
                                    )
                                ]
                            )
                        ]
                    )
                    ]
                )
            ]
        )
        ]
    )
)

# -----------------------------------------------------------------------------
# 3. Web Callback Management
# -----------------------------------------------------------------------------

def _safe_int(value, default):
    """安全整数解析（审计 P2，2026-10-03）：URL 参数/界面文案可被任意篡改（非数字/空串/NaN/inf/小数/
    千分位逗号），非法值一律回退 default，避免 int() 抛 ValueError/OverflowError 导致回调 500。"""
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError, OverflowError):
        return default


@callback(
    [Output("virus-filter", "value"),
     Output("host-filter", "value"),
     Output("country-select", "value"),
     Output("category-filter", "value"),
     Output("family-filter", "value"),
     Output("completeness-filter", "value"),
     Output("year-slider", "value"),
     Output("year-source", "value"),
     Output("filter-na", "checked"),
     Output("global-q", "value"),
     Output("global-q-committed", "data")],
    Input("url", "search")
)
def parse_url_params(search):
    """URL 深链 → 筛选控件（检索条件唯一来源是 URL，结果页可分享/收藏/刷新不丢）。

    支持：?virus=a||b（多物种用 || 分隔）/ ?ai= / ?profile=（历史深链，NCBI/ICTV/缩写
    自动解析为库内原值）/ ?host= / ?country= / ?category= / ?family= /
    ?completeness= / ?year_min= / ?year_max= / ?year_source= / ?na=0 / ?q=（全局搜索）
    无参数（检索页）→ 全部 no_update：不动当前筛选，保留「修改检索条件」的已填条件。"""
    from urllib.parse import parse_qs, unquote as _unq
    if not search:
        return tuple(no_update for _ in range(11))
    params = parse_qs(search.lstrip("?"))
    show_results = _url_shows_results(search)
    # 物种：?virus= 优先，其次 ?ai= / ?profile=（历史深链）；结果页无物种参数 = 全部物种
    virus_p = params.get("virus", [""])[0]
    ai_p = params.get("ai", [""])[0] or params.get("profile", [""])[0]
    if virus_p:
        sel = [_resolve_organism(v) for v in virus_p.split("||") if v.strip()]
    elif ai_p:
        sel = [_resolve_organism(_unq(ai_p))]
    elif show_results:
        sel = []
    else:
        sel = no_update
    host = params.get("host", [None])[0] or None
    country = params.get("country", [""])[0]
    country_vals = [c.strip() for c in country.split(",") if c.strip()] if country else []
    category = params.get("category", [""])[0]
    cat_vals = [c.strip() for c in category.split(",") if c.strip()] if category else ["Segmented", "NonSegmented"]
    family = params.get("family", [""])[0]
    fam = family.strip() or None  # 科已改单选（Select），值为字符串或 None
    comp_p = params.get("completeness", [""])[0]
    comp_vals = [c.strip() for c in comp_p.split(",") if c.strip()] if comp_p else ["complete", "partial"]
    ymin = _safe_int(params.get("year_min", [None])[0], _YEAR_LO)
    ymax = _safe_int(params.get("year_max", [None])[0], _YEAR_HI)
    # 越界/倒序一律夹回数据实际范围，避免 RangeSlider 收到非法区间
    ymin, ymax = max(_YEAR_LO, min(ymin, _YEAR_HI)), max(_YEAR_LO, min(ymax, _YEAR_HI))
    if ymin > ymax:
        ymin, ymax = ymax, ymin
    ys_p = params.get("year_source", [""])[0]
    year_src = ys_p if ys_p in ("auto", "collection", "release") else "auto"
    na_p = params.get("na", [""])[0]
    filter_na = na_p not in ("0", "false")
    q_val = (params.get("q", [""])[0] or "").strip()
    return (sel, host, country_vals or None, cat_vals, fam, comp_vals,
            [ymin, ymax], year_src, filter_na, q_val,
            q_val)  # global-q-committed Store：深链 ?q= 直接驱动重回调

# ── URL 深链 → 筛选控件 ─────────────────────────────────────────────────────
#   ?virus=a||b / ?ai= / ?profile= / ?tab=ai / ?view=results（历史检索页深链）
#   等参数均由 parse_url_params 写回筛选控件；深链仍可分享/收藏/刷新不丢。

from urllib.parse import parse_qs, unquote as _unq


def _url_shows_results(search):
    params = parse_qs((search or "").lstrip("?"))
    if params.get("view", [""])[0] == "results":
        return True
    return bool(params.get("ai", [""])[0]
                or params.get("profile", [""])[0]
                or params.get("tab", [""])[0] == "ai")


# ?tab= 深链：值 = 上方 dmc.TabsTab 的 value；兼容常见别名与大小写。
_TAB_VALUES = ("explore", "profile", "compare", "table", "trends", "mutation",
               "primers", "host", "vector")
_TAB_ALIASES = {
    "explore": "explore", "dimensions": "explore", "hub": "explore",
    "profile": "profile", "quickview": "profile", "quick-view": "profile",
    "ref": "profile", "refvirus": "profile", "ref-virus": "profile",
    "ai": "profile",
    # 多物种检索 → 对照表（differential 式结果视图）
    "compare": "compare", "comparison": "compare", "multi": "compare",
    "multi-virus": "compare", "multivirus": "compare",
    "table": "table", "data": "table", "records": "table",
    "trends": "trends", "trend": "trends", "spatiotemporal": "trends",
    "mutation": "mutation", "mutations": "mutation", "variation": "mutation",
    "variants": "mutation",
    "primers": "primers", "primer": "primers",
    "host": "host", "hosts": "host",
    "vector": "vector", "vectors": "vector",
    # Protein Structure 标签页已移除；旧深链回到 Quick view 的蛋白表。
    "structure": "profile", "protein": "profile",
    "protein-structure": "profile", "protein_structure": "profile",
}


@app.callback(Output("main-tabs", "value"), Input("url", "search"))
def route_tab_param(search):
    """?tab=trends|mutation|... → 打开对应主标签；未知值保持默认 Quick view。

    无 ?tab= 时返回 no_update，避免劫持用户在页面内的标签切换。
    """
    params = parse_qs((search or "").lstrip("?"))
    raw = (params.get("tab", [""])[0] or "").strip().lower()
    if not raw:
        return no_update
    val = _TAB_ALIASES.get(raw, raw)
    if val not in _TAB_VALUES:
        return no_update
    return val


def _resolve_organism(name):
    """URL 携带的物种名（NCBI / ICTV / 缩写）→ 库内 Organism 原值。
    解析失败原样返回（_apply_filters 的 _expand_organisms 仍会按别名召回数据）。"""
    name = (name or "").strip()
    if not name:
        return name
    norm = _VIRUS_NAMES.norm if _VIRUS_NAMES is not None else (lambda s: str(s).strip().lower())
    hit = _org_by_norm().get(norm(name))
    if hit:
        return hit
    if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
        idx = _VIRUS_NAMES.names
        try:
            ids = set(idx.ids(name) or idx.resolve(name)[0])
        except Exception:
            ids = set()
        rev = _build_alias_reverse()
        for i in ids:
            if 0 <= i < len(idx.canon):
                hit = _org_by_norm().get(norm(idx.canon[i]))
                if hit:
                    return hit
    return name


# 物种候选列表按 (科, 结构) 组合缓存：同一组合只做一次 value_counts + 全量 label 构建
# （6.5k 物种 × label ≈ 0.5-1s/次，首载必跑一次，改科后每次也都要重跑）。
_VIRUS_OPTIONS_CACHE = OrderedDict()
_VIRUS_OPTIONS_CACHE_MAX = 8


@callback(
    [Output("virus-filter", "data"),
     Output("virus-filter", "value", allow_duplicate=True)],
    [Input("family-filter", "value"),
     Input("category-filter", "value")],
    [State("virus-filter", "value")],
    # value 输出转 allow_duplicate：URL 深链解析（parse_url_params）是 virus-filter.value
    # 的唯一持有者；本回调只在收窄（选科/单结构）时改写 value。
    prevent_initial_call="initial_duplicate",
)
def update_virus_options(selected_families, selected_categories, current_viruses):
    fams = [selected_families] if isinstance(selected_families, str) else (selected_families or [])
    # 「未收窄」= 没选科、且结构两类都选。此时物种候选就是全集，
    # 不需要改写 value —— 一旦改写就会和「重置筛选」同时写 virus-filter.value，
    # 两者竞争导致重置后物种可能又被打回原值。
    narrowed = bool(fams) or (bool(selected_categories) and len(selected_categories) < 2)

    key = (tuple(fams), tuple(sorted(selected_categories or [])))
    options = _VIRUS_OPTIONS_CACHE.get(key)
    if options is None:
        df = df_global
        if 'Category_Type' in df.columns and selected_categories:
            df = df[df['Category_Type'].isin(selected_categories)]
        if 'Family' in df.columns and fams:
            df = df[df['Family'].isin(fams)]
        counts = df['Organism'].value_counts()
        virus_list = sorted(counts.index)
        options = [{"value": v, "label": _virus_label(v, counts[v])} for v in virus_list]
        _VIRUS_OPTIONS_CACHE[key] = options
        while len(_VIRUS_OPTIONS_CACHE) > _VIRUS_OPTIONS_CACHE_MAX:
            _VIRUS_OPTIONS_CACHE.pop(next(iter(_VIRUS_OPTIONS_CACHE))) if False else _VIRUS_OPTIONS_CACHE.pop(next(iter(_VIRUS_OPTIONS_CACHE)))

    if not narrowed:
        return options, no_update

    # 换科时优先保留仍在新候选里的已选物种（不粗暴重置成 PSTVd）
    virus_set = {o["value"] for o in options}
    keep = [v for v in (current_viruses or []) if v in virus_set]
    if keep:
        return options, keep
    # 新科里没有原物种 → 回落到 PSTVd（不存在则留空）
    default_val = ["Potato spindle tuber viroid"] if "Potato spindle tuber viroid" in virus_set else []
    return options, default_val


@callback(
    Output("virus-filter", "value", allow_duplicate=True),
    Input("select-matches-btn", "n_clicks"),
    Input("batch-search", "n_submit"),
    [State("batch-search", "value"),
     State("virus-filter", "value"),
     State("family-filter", "value"),
     State("category-filter", "value")],
    prevent_initial_call=True,
)
def select_all_matching_names(n, _ns, search_text, current, families, categories):
    """把当前搜索词命中的物种一次全选（含 NCBI/ICTV 别名、缩写、isolate 变体）。

    搜索词为空时：把已选物种的别名组全选（等价于按别名扩展）；
    两者都为空则不动，避免误清空。
    命中上限 400，防止一次勾进上千个物种把后续每次重算拖爆。
    """
    if not n and not _ns:
        return no_update
    df = df_global
    fams = [families] if isinstance(families, str) else (families or [])
    if categories:
        df = df[df['Category_Type'].isin(categories)]
    if fams:
        df = df[df['Family'].isin(fams)]
    virus_set = set(df['Organism'].unique())

    q = (search_text or '').strip()
    if q:
        qn = q.lower()
        matched = {v for v in virus_set if qn in v.lower()}
        if _VIRUS_NAMES is not None and _VIRUS_NAMES.names.ready:
            idx = _VIRUS_NAMES.names
            kn = _VIRUS_NAMES.norm(q)
            for k, ids in idx.alias.items():
                if kn in k:
                    for i in ids:
                        if 0 <= i < len(idx.canon) and idx.canon[i] in virus_set:
                            matched.add(idx.canon[i])
    else:
        matched = _expand_organisms(current) or set()
        matched &= virus_set

    # 命中 canon 后再做一次别名扩展：缩写/学名命中的同一物种，其 isolate
    # 拼写与另一套命名的 Organism 记录一并勾上
    if matched:
        matched = (_expand_organisms(list(matched)) or set()) & virus_set

    if not q and not (current or []):
        return no_update
    merged = sorted((set(current or []) | matched))
    return merged[:400]


# ── 重置筛选 ────────────────────────────────────────────────────────────
# 筛选控件已改为即时生效，按钮不再需要「应用」；改为把全部筛选恢复默认值。
# 注意：这些 prop 都已被别的回调写过，必须 allow_duplicate + prevent_initial_call。
_YEAR_LO = int(df_global['Year'].min())
_YEAR_HI = int(df_global['Year'].max())


@callback(
    [Output("virus-filter", "value", allow_duplicate=True),
     Output("host-filter", "value", allow_duplicate=True),
     Output("country-select", "value", allow_duplicate=True),
     Output("category-filter", "value", allow_duplicate=True),
     Output("family-filter", "value", allow_duplicate=True),
     Output("completeness-filter", "value", allow_duplicate=True),
     Output("year-slider", "value", allow_duplicate=True),
     Output("year-source", "value", allow_duplicate=True),
     Output("filter-na", "checked", allow_duplicate=True),
     Output("global-q", "value", allow_duplicate=True),
     Output("global-q-committed", "data", allow_duplicate=True)],
    Input("reset-btn", "n_clicks"),
    prevent_initial_call=True,
)
def reset_filters(n_clicks):
    return (["Potato spindle tuber viroid"],   # Target Virus Species 的默认值
            None,                               # Host
            None,                               # Country：不筛选（全部国家）
            ["Segmented", "NonSegmented"],      # Genome structure
            None,                               # Family
            ["complete", "partial"],            # Completeness
            [_YEAR_LO, _YEAR_HI],               # Year range
            "auto",                             # Year source
            True,                               # Exclude NA collection date
            "",                                 # Global search
            "")                                 # global-q-committed Store 同步清空


# ── 顶栏状态行：物种数 · 记录数（复用 pipeline 已有输出，零额外重算）──
@callback(
    Output("filter-status", "children"),
    Input("stat-n-species", "children"),
    Input("stat-total-seqs", "children"),
    Input("virus-filter", "value"),
)
def _mirror_filter_status(n_species, n_records, viruses):
    if not n_species or not n_records:
        return "—"
    base = f"{n_species} species · {n_records} records"
    if str(n_species).strip() == "0" and viruses:
        return base + " — species filter active"
    return base


# ── 「All species」：清空物种筛选，配合全局搜索做全库检索 ──
@callback(
    Output("virus-filter", "value", allow_duplicate=True),
    Input("clear-species-btn", "n_clicks"),
    prevent_initial_call=True,
)
def _clear_species_filter(n_clicks):
    return [] if n_clicks else no_update


# ── 已选筛选 chips（展示用；清除请点 Reset）──
@callback(
    Output("active-filter-chips", "children"),
    Input("virus-filter", "value"),
    Input("host-filter", "value"),
    Input("country-select", "value"),
    Input("family-filter", "value"),
    Input("completeness-filter", "value"),
    Input("category-filter", "value"),
    Input("global-q-committed", "data"),
)
def _render_active_filter_chips(viruses, hosts, countries, family,
                                completeness, categories, q):
    chips = []

    def badge(text, color="blue"):
        return dmc.Badge(text, variant="light", color=color, radius="sm", size="sm")

    if q:
        chips.append(badge("q: " + q, "grape"))
    for v in (viruses or [])[:2]:
        chips.append(badge(v, "blue"))
    if len(viruses or []) > 2:
        chips.append(badge("+%d viruses" % (len(viruses) - 2), "gray"))
    for h in (hosts or [])[:2]:
        chips.append(badge(h, "teal"))
    if len(hosts or []) > 2:
        chips.append(badge("+%d hosts" % (len(hosts) - 2), "gray"))
    for c in (countries or [])[:2]:
        chips.append(badge(c, "cyan"))
    if len(countries or []) > 2:
        chips.append(badge("+%d countries" % (len(countries) - 2), "gray"))
    if family:
        chips.append(badge(family, "indigo"))
    if completeness and set(completeness) != {"complete", "partial"}:
        chips.append(badge("completeness: " + ", ".join(completeness), "orange"))
    if categories and set(categories) != {"Segmented", "NonSegmented"}:
        chips.append(badge("structure: " + ", ".join(categories), "pink"))
    return chips or [dmc.Text("Showing all records", size="xs", c="dimmed")]


# ── 筛选变化时立即显示「Updating…」，pipeline 完成后由状态回调覆盖 ──
app.clientside_callback(
    "function(){ return 'Updating…'; }",
    Output("filter-status", "children", allow_duplicate=True),
    Input("global-q-committed", "data"),
    Input("virus-filter", "value"),
    Input("host-filter", "value"),
    Input("country-select", "value"),
    Input("family-filter", "value"),
    Input("category-filter", "value"),
    Input("completeness-filter", "value"),
    Input("year-slider", "value"),
    Input("year-source", "value"),
    Input("filter-na", "checked"),
    Input("query-btn", "n_clicks"),
    prevent_initial_call=True,
)


# ── URL 同步：只写 history.replaceState，保留 profile/tab 等其它参数 ──
app.clientside_callback(
    """
    function(q, viruses, hosts, countries, family, categories, completeness, years, src, na, tab) {
        const p = new URLSearchParams(location.search);
        ['q','virus','host','country','family','category','completeness',
         'year_min','year_max','year_source','na','tab'].forEach(k => p.delete(k));
        if (q) p.set('q', q);
        if (viruses && viruses.length) p.set('virus', viruses.join('||'));
        if (hosts && hosts.length === 1) p.set('host', hosts[0]);
        if (countries && countries.length) p.set('country', countries.join(','));
        if (family) p.set('family', family);
        if (categories && categories.length && categories.length !== 2) {
            p.set('category', categories.join(','));
        }
        if (completeness && completeness.length && completeness.length !== 2) {
            p.set('completeness', completeness.join(','));
        }
        if (years && years.length === 2) {
            p.set('year_min', years[0]);
            p.set('year_max', years[1]);
        }
        if (src && src !== 'auto') p.set('year_source', src);
        if (na === false) p.set('na', '0');
        if (tab && tab !== 'profile') p.set('tab', tab);
        const qs = p.toString();
        const next = qs ? location.pathname + '?' + qs : location.pathname;
        if (next !== location.pathname + location.search) {
            history.replaceState(null, '', next);
        }
        return qs;
    }
    """,
    Output("url-sync-store", "data"),
    Input("global-q-committed", "data"),
    Input("virus-filter", "value"),
    Input("host-filter", "value"),
    Input("country-select", "value"),
    Input("family-filter", "value"),
    Input("category-filter", "value"),
    Input("completeness-filter", "value"),
    Input("year-slider", "value"),
    Input("year-source", "value"),
    Input("filter-na", "checked"),
    Input("main-tabs", "value"),
    prevent_initial_call=True,
)


def _filter_signature(host, countries, categories, families, viruses, completeness,
                      year_range, year_source, filter_na, q=""):
    """把「这次重算实际使用的筛选条件」序列化成指纹。

    全量重算要走 groupby + 序列化，单次 5–15s，gunicorn 又是 2 线程，快速连点
    （先清空物种、再选新物种）会让两次重算并发；先发的旧请求可能后返回，
    带着旧的 filtered-virus-counts 把各展示选择器覆盖回旧默认值。
    展示选择器同步时用这个指纹与当前控件值比对：不一致即过期响应，直接丢弃。
    """
    import json as _json

    def _lst(v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        return sorted(str(x) for x in v)

    return _json.dumps({
        "host": _lst(host),
        "country": _lst(countries),
        "cat": _lst(categories),
        "fam": _lst(families),
        "virus": _lst(viruses),
        "comp": _lst(completeness),
        "year": [int(x) for x in (year_range or [])],
        "src": year_source or "",
        "na": bool(filter_na),
        "q": (q or "").strip().lower(),
    }, sort_keys=True, ensure_ascii=False)


_PIPELINE_LOCK = threading.Lock()
_SEQ_LOCK = threading.Lock()
_PIPE_STATE = {"seq": 0}

# 内容级缓存（16GB 机器）：主回调按筛选签名缓存整份结果，Trends 聚合按签名独立缓存。
# 命中即近似零耗时（A→B→A 快速切换物种）；容量上限控制常驻内存。
_PIPE_CACHE = OrderedDict()
_PIPE_CACHE_MAX = 24               # 单份 ~1-3MB（表格 + 选择器候选）
_TRENDS_AGG_CACHE = OrderedDict()  # sig → {物种: {"y","c","yc"}}，全库份 ~1.1MB
_TRENDS_AGG_CACHE_MAX = 8


# ── 多物种对照（Compare / Variation / Primers 共用）──────────────────────────
# 背景：左侧 Target Virus Species 可以多选，但 MSA 与引物详情天然是「单物种」
# 视图。旧实现下多选 3 个物种时，Variation 只悄悄画其中一个、Primers 只列一个
# 物种的引物，其余物种的数据情况完全不可见。这里按物种把当前筛选结果汇总成
# differential 式对照表：序列量 / 年份 / 国家 / 宿主 / 媒介 / 引物 / MSA 可用性
# 并排展示，再用深链下钻到单物种 Tab。
_COMPARE_CACHE = OrderedDict()   # filter signature → {organism: summary}
_COMPARE_CACHE_MAX = 4
_COMPARE_MAX_ROWS = 120
_HOST_INDEX = None
_HOST_INDEX_LOCK = threading.Lock()


def _host_range_index():
    """Parse virus_host_range.tsv once: lower species → {genera, species} counts."""
    global _HOST_INDEX
    if _HOST_INDEX is not None:
        return _HOST_INDEX
    with _HOST_INDEX_LOCK:
        if _HOST_INDEX is not None:
            return _HOST_INDEX
        idx = {}
        try:
            data_dir = os.path.dirname(_cfgmod.PIPELINE_OUTPUTS.get("full_tsv", ""))
            path = os.path.join(data_dir, "host_analysis", "virus_host_range.tsv")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    for row in csv.DictReader(fh, delimiter="\t"):
                        sp = (row.get("Species") or "").strip().lower()
                        if not sp:
                            continue
                        hosts = [h.strip() for h in (row.get("Host_List") or "").split(";") if h.strip()]
                        genera = {h.split()[0] for h in hosts if h.split()}
                        idx[sp] = {"genera": len(genera), "species": len(set(hosts))}
            print("Host range index ready: %d species" % len(idx))
        except Exception as exc:
            print("Host range index failed: %s" % exc)
        _HOST_INDEX = idx
    return _HOST_INDEX


def _host_stats_for(organism):
    idx = _host_range_index()
    best = None
    for name in _lookup_names(organism):
        rec = idx.get((name or "").strip().lower())
        if rec and (best is None or rec["species"] > best["species"]):
            best = rec
    return best


def _primer_offset_set(organism):
    """Primer rows for a species, alias-aware. Offset set dedupes alias overlap."""
    want = set()
    for name in _lookup_names(organism):
        key = (name or "").strip().lower()
        if key in _PRIMER_OFFSETS:
            want.update(_PRIMER_OFFSETS[key])
    return want


def _vector_records_for(members):
    """Alias members may resolve to the same canonical vector record — dedupe."""
    seen = {}
    for name in members:
        rec = _vector_lookup(name)
        if rec:
            seen[rec.get("canonical_name") or name] = rec
    return list(seen.values())


def _summarize_species(df):
    """Per-Organism aggregates for the comparison table (already-filtered frame)."""
    out = {}
    if df is None or len(df) == 0:
        return out
    for org, g in df.groupby("Organism", sort=False):
        years = pd.to_numeric(g["Year"], errors="coerce").dropna()
        countries = g["Country"].dropna()
        countries = countries[countries != "Unknown"]
        lengths = pd.to_numeric(g["FullSequenceLength"], errors="coerce").dropna()
        fam = "Unknown"
        for val in g["Family"].dropna().tolist():
            if val and val != "Unknown":
                fam = str(val)
                break
        segs = set()
        if "Segment_std" in g.columns:
            segs = {str(s) for s in g["Segment_std"].dropna().tolist() if str(s).strip()}
        out[str(org)] = {
            "n": int(len(g)),
            "year_min": int(years.min()) if len(years) else None,
            "year_max": int(years.max()) if len(years) else None,
            "countries": int(countries.nunique()),
            "country_set": frozenset(countries.unique().tolist()),
            "complete": int((g["Completeness"] == "complete").sum()),
            "len_min": int(lengths.min()) if len(lengths) else None,
            "len_max": int(lengths.max()) if len(lengths) else None,
            "family": fam,
            "segments": len(segs),
        }
    return out


def _species_summary_cached(sig, host, countries, categories, families,
                            viruses, completeness, year_range, year_source,
                            filter_na, q):
    hit = _COMPARE_CACHE.get(sig)
    if hit is not None:
        return hit
    df = _apply_filters(host, countries, categories, families, viruses,
                        completeness, year_range, year_source, filter_na, q=q)
    hit = _summarize_species(df)
    _COMPARE_CACHE[sig] = hit
    while len(_COMPARE_CACHE) > _COMPARE_CACHE_MAX:
        _COMPARE_CACHE.pop(next(iter(_COMPARE_CACHE)))
    return hit


def _comparison_scope(virus_counts, focused):
    """Rows for the comparison views.

    - focused (left Target Virus Species) non-empty → one row per selected name;
      members = alias spellings that survived the current filter.
    - otherwise → every organism in the filtered result, ranked by record count.
    """
    counts = {}
    for v, c in (virus_counts or []):
        try:
            counts[str(v)] = int(c)
        except Exception:
            continue
    if not counts:
        return []
    avail = set(counts)
    if focused:
        scope, seen = [], set()
        for name in focused:
            name = str(name or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            try:
                members = sorted((_expand_organisms([name]) or {name}) & avail)
            except Exception:
                members = []
            if not members and name in avail:
                members = [name]
            if members:
                scope.append((name, members))
        if scope:
            return scope
    return [(org, [org]) for org, _ in
            sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def _scope_rollup(members, summary):
    """Merge one virus row's alias members into the numbers shown in the table."""
    stats = [summary[m] for m in members if m in summary]
    if not stats:
        return None
    countries = set()
    for s in stats:
        countries.update(s.get("country_set") or ())
    years_min = [s["year_min"] for s in stats if s["year_min"] is not None]
    years_max = [s["year_max"] for s in stats if s["year_max"] is not None]
    lens_min = [s["len_min"] for s in stats if s["len_min"] is not None]
    lens_max = [s["len_max"] for s in stats if s["len_max"] is not None]
    fam = next((s["family"] for s in stats if s["family"] != "Unknown"), "Unknown")
    host = None
    for m in members:
        h = _host_stats_for(m)
        if h and (host is None or h["species"] > host["species"]):
            host = h
    vec_recs = _vector_records_for(members)
    triplets = sum(len(r.get("relationships") or []) for r in vec_recs)
    vectors = {rel.get("vector") for r in vec_recs
               for rel in (r.get("relationships") or []) if rel.get("vector")}
    primer_offsets = set()
    for m in members:
        primer_offsets |= _primer_offset_set(m)
    records = sum(s["n"] for s in stats)
    return {
        "records": records,
        "complete": sum(s["complete"] for s in stats),
        "year_min": min(years_min) if years_min else None,
        "year_max": max(years_max) if years_max else None,
        "countries": len(countries),
        "host_genera": host["genera"] if host else 0,
        "host_species": host["species"] if host else 0,
        "vector_triplets": triplets,
        "vector_species": len(vectors),
        "primers": len(primer_offsets),
        "len_min": min(lens_min) if lens_min else None,
        "len_max": max(lens_max) if lens_max else None,
        "family": fam,
        "msa_ready": records >= 2,
    }


def _fmt_span(lo, hi, unit=""):
    # 年份（unit 为空）不能加千分位："1,978–2,025" 是错的；长度（" nt"）才加。
    fmt = (lambda x: format(x, ",")) if unit else (lambda x: str(x))
    if lo is None and hi is None:
        return "—"
    if lo is None:
        return "≤%s%s" % (fmt(hi), unit)
    if hi is None:
        return "≥%s%s" % (fmt(lo), unit)
    if lo == hi:
        return "%s%s" % (fmt(lo), unit)
    return "%s–%s%s" % (fmt(lo), fmt(hi), unit)


def _explorer_deeplink(name, tab):
    """Single-virus deep link: keeps the species filter and opens the target tab."""
    return "/explorer/?virus=%s&view=results&tab=%s" % (_urlq(name), tab)


def _cmp_card(label, value, color="teal"):
    return dmc.Card(
        withBorder=True, shadow="xs", p="sm", radius="md",
        children=[
            dmc.Text(label, size="xs", c="dimmed"),
            dmc.Title(str(value), order=4, c=color),
        ],
    )


def _cmp_states():
    """Filter State list shared by the comparison callbacks (same order as _apply_filters)."""
    return [
        State("host-filter", "value"),
        State("country-select", "value"),
        State("category-filter", "value"),
        State("family-filter", "value"),
        State("completeness-filter", "value"),
        State("year-slider", "value"),
        State("year-source", "value"),
        State("filter-na", "checked"),
        State("global-q-committed", "data"),
    ]


@callback(
    Output("multi-virus-banner", "children"),
    Input("filtered-virus-counts", "data"),
    Input("virus-filter", "value"),
    Input("main-tabs", "value"),
)
def render_multi_virus_banner(virus_counts, focused, tab_value):
    """多物种检索的顶部提示：说清哪些 Tab 是聚合视图、哪些是单物种视图。"""
    scope = _comparison_scope(virus_counts, focused)
    if len(scope) < 2 or tab_value == "compare":
        return None
    return dmc.Alert(
        "%d viruses in scope. Data and Trends aggregate across them; Variation and Primers "
        "are single-species views. Use the Compare tab for side-by-side metrics and per-virus drill-down."
        % len(scope),
        color="blue", variant="light", mb="sm",
    )


@callback(
    Output("compare-content", "children"),
    Input("filter-signature", "data"),
    Input("filtered-virus-counts", "data"),
    Input("main-tabs", "value"),
    [State("virus-filter", "value")] + _cmp_states(),
)
def render_compare_panel(_sig, virus_counts, tab_value,
                         focused, host, countries, categories, families,
                         completeness, year_range, year_source, filter_na, global_q):
    # 懒加载：只在本 Tab 打开时构建（要跑一次 _apply_filters + 分组汇总）。
    if tab_value != "compare":
        return no_update
    scope = _comparison_scope(virus_counts, focused)
    if not scope:
        return dmc.Alert(
            "No records match the current filters. Adjust the left-hand filters or pick a virus species.",
            color="blue", variant="light", mb="md")

    fams = [families] if isinstance(families, str) else (families or [])
    sig = _filter_signature(host, countries, categories, fams, focused,
                            completeness, year_range, year_source, filter_na, global_q)
    summary = _species_summary_cached(
        sig, host, countries, categories, fams, focused,
        completeness, year_range, year_source, filter_na, global_q)

    total = len(scope)
    shown = scope[:_COMPARE_MAX_ROWS]
    rows, rolls = [], []
    for display, members in shown:
        roll = _scope_rollup(members, summary)
        if not roll:
            continue
        rolls.append(roll)
        links = " · ".join(
            "[%s](%s)" % (label, _explorer_deeplink(display, tab))
            for label, tab in (("Data", "table"), ("Trends", "trends"),
                               ("MSA", "variation"), ("Primers", "primers"),
                               ("Hosts", "host"), ("Vectors", "vector")))
        rows.append({
            "virus": "[%s](/viruspage/?q=%s)" % (display, _urlq(display)),
            "family": roll["family"],
            "records": format(roll["records"], ","),
            "years": _fmt_span(roll["year_min"], roll["year_max"]),
            "countries": format(roll["countries"], ","),
            "hosts": ("%d / %d" % (roll["host_genera"], roll["host_species"]))
                     if roll["host_species"] else "—",
            "vectors": ("%d · %d sp." % (roll["vector_triplets"], roll["vector_species"]))
                       if roll["vector_triplets"] else "—",
            "primers": format(roll["primers"], ","),
            "complete": format(roll["complete"], ","),
            "length": _fmt_span(roll["len_min"], roll["len_max"], " nt"),
            "links": links,
        })

    # 前两张卡是整份筛选的合计；后四张只统计表内展示的行（否则要对全库
    # 4,000+ 物种逐个查宿主/媒介/引物，打开 Tab 的代价会翻几倍）——标签写清。
    total_records = 0
    for _v, _c in (virus_counts or []):
        try:
            total_records += int(_c)
        except Exception:
            pass
    cards = dmc.SimpleGrid(
        cols={"base": 2, "sm": 3, "md": 6}, spacing="sm", mb="md",
        children=[
            _cmp_card("Viruses in filter", format(total, ","), "teal"),
            _cmp_card("Filtered records", format(total_records, ","), "green"),
            _cmp_card("Host range (in view)", sum(1 for r in rolls if r["host_species"]), "lime"),
            _cmp_card("Vector records (in view)", sum(1 for r in rolls if r["vector_triplets"]), "indigo"),
            _cmp_card("Primer pairs (in view)", sum(1 for r in rolls if r["primers"]), "grape"),
            _cmp_card("MSA-ready (in view)", sum(1 for r in rolls if r["msa_ready"]), "orange"),
        ],
    )
    note = None
    if total > len(shown):
        order = ("in the left-hand selection order" if focused
                 else "ranked by record count")
        note = dmc.Alert(
            "Showing the first %d of %d viruses (%s). Narrow Target Virus Species to focus the table."
            % (len(shown), total, order),
            color="yellow", variant="light", mb="sm")

    table = dash_table.DataTable(
        data=rows,
        columns=[
            {"name": "Virus", "id": "virus", "presentation": "markdown"},
            {"name": "Family", "id": "family"},
            {"name": "Records", "id": "records"},
            {"name": "Years", "id": "years"},
            {"name": "Countries", "id": "countries"},
            {"name": "Hosts (gen./spp.)", "id": "hosts"},
            {"name": "Vectors (triplets)", "id": "vectors"},
            {"name": "Primers (pairs)", "id": "primers"},
            {"name": "Complete", "id": "complete"},
            {"name": "Length", "id": "length"},
            {"name": "Drill down", "id": "links", "presentation": "markdown"},
        ],
        page_size=15,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={
            "fontFamily": "Inter, sans-serif", "fontSize": "12.5px",
            "textAlign": "left", "padding": "8px",
            "whiteSpace": "normal", "height": "auto", "maxWidth": "300px",
        },
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
        style_cell_conditional=[
            {"if": {"column_id": "virus"}, "minWidth": "240px"},
            {"if": {"column_id": "records"}, "textAlign": "right"},
            {"if": {"column_id": "countries"}, "textAlign": "right"},
            {"if": {"column_id": "primers"}, "textAlign": "right"},
            {"if": {"column_id": "complete"}, "textAlign": "right"},
            {"if": {"column_id": "links"}, "minWidth": "360px", "fontSize": "11.5px"},
        ],
        markdown_options={"link_target": "_blank"},
    )
    return [cards, note, table]


@callback(
    Output("variation-compare", "children"),
    Input("filter-signature", "data"),
    Input("filtered-virus-counts", "data"),
    Input("main-tabs", "value"),
    [State("virus-filter", "value"),
     State("mutation-virus-select", "value")] + _cmp_states(),
)
def render_variation_compare(_sig, virus_counts, tab_value,
                             focused, mut_selected,
                             host, countries, categories, families,
                             completeness, year_range, year_source, filter_na, global_q):
    """多物种时先给「变异数据可用性」对照表；单物种时不占地方。"""
    if tab_value != "mutation":
        return no_update
    scope = _comparison_scope(virus_counts, focused)
    if len(scope) < 2:
        return html.Div()

    fams = [families] if isinstance(families, str) else (families or [])
    sig = _filter_signature(host, countries, categories, fams, focused,
                            completeness, year_range, year_source, filter_na, global_q)
    summary = _species_summary_cached(
        sig, host, countries, categories, fams, focused,
        completeness, year_range, year_source, filter_na, global_q)

    total = len(scope)
    shown = scope[:_COMPARE_MAX_ROWS]
    rows = []
    for display, members in shown:
        roll = _scope_rollup(members, summary)
        if not roll:
            continue
        rows.append({
            "virus": "[%s](/viruspage/?q=%s)" % (display, _urlq(display)),
            "family": roll["family"],
            "records": format(roll["records"], ","),
            "complete": format(roll["complete"], ","),
            "years": _fmt_span(roll["year_min"], roll["year_max"]),
            "countries": format(roll["countries"], ","),
            "length": _fmt_span(roll["len_min"], roll["len_max"], " nt"),
            "msa": ("[Open MSA →](%s)" % _explorer_deeplink(display, "variation"))
                   if roll["msa_ready"] else "single sequence — no MSA",
        })

    note = None
    if total > len(shown):
        note = dmc.Text(
            "Showing the first %d of %d species; narrow Target Virus Species for the rest."
            % (len(shown), total), size="xs", c="dimmed", mb="xs")

    return [
        dmc.Alert(
            "%d viruses in the current filter. A multiple alignment can only place sequences "
            "of the same species on one reference coordinate system — cross-species MSA "
            "(e.g. CMV vs PSTVd) is not biologically meaningful. Compare variation-data "
            "availability below, then open one species' MSA." % total,
            color="blue", variant="light", mb="md"),
        dmc.Title("Variation data availability across the current filter", order=5, mb="xs"),
        note,
        dash_table.DataTable(
            data=rows,
            columns=[
                {"name": "Virus", "id": "virus", "presentation": "markdown"},
                {"name": "Family", "id": "family"},
                {"name": "Records", "id": "records"},
                {"name": "Complete", "id": "complete"},
                {"name": "Years", "id": "years"},
                {"name": "Countries", "id": "countries"},
                {"name": "Length", "id": "length"},
                {"name": "MSA", "id": "msa", "presentation": "markdown"},
            ],
            page_size=12,
            sort_action="native",
            filter_action="native",
            style_table={"overflowX": "auto"},
            style_cell={
                "fontFamily": "Inter, sans-serif", "fontSize": "12px",
                "textAlign": "left", "padding": "7px",
                "whiteSpace": "normal", "height": "auto", "maxWidth": "280px",
            },
            style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
            markdown_options={"link_target": "_blank"},
        ),
        dmc.Text(
            "The detailed MSA below is scoped to the species in “Select Target Species for MSA” "
            "(currently: %s)." % (mut_selected or "—"),
            size="xs", c="dimmed", mt="xs", mb="md"),
        dmc.Divider(my="md"),
    ]


@callback(
    Output("primers-summary", "children"),
    Input("filtered-virus-counts", "data"),
    Input("main-tabs", "value"),
    Input("virus-filter", "value"),
)
def render_primers_summary(virus_counts, tab_value, focused):
    """多物种时列出每个物种的引物覆盖度；单物种时交给下方详情选择器。"""
    if tab_value != "primers":
        return no_update
    scope = _comparison_scope(virus_counts, focused)
    if len(scope) < 2:
        return html.Div()

    counts = {}
    for v, c in (virus_counts or []):
        try:
            counts[str(v)] = int(c)
        except Exception:
            continue

    all_rows, n_with, n_without = [], 0, 0
    for display, members in scope:
        records = sum(counts.get(m, 0) for m in members)
        offsets = set()
        for m in members:
            offsets |= _primer_offset_set(m)
        n_pairs = len(offsets)
        if n_pairs:
            n_with += 1
        else:
            n_without += 1
        all_rows.append({
            "virus": "[%s](/viruspage/?q=%s)" % (display, _urlq(display)),
            "records": format(records, ","),
            "primers": format(n_pairs, ","),
            "open": ("[Primer pairs →](%s)" % _explorer_deeplink(display, "primers"))
                    if n_pairs else "—",
            "_sort": (-n_pairs, -records, display.lower()),
        })
    all_rows.sort(key=lambda r: r["_sort"])
    rows = [{k: v for k, v in r.items() if k != "_sort"}
            for r in all_rows[:_COMPARE_MAX_ROWS]]

    note = None
    if len(all_rows) > len(rows):
        note = dmc.Text(
            "Showing the first %d of %d species; narrow Target Virus Species for the rest."
            % (len(rows), len(all_rows)), size="xs", c="dimmed", mb="xs")

    return [
        dmc.Alert(
            "%d species in the current filter — %d have curated primer pairs, %d have none. "
            "Primers are per species (not designed across species); pick one below for the full pair table."
            % (len(all_rows), n_with, n_without),
            color="blue", variant="light", mb="md"),
        note,
        dash_table.DataTable(
            data=rows,
            columns=[
                {"name": "Virus", "id": "virus", "presentation": "markdown"},
                {"name": "Records", "id": "records"},
                {"name": "Primer pairs", "id": "primers"},
                {"name": "Open", "id": "open", "presentation": "markdown"},
            ],
            page_size=12,
            sort_action="native",
            filter_action="native",
            style_table={"overflowX": "auto"},
            style_cell={
                "fontFamily": "Inter, sans-serif", "fontSize": "12px",
                "textAlign": "left", "padding": "7px",
                "whiteSpace": "normal", "height": "auto", "maxWidth": "320px",
            },
            style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
            style_cell_conditional=[
                {"if": {"column_id": "records"}, "textAlign": "right"},
                {"if": {"column_id": "primers"}, "textAlign": "right"},
            ],
            markdown_options={"link_target": "_blank"},
        ),
        dmc.Divider(my="md"),
    ]


@callback(
    Output("query-btn", "loading"),
    Input("query-btn", "n_clicks"),
    prevent_initial_call=True,
)
def _query_btn_loading_on(n):
    """点击 Apply 立即转圈，重算完成由主回调把 loading 置回 False。"""
    return True


@callback(
    [Output("records-table", "data"),
     Output("mutation-virus-select", "data"),
     Output("mutation-virus-select", "value"),
     Output("stat-total-seqs", "children"),
     Output("stat-n-species", "children"),
     Output("stat-common-virus", "children"),
     Output("stat-top-country", "children"),
     Output("filtered-virus-counts", "data"),
     Output("filter-signature", "data"),
     # 重算结束后释放 Apply 按钮的 loading 态（点击时由小回调置 True）
     Output("query-btn", "loading", allow_duplicate=True)],
    [Input("url", "pathname"),
     # 筛选控件即时生效：任一控件变化即重算，不再有「应用」按钮。
     # 多选框的 value 只在选择真正变化时才发（搜索框输入不触发），无需防抖；
     # 年份滑块的连续拖动由控件自身的 updatemode="mouseup" 收敛（见 layout）。
     Input("host-filter", "value"),
     Input("country-select", "value"),
     Input("category-filter", "value"),
     Input("family-filter", "value"),
     Input("virus-filter", "value"),
     Input("completeness-filter", "value"),
     Input("year-slider", "value"),
     Input("year-source", "value"),
     Input("filter-na", "checked"),
     # 全局搜索：提交值经 global-q-committed Store（Enter/失焦/深链 ?q= 时写入），
     # 打字过程（debounce=350ms）只喂联想回调，不触发重算
     Input("global-q-committed", "data"),
     # 手动应用按钮：即时筛选偶发不触发（慢回调/网络）时的兜底
     Input("query-btn", "n_clicks")],
    [State("host-filter", "value"),
     State("country-select", "value"),
     State("category-filter", "value"),
     State("family-filter", "value"),
     State("virus-filter", "value"),
     State("completeness-filter", "value"),
     State("year-slider", "value"),
     State("year-source", "value"),
     State("filter-na", "checked"),
     ],
    # 'initial_duplicate'：首载仍然正常初始化各输出，仅跳过 query-btn.loading
    # 这个 allow_duplicate 输出（它初始就是 False，无需调用）。
    prevent_initial_call="initial_duplicate",
)
def update_data_pipeline(pathname,
                         _host_in, _country_in, _cat_in, _fam_in, _virus_in,
                         _comp_in, _year_in, _src_in, _na_in, _gq_in, _q_in,
                         host, selected_countries, selected_categories, selected_families, selected_viruses, selected_completeness, year_range, year_source, filter_na):
    # 串行化重算：gunicorn 多线程下两次重算并发完成顺序不定，旧结果后到会
    # 覆盖新结果（表现为「点了 Apply 没动静 / 还是旧数据」）。加锁后
    # 完成顺序 = 触发顺序，最后落地的总是最新筛选的结果。
    #
    # 排队合并（卡顿优化）：锁上可能已经压了多个更早的请求。入队时领号，
    # 拿到锁后发现号不最新 → 说明有更新的筛选在排队，本次直接跳过不跑，
    # 只让最后一次跑（快速连点 N 次只算最后一次；命中 _PIPE_CACHE 的更是零耗时）。
    with _SEQ_LOCK:
        _PIPE_STATE["seq"] += 1
        my_seq = _PIPE_STATE["seq"]
    with _PIPELINE_LOCK:
        if my_seq != _PIPE_STATE["seq"]:
            return tuple(no_update for _ in range(10))
        return _update_data_pipeline_impl(
            pathname,
            _host_in, _country_in, _cat_in, _fam_in, _virus_in,
            _comp_in, _year_in, _src_in, _na_in, _gq_in, _q_in,
            host, selected_countries, selected_categories, selected_families, selected_viruses, selected_completeness, year_range, year_source, filter_na)


def _apply_filters(host, selected_countries, selected_categories, fams,
                   selected_viruses, selected_completeness, year_range,
                   year_source, filter_na, q=None):
    """左侧筛选条件的全量行集（无 TABLE_MAX_ROWS 截断）。
    pipeline 与导出回调共用这一份筛选语义，保证「统计口径 = 导出口径」，
    两处逻辑不会漂移。"""
    df = df_global
    # 全局搜索（物种/科/寄主/国家/登录号/定义），Enter/失焦触发
    if q:
        qn = str(q).strip().lower()
        if qn and len(qn) >= 2:
            mask = df['_search_blob'].str.contains(qn, regex=False, na=False)
            # 缩写/别名（TOBRFV 等）回落到物种全集，而不是只匹配文本列
            try:
                alias_hits = _expand_organisms([str(q).strip()]) or set()
            except Exception:
                alias_hits = set()
            if alias_hits:
                mask = mask | df['Organism'].isin(alias_hits)
            df = df[mask]
    # Exclude records without collection date (NA filter)
    if filter_na:
        df = df[df['Has_Collection_Date'] == True]
    # Recalculate Year based on selected data source
    if year_source == 'collection':
        df = df[df['Year_Collection'].notna()]
        df = df.assign(Year=df['Year_Collection'].astype(int))
    elif year_source == 'release':
        df = df[df['Year_Release'].notna()]
        df = df.assign(Year=df['Year_Release'].astype(int))
    # auto: keep default Year (collection priority, fallback to submission)
    # Host filter
    if 'Host_Name' in df.columns and host:
        df = df[df['Host_Name'].isin(host)]
    # Category filter (segmented/non-segmented)
    if 'Category_Type' in df.columns and selected_categories:
        df = df[df['Category_Type'].isin(selected_categories)]
    if 'Family' in df.columns and fams:
        df = df[df['Family'].isin(fams)]
    # Completeness filter
    if 'Completeness' in df.columns and selected_completeness:
        df = df[df['Completeness'].isin(selected_completeness)]
    # Virus filter (empty = all)；按别名索引扩展，NCBI/ICTV/isolate 拼写一并召回
    if selected_viruses:
        df = df[df['Organism'].isin(_expand_organisms(selected_viruses) or selected_viruses)]
    # Country filter（空 = 全部，与病毒筛选 AND 组合，宁缺毋滥）
    if selected_countries:
        df = df[df['Country'].isin(selected_countries)]
    return df[(df['Year'] >= year_range[0]) & (df['Year'] <= year_range[1])]


def _update_data_pipeline_impl(pathname,
                               _host_in, _country_in, _cat_in, _fam_in, _virus_in,
                               _comp_in, _year_in, _src_in, _na_in, _gq_in, _q_in,
                               host, selected_countries, selected_categories, selected_families, selected_viruses, selected_completeness, year_range, year_source, filter_na):
    global_q = _gq_in
    # 筛选语义抽到 _apply_filters（导出回调共用，防两处逻辑漂移）；不做整表 copy()，
    # 布尔掩码链式过滤只复制命中的行。
    fams = [selected_families] if isinstance(selected_families, str) else (selected_families or [])
    sig = _filter_signature(host, selected_countries, selected_categories, fams,
                            selected_viruses, selected_completeness,
                            year_range, year_source, filter_na, global_q)
    # 签名命中 → 直接复用上次的完整结果（表格/统计/选择器选择器候选全部复用）：
    # 快速 A→B→A 切换物种不再重复 groupby + 表格序列化，回调近似零耗时。
    _hit = _PIPE_CACHE.get(sig)
    if _hit is not None:
        return _hit
    df_filtered = _apply_filters(host, selected_countries, selected_categories, fams,
                                 selected_viruses, selected_completeness,
                                 year_range, year_source, filter_na, q=global_q)
    if df_filtered.empty:
        return [], [], "", "0", "0", "No valid records", "None", [], sig, False

    total_seqs = f"{len(df_filtered):,}"
    n_species = f"{df_filtered['Organism'].nunique():,}"
    common_virus = df_filtered['Organism'].mode()[0] if not df_filtered.empty else "N/A"
    top_country = df_filtered['Country'].mode()[0] if not df_filtered.empty else "N/A"

    virus_options = [{"value": v, "label": _virus_label(v)} for v in df_filtered['Organism'].unique()]
    # 默认物种 = 最丰富（记录数最多）的一个，而非 df 顺序里的第一个
    default_virus = df_filtered['Organism'].value_counts().index[0] if len(virus_options) > 0 else ""

    # ── 全量筛选结果的轻量视图：[[物种, 记录数], ...] 按记录数降序
    #    → 各展示选择器的候选与「最丰富」默认值（不受 DataTable 截断影响）。
    _vc = df_filtered['Organism'].value_counts()
    virus_counts = [[str(_k), int(_v)]
                    for _k, _v in sorted(_vc.items(), key=lambda kv: (-kv[1], str(kv[0])))]

    # trends_agg（物种×年×国家聚合）已迁出主回调：只在打开 Trends 页时由
    # render_spatiotemporal_chart 按当前筛选现算并按签名缓存（见 _TRENDS_AGG_CACHE）。
    # 主回调每次切换物种不再白算 3 次 groupby + 1.1MB 的序列化传输。

    # 先截断再转 JSON：to_json(orient='records') 走 C 级序列化，把 numpy 标量一次性
    # 转成 python 原生类型；直接 to_dict('records') 会留下 np.int64 等标量，Dash 的
    # PlotlyJSONEncoder 对 numpy 栍量逐个特判，1000 行 × 十几列 ≈ 0.5-1s 的固定开销。
    # NaN → null，与最终 JSON 线上格式一致，DataTable/MSA 回调直接可用。
    _td = (df_filtered.drop(columns=['Sequence', '_search_blob'], errors='ignore')
           .head(TABLE_MAX_ROWS)
           .to_json(orient='records', force_ascii=False))
    table_data = json.loads(_td)
    del _td
    # NCBI 跳转：Accession_md 渲染列（表格内 markdown 链接）；纯文本 Accession
    # 保留给 MSA/导出等回调使用，避免 markdown 串污染下游。旧数据缺节段列补空。
    for r in table_data:
        acc = str(r.get('Accession', ''))
        r['Accession_md'] = '[%s](https://www.ncbi.nlm.nih.gov/nuccore/%s)' % (acc, acc)
        seg = r.get('Segment_Info', '')
        r['Segment'] = '' if seg in ('', 'N/A', None) else seg
        r['Segment_std'] = r.get('Segment_std', '') or ''
    # 16GB 机器不再每次重算后 gc.collect()（全堆 GC 单次 0.3-1s，纯拖慢切换）；
    # 内容级缓存见 _PIPE_CACHE，临时对象交给 Python 常规分代回收。
    result = (table_data, virus_options, default_virus, total_seqs, n_species, common_virus, top_country,
              virus_counts, sig, False)
    _PIPE_CACHE[sig] = result
    while len(_PIPE_CACHE) > _PIPE_CACHE_MAX:
        _PIPE_CACHE.pop(next(iter(_PIPE_CACHE)))
    return result


@callback(
    [Output("chart-time-stacked", "figure"),
     Output("chart-country-stacked", "figure"),
     Output("geo-map", "figure"),
     Output("geo-top10", "figure")],
    [Input("filter-signature", "data"),
     Input("trends-virus-select", "value"),
     Input("main-tabs", "value")],
    [State("host-filter", "value"),
     State("country-select", "value"),
     State("category-filter", "value"),
     State("family-filter", "value"),
     State("virus-filter", "value"),
     State("completeness-filter", "value"),
     State("year-slider", "value"),
     State("year-source", "value"),
     State("filter-na", "checked"),
     State("global-q-committed", "data")],
)
def render_spatiotemporal_chart(sig, selected_viruses, tab_value,
                                host, countries, categories, families, viruses,
                                completeness, year_range, year_source, filter_na, global_q):
    # 懒加载守卫：不在 Trends 页时不重算三张图 —— 否则每次切换病毒，隐藏 Tab 的面板回调
    # 全部在后台并发白算（MSA 比对 / .gb 解析 / TSV 重读），3.5GB 机器上 GIL+内存压力叠加，
    # 一次切换要排队 1-3s。打开 Trends 时 tab_value 变化会触发本回调，打开即按需构建。
    if tab_value != "trends":
        return no_update, no_update, no_update, no_update

    # 打开 Trends 页才按当前筛选现算聚合（与主回调同一套 _apply_filters 语义，口径一致），
    # 按签名缓存；同签名内换 species 选择器只重建图形，不重算聚合。
    _fams = [families] if isinstance(families, str) else (families or [])
    trends_agg = _TRENDS_AGG_CACHE.get(sig)
    if trends_agg is None:
        df_agg = _apply_filters(host, countries, categories, _fams, viruses,
                                completeness, year_range, year_source, filter_na, q=global_q)
        trends_agg = {}
        for (_org, _y, _c), _n in df_agg.groupby(['Organism', 'Year', 'Country'], sort=False).size().items():
            _d = trends_agg.setdefault(str(_org), {"y": {}, "c": {}, "yc": {}})
            _ys = str(int(_y))
            _cs = str(_c)
            _d["y"][_ys] = _d["y"].get(_ys, 0) + int(_n)
            _d["c"][_cs] = _d["c"].get(_cs, 0) + int(_n)
            _yrow = _d["yc"].setdefault(_ys, {})
            _yrow[_cs] = _yrow.get(_cs, 0) + int(_n)
        _TRENDS_AGG_CACHE[sig] = trends_agg
        while len(_TRENDS_AGG_CACHE) > _TRENDS_AGG_CACHE_MAX:
            _TRENDS_AGG_CACHE.pop(next(iter(_TRENDS_AGG_CACHE)))

    # 只画被选中的物种（多选）。空选 = 不过滤（展示全部），避免清空后图表变空白。
    if selected_viruses:
        sel = [v for v in selected_viruses if v in trends_agg]
    else:
        sel = sorted(trends_agg.keys())
    if not sel:
        return go.Figure(), go.Figure(), go.Figure(), go.Figure()

    try:
        # (1) Temporal distribution — line chart + scatter markers
        # 每个点附带该年该物种的国家分布（最多 3 个 + 其余数量），供 hover 显示。
        time_rows = []
        for _v in sel:
            _yc = trends_agg[_v].get("yc", {})
            for _y, _n in trends_agg[_v].get("y", {}).items():
                _cmap = _yc.get(_y, {})
                if _cmap:
                    _top = sorted(_cmap.items(), key=lambda kv: (-kv[1], str(kv[0])))
                    _parts = ["%s %d" % ("Unlabeled" if _c == "Unknown" else _c, int(_cn))
                              for _c, _cn in _top[:3]]
                    if len(_top) > 3:
                        _parts.append("+%d more" % (len(_top) - 3))
                    _cstr = " · ".join(_parts)
                else:
                    _cstr = "—"
                time_rows.append({"Year": int(_y), "Organism": _v,
                                  "Count": int(_n), "Countries": _cstr})
        time_df = pd.DataFrame(time_rows)
        if time_df.empty:
            return go.Figure(), go.Figure(), go.Figure(), go.Figure()
        fig_time = px.line(
            time_df, x='Year', y='Count', color='Organism',
            markers=True,
            custom_data=['Countries'],
            labels={'Count': 'Sequence Count', 'Year': 'Year'},
            color_discrete_sequence=px.colors.qualitative.G10,
            height=330
        )
        fig_time.update_layout(
            plot_bgcolor='white', paper_bgcolor='white',
            legend=dict(orientation="h", yanchor="bottom", y=-0.35, xanchor="center", x=0.5),
            margin=dict(l=45, r=20, t=20, b=80),
            font=dict(family="Inter, sans-serif", size=11),
            xaxis=dict(tickmode='linear', dtick=5)
        )
        fig_time.update_yaxes(showgrid=True, gridcolor='#f1f3f5')
        fig_time.update_traces(
            line=dict(width=2.5), marker=dict(size=8),
            hovertemplate=("<b>%{fullData.name}</b><br>Year=%{x}<br>"
                           "Sequence Count=%{y}<br>Countries: %{customdata[0]}"
                           "<extra></extra>")
        )

        # (2) Geographic distribution — horizontal stacked bar
        # 自上而下按总量从多到少（Top 20 + Other），堆叠段 = 采集年代（颜色随年代变化）。
        country_df = pd.DataFrame(
            [{"Country": _c, "Organism": _v, "Count": int(_n)}
             for _v in sel for _c, _n in trends_agg[_v].get("c", {}).items()])
        if country_df.empty:
            return fig_time, go.Figure(), go.Figure(), go.Figure()
        # Rename Unknown to "Unlabeled" for chart readability
        country_df['Country'] = country_df['Country'].replace('Unknown', 'Unlabeled')

        _periods = ["≤1989", "1990–1999", "2000–2009", "2010–2019", "2020s"]

        def _period(y):
            y = int(y)
            if y <= 1989:
                return _periods[0]
            if y <= 1999:
                return _periods[1]
            if y <= 2009:
                return _periods[2]
            if y <= 2019:
                return _periods[3]
            return _periods[4]

        _per_rows = []
        for _v in sel:
            for _y, _cmap in trends_agg[_v].get("yc", {}).items():
                _p = _period(_y)
                for _c, _n in _cmap.items():
                    _per_rows.append({"Country": "Unlabeled" if _c == "Unknown" else _c,
                                      "Period": _p, "Count": int(_n)})
        _cp = pd.DataFrame(_per_rows)
        if _cp.empty:
            # 老缓存没有 yc 时退回按物种堆叠
            _cp = country_df.rename(columns={"Organism": "Period"}).copy()
            _periods = sorted(_cp['Period'].unique())

        _order_desc = _cp.groupby('Country')['Count'].sum().sort_values(ascending=False)
        # Top 15 + Other：330px 高度里 21 行会被 Plotly 抽稀掉一半国家名，15 行可全部显示
        _top = _order_desc.head(15).index.tolist()
        _rest = [c for c in _order_desc.index if c not in _top]
        if _rest:
            _rest_name = "Other (%d)" % len(_rest)
            _cp.loc[_cp['Country'].isin(_rest), 'Country'] = _rest_name
            _top_plot = _top + [_rest_name]
        else:
            _top_plot = _top
        _tot = _cp.groupby('Country')['Count'].sum()
        _cp['Total'] = _cp['Country'].map(_tot)
        _present = [p for p in _periods if p in set(_cp['Period'])]
        # Viridis 连续色采样：深→浅 = 早→近，与地图圆圈「越深越早」同一口径
        _lo, _hi = 0.08, 0.88
        _vals = [_lo + (_hi - _lo) * i / max(1, len(_present) - 1) for i in range(len(_present))]
        _cmap_p = dict(zip(_present, px.colors.sample_colorscale('Viridis', _vals)))

        fig_country = px.bar(
            _cp, y='Country', x='Count', color='Period',
            orientation='h', barmode='stack',
            category_orders={'Country': _top_plot, 'Period': _present},
            color_discrete_map=_cmap_p,
            custom_data=['Total'],
            labels={'Count': 'Sequence Count', 'Country': 'Country', 'Period': 'Period'},
            height=330
        )
        fig_country.update_traces(
            hovertemplate=("<b>%{y}</b><br>Period: %{fullData.name}<br>Sequences: %{x}"
                           "<br>Country total: %{customdata[0]:,}<extra></extra>")
        )
        fig_country.update_layout(
            plot_bgcolor='white', paper_bgcolor='white',
            legend=dict(orientation="h", yanchor="bottom", y=-0.38, xanchor="center", x=0.5),
            margin=dict(l=100, r=20, t=20, b=80),
            font=dict(family="Inter, sans-serif", size=11)
        )
        fig_country.update_yaxes(showgrid=False, gridcolor='#f1f3f5', automargin=True, dtick=1)
        fig_country.update_xaxes(showgrid=True, gridcolor='#f1f3f5')

        # (3) Geographic map
        # 背景 = 该国家是否有记录（统一浅色）；
        # 圆圈 = 统一小尺寸（不盖邻国），颜色深浅 = 样本量（越深越多）。
        geo_detail = country_df[country_df['Country'] != 'Unlabeled'].copy()
        geo_detail['Country_ISO'] = geo_detail['Country'].map(COUNTRY_NAME_MAP).fillna(geo_detail['Country'])
        country_total = geo_detail.groupby('Country_ISO')['Count'].sum().sort_values(ascending=False)

        # (4) Top 10 countries below the map — same totals as the bubbles.
        # 地图气泡和下方柱状图共用这一条 Blues 色标：低端从 Blues(0.28) 起，
        # 避免小值在纯白背景上几乎不可见，同时两端仍保持“越深越多”。
        _geo_scale = [
            [i / 10.0, c]
            for i, c in enumerate(px.colors.sample_colorscale(
                'Blues', [0.28 + 0.72 * i / 10.0 for i in range(11)]))
        ]
        _top10 = country_total.head(10).sort_values()
        if _top10.empty:
            fig_top = go.Figure()
        else:
            fig_top = px.bar(
                x=[int(v) for v in _top10.values], y=list(_top10.index),
                orientation='h', height=330,
                labels={'x': 'Sequence Count', 'y': ''},
                text=[int(v) for v in _top10.values],
            )
            # 柱色与地图气泡同一 Blues 标尺（cmin=1, cmax=总量最大值）：
            # 同一个国家在地图和下方统计图里深浅一致，不再用单一深蓝。
            fig_top.update_traces(
                textposition='outside', cliponaxis=False,
                marker=dict(
                    color=[int(v) for v in _top10.values],
                    colorscale=_geo_scale, cmin=1, cmax=float(_top10.max()),
                    line=dict(color='#1c4d77', width=0.6),
                ),
            )
            fig_top.update_layout(
                plot_bgcolor='white', paper_bgcolor='white', showlegend=False,
                margin=dict(l=110, r=30, t=10, b=40),
                font=dict(family="Inter, sans-serif", size=11),
                xaxis=dict(showgrid=True, gridcolor='#f1f3f5'),
                yaxis=dict(showgrid=False, automargin=True)
            )

        fig_map = go.Figure()
        fig_map.add_trace(go.Choropleth(
            locations=country_total.index, locationmode='country names',
            # 单一浅色：只表达"该国家有记录"；数量信息交给圆圈。
            z=[1] * len(country_total),
            colorscale=[[0, '#fbe3cf'], [1, '#fbe3cf']],
            showscale=False,
            marker_line_color='white', marker_line_width=0.5,
            customdata=country_total.values,
            hovertemplate='%{location}: has records (%{customdata} sequences)<extra></extra>',
            name='Has records'
        ))

        bubble = pd.DataFrame({
            "Country_ISO": list(country_total.index),
            "Total": [int(v) for v in country_total.values],
        })
        bubble = bubble[bubble["Total"] > 0]
        if not bubble.empty:
            # hover：国家 + 总量 + 物种构成（最多 3 个）
            _by_country = {}
            for _v in sel:
                for _c, _n in trends_agg[_v].get("c", {}).items():
                    if _c == 'Unknown':
                        continue
                    _iso = COUNTRY_NAME_MAP.get(_c, _c)
                    _by_country.setdefault(_iso, []).append((_v, int(_n)))
            hover_texts = []
            for _, _r in bubble.iterrows():
                _sp = sorted(_by_country.get(_r["Country_ISO"], []), key=lambda t: (-t[1], t[0]))
                _sparts = ["%s: %d" % (_v[:40], _n) for _v, _n in _sp[:3]]
                if len(_sp) > 3:
                    _sparts.append("+%d more species" % (len(_sp) - 3))
                hover_texts.append(
                    "<b>%s</b><br>Sequences: %d<br>%s"
                    % (_r["Country_ISO"], int(_r["Total"]), "<br>".join(_sparts))
                )

            _label_iso = set(bubble["Country_ISO"].head(15))
            label_texts = [iso if iso in _label_iso else "" for iso in bubble["Country_ISO"]]
            fig_map.add_trace(go.Scattergeo(
                locations=bubble["Country_ISO"], locationmode='country names',
                marker=dict(
                    size=11,  # 统一小尺寸：信息量交给颜色，避免大圆盖住欧洲等密集区
                    color=bubble["Total"],
                    colorscale=_geo_scale,
                    cmin=1,
                    cmax=float(bubble["Total"].max()),
                    colorbar=dict(title='Sequences', thickness=14, len=0.5, x=0.9),
                    line=dict(color='#1c4d77', width=0.8),
                    sizemode='diameter', opacity=0.92
                ),
                text=label_texts, textposition='top center',
                textfont=dict(size=9, color='#1c4d77'),
                hovertext=hover_texts, hoverinfo='text',
                mode='markers+text', name='Country'
            ))

        fig_map.update_layout(
            margin=dict(l=5, r=5, t=5, b=5),
            geo=dict(
                showframe=False, showcoastlines=True,
                projection_type='natural earth',
                showcountries=True, countrycolor='#ccc',
                showland=True, landcolor='#f8f9fa',
                showocean=True, oceancolor='#e8f0fe'
            ),
            showlegend=False,
            font=dict(family="Inter, sans-serif", size=10)
        )

        return fig_time, fig_country, fig_map, fig_top
    except Exception as e:
        import traceback
        print(f"[ERROR] render_spatiotemporal_chart: {e}")
        traceback.print_exc()
        return go.Figure(), go.Figure(), go.Figure(), go.Figure()

# Genome alignment visualization parameters
# DoS 约束（审计 S5，2026-10-03）：本服务公网可达且无鉴权（nginx → :8050，gunicorn 单 worker）。
# 变异面板做全局两两比对 O(n²)，实测单条 ~19 kb 基因组 ~5.3 s；100 条 × 全局比对时单请求可吃满
# 单核数十秒，2 个并发即 504 排队。上限收紧为 30 条 / 20 kb，把单请求算力预算压进可接受范围。
MAX_ALIGN_SEQS = 30        # max sequences to align (was 100; DoS cap, audit S5)
MAX_DISPLAY_BP = 20000     # Safety cap for extremely long genomes; normally displays full length; use Plotly zoom for details (was 30000; DoS cap, audit S5)

# ── Auto-design primers on conserved consensus（避免 Top-N hotspot）──
_HOTSPOT_FLANK = 15           # Top hotspot ±15bp 视为引物禁区
_CONSENSUS_MIN_FRAC = 0.90    # 位点主碱基占比 ≥90% 才落入共识，否则记 N


def _hotspot_consensus(aligned_seqs, variation_rates, top_pos,
                       flank=_HOTSPOT_FLANK, min_frac=_CONSENSUS_MIN_FRAC):
    """MSA → (共识序列, 掩码版, hotspot 索引集合)。

    共识：位点主碱基占比 ≥ min_frac 才落具体碱基，否则记 N；
    掩码：Top hotspot ±flank 一律记 N——primer3 不会在 N 上放引物，
    从源头保证引物结合区避开高变异位点。
    """
    nuc = ('A', 'C', 'G', 'T')
    L = len(variation_rates)
    cons = []
    for i in range(L):
        col = [s[i] for s in aligned_seqs if i < len(s)]
        counts = {b: col.count(b) for b in nuc}
        tot = sum(counts.values())
        if tot == 0:
            cons.append('N')
            continue
        base, k = max(counts.items(), key=lambda kv: kv[1])
        cons.append(base if k / tot >= min_frac else 'N')
    hotspot_set = {int(p) for p in top_pos}
    masked = list(cons)
    for p in hotspot_set:
        for j in range(max(0, p - flank), min(L, p + flank + 1)):
            masked[j] = 'N'
    return ''.join(cons), ''.join(masked), hotspot_set


def _gb_cds_features(ref_acc, selected_virus):
    """参考 accession 的 GenBank CDS 注释：[{start,end,strand,product}]（1-based 含端点）。

    注释文件在 data/genome_annotations/<ICTV 规范名>/<accession>.gb，物种目录名先经
    _profile_info 做 NCBI→ICTV 规范化（与 Genome Map 解析的是同一批 .gb）。
    """
    info = _profile_info(selected_virus) or {}
    canon = (info.get("Species_ICTV") or info.get("Species_NCBI") or selected_virus).strip()
    sp_dir = os.path.join(_GENOME_DIR, canon.replace("/", "_"))
    gbp = os.path.join(sp_dir, ref_acc + ".gb")
    if not os.path.exists(gbp):
        return []
    try:
        txt = open(gbp, encoding="utf-8", errors="replace").read()
    except Exception:
        return []
    feats = []
    for m in re.finditer(r'\n     CDS\s+([^\n]+)', txt):
        loc = m.group(1).strip()
        seg = txt[m.end():m.end() + 1500]
        nf = re.search(r'\n     [A-Za-z]', seg)
        if nf:
            seg = seg[:nf.start()]
        prodm = re.search(r'/product="([^"]*)"', seg, re.S)
        nums = re.findall(r'\d+', loc)
        if len(nums) < 2:
            continue
        feats.append({
            "start": int(nums[0]), "end": int(nums[-1]),
            "strand": -1 if "complement" in loc else 1,
            "product": re.sub(r"\s+", " ", prodm.group(1)) if prodm else "CDS",
        })
    return feats


def _primer3_on_template(template, n=10, pmin=150, pmax=800, is_viroid=False):
    """primer3 直接在（含 N 掩码的）模板上设计；参数与 src/tools/virus_primer/step2 对齐。"""
    import primer3
    self_any = 8 if is_viroid else 4
    self_end = 6 if is_viroid else 4
    res = primer3.design_primers(
        {'SEQUENCE_TEMPLATE': template},
        {'PRIMER_NUM_RETURN': max(20, n * 4),
         'PRIMER_PRODUCT_SIZE_RANGE': [[pmin, pmax]],
         'PRIMER_MIN_SIZE': 18, 'PRIMER_OPT_SIZE': 21, 'PRIMER_MAX_SIZE': 23,
         'PRIMER_MIN_TM': 52.0, 'PRIMER_OPT_TM': 60.0, 'PRIMER_MAX_TM': 63.0,
         'PRIMER_MIN_GC': 40.0, 'PRIMER_OPT_GC_PERCENT': 50.0, 'PRIMER_MAX_GC': 60.0,
         'PRIMER_PAIR_MAX_DIFF_TM': 3.0,
         'PRIMER_MAX_END_STABILITY': 9.0,
         'PRIMER_THERMODYNAMIC_OLIGO_ALIGNMENT': 1,
         'PRIMER_MAX_SELF_ANY': self_any, 'PRIMER_MAX_SELF_END': self_end,
         'PRIMER_PAIR_MAX_COMPL_ANY': 4, 'PRIMER_PAIR_MAX_COMPL_END': 4,
         'PRIMER_MAX_POLY_X': 4}
    )
    out = []
    for i in range(res.get('PRIMER_PAIR_NUM_RETURNED', 0)):
        f = res.get(f'PRIMER_LEFT_{i}_SEQUENCE', '')
        r = res.get(f'PRIMER_RIGHT_{i}_SEQUENCE', '')
        if not f or not r:
            continue
        ld = res.get(f'PRIMER_LEFT_{i}', (0, 0))
        rd = res.get(f'PRIMER_RIGHT_{i}', (0, 0))
        out.append({
            "Fwd_Seq": f, "Rev_Seq": r,
            "Fwd_Start": int(ld[0]),            # 0-based（模板坐标）
            "Rev_Start": int(rd[0]),            # 反向引物 5' 端的 0-based 坐标
            "Fwd_Len": len(f), "Rev_Len": len(r),
            "Fwd_Tm": round(res.get(f'PRIMER_LEFT_{i}_TM', 0), 1),
            "Rev_Tm": round(res.get(f'PRIMER_RIGHT_{i}_TM', 0), 1),
            "Product": int(res.get(f'PRIMER_PAIR_{i}_PRODUCT_SIZE', 0)),
            "Penalty": round(res.get(f'PRIMER_PAIR_{i}_PENALTY', 0), 2),
        })
    return out


@callback(
    Output("hotspot-primer-content", "children"),
    Input("design-hotspot-btn", "n_clicks"),
    [State("mutation-virus-select", "value"),
     State("records-table", "data")],
    prevent_initial_call=True,
)
def design_hotspot_primers(n, selected_virus, table_data):
    """在当前 MSA 的保守共识上自动设计 PCR 引物（Top 10 hotspot ±15bp 掩码）。"""
    if not n:
        return no_update
    if not selected_virus:
        return dmc.Alert("Pick a target species in “Select Target Species for MSA” above first.",
                         color="yellow", variant="light", mb="md")

    # 取序列：与上方两张图完全同源（表格优先，回退全库），再叠加注释参考基因组
    df_virus_accs = set()
    if table_data:
        df_table = pd.DataFrame(table_data)
        df_virus_accs = set(df_table[df_table['Organism'] == selected_virus]['Accession'].tolist())

    # MSA 纳入「同一物种的别名组」记录（NCBI 名 / ICTV 名 / isolate 拼写一并比对）
    group = _expand_organisms([selected_virus]) or {selected_virus}
    accs_all = list(df_virus_accs) if df_virus_accs else \
        df_global.loc[df_global['Organism'].isin(group), 'Accession'].tolist()

    # 参考 accession 优先选「有 GenBank 注释」的那条（全量候选里找，不只前 30）：
    # MSA 坐标系跟参考走，CDS 上下文（引物落在哪个基因、扩增子覆盖哪些 CDS）才有轨道可标。
    # canon 目录只解析一次——不要在逐 accession 的循环里反复扫 Ref.Info.tsv。
    info = _profile_info(selected_virus) or {}
    canon = (info.get("Species_ICTV") or info.get("Species_NCBI") or selected_virus).strip()
    gb_dir = os.path.join(_GENOME_DIR, canon.replace("/", "_"))

    def _acc_has_gb(a):
        return os.path.exists(os.path.join(gb_dir, a + ".gb"))

    # 参考基因组从注释目录里挑（优先挑「同时也在 DB 里」的 accession）；
    # 若该 accession 不在 DB（如 NC_028478），直接把 .gb 的基因组序列取来当 MSA 参考，
    # CDS 坐标天然与引物坐标对齐。
    ref_pick = None
    gb_ref_seq = None
    gb_files = sorted(glob.glob(os.path.join(gb_dir, "*.gb")))
    if gb_files:
        acc_set = set(accs_all)
        in_db = [os.path.splitext(os.path.basename(g))[0] for g in gb_files]
        in_db = [a for a in in_db if a in acc_set]
        ref_pick = in_db[0] if in_db else os.path.splitext(os.path.basename(gb_files[0]))[0]
        try:
            from Bio import SeqIO as _SeqIO
            gb_ref_seq = str(_SeqIO.read(os.path.join(gb_dir, ref_pick + ".gb"), "genbank").seq).upper()
        except Exception:
            gb_ref_seq = None

    # MSA 参考 = 注释基因组（可读时）；其余槽位给 DB 里的同物种序列
    accs = ([ref_pick] if ref_pick else []) + [a for a in accs_all if a != ref_pick]
    accs = accs[:MAX_ALIGN_SEQS]
    seq_map = SEQ_INDEX.get_many(accs)
    sequences = ([gb_ref_seq] if gb_ref_seq else []) + \
        [seq_map[a] for a in accs if seq_map.get(a) and a != ref_pick]
    sequences = [s for s in sequences if s and len(s) > 0]
    ref_acc = ref_pick or (accs[0] if accs else "")
    if len(sequences) < 2:
        return dmc.Alert(f"Only {len(sequences)} sequence(s) available for “{selected_virus}” — need at least 2 for a MSA.",
                         color="yellow", variant="light", mb="md")

    reference = sequences[0]
    try:
        aligned = align_to_reference(sequences, reference)
        freq_matrix, variation_rates = compute_alignment_matrices(aligned)
    except Exception as e:
        return dmc.Alert(f"Alignment failed: {e}", color="red", variant="light", mb="md")

    ref_len = len(reference)
    top_n = min(10, len(variation_rates))
    top_pos = [int(p) for p in np.argsort(variation_rates)[::-1][:top_n] if variation_rates[p] > 0]

    cons, masked, hotspot_set = _hotspot_consensus(aligned, variation_rates, top_pos)
    usable = sum(masked.count(b) for b in ('A', 'C', 'G', 'T'))
    is_viroid = ('viroid' in selected_virus.lower()) or ('satellite' in selected_virus.lower())

    try:
        pairs = _primer3_on_template(masked, n=10, pmin=150, pmax=800, is_viroid=is_viroid)
    except Exception as e:
        return dmc.Alert(f"primer3 design failed: {e}", color="red", variant="light", mb="md")
    if not pairs:
        return dmc.Alert(
            "No primer pair passed the filters on this conserved template "
            f"(reference {ref_acc or '?'} · {ref_len:,} bp · {len(sequences)} sequences · "
            f"consensus usable {usable:,} bp · {len(hotspot_set)} hotspots masked ±{_HOTSPOT_FLANK} bp). "
            "Try adjusting the year range (changes the MSA) or use the Primer Database tab.",
            color="yellow", variant="light", mb="md")

    # GenBank CDS 注释（参考 accession 的 .gb），把引物坐标对应到基因轨道
    cds_feats = _gb_cds_features(ref_acc, selected_virus)

    # 每对引物：基因组坐标 + 所在 CDS + 扩增子覆盖的 CDS；
    # 引物结合区由 N 掩码保证 0 hotspot，扩增子内部热点数供探针/分型参考
    def _cds_ctx(a0, a1, f_mid, r_mid):
        def which(mid):
            for f in cds_feats:
                if f["start"] <= mid <= f["end"]:
                    return f["product"]
            return "intergenic"
        parts = ["Fwd in %s" % which(f_mid), "Rev in %s" % which(r_mid)]
        covs = []
        for f in cds_feats:
            ov = min(a1, f["end"]) - max(a0, f["start"] - 1)
            if ov > 0:
                pct = round(ov * 100 / max(1, f["end"] - f["start"] + 1))
                covs.append("%s %d%%" % (f["product"][:34], pct))
        if covs:
            parts.append("amplicon covers: " + ", ".join(covs[:3]) + (" +%d more" % (len(covs) - 3) if len(covs) > 3 else ""))
        return " · ".join(parts)

    table_rows = []
    for i, p in enumerate(pairs, 1):
        a0, a1 = p["Fwd_Start"], p["Rev_Start"] + p["Rev_Len"]
        amp_hs = sum(1 for h in hotspot_set if a0 <= h < a1)
        f_mid = p["Fwd_Start"] + p["Fwd_Len"] // 2
        r_mid = p["Rev_Start"] + p["Rev_Len"] // 2
        table_rows.append({
            "#": i,
            "Forward (5'→3')": p["Fwd_Seq"],
            "Reverse (5'→3')": p["Rev_Seq"],
            "Fwd pos (nt)": "%d..%d" % (p["Fwd_Start"] + 1, p["Fwd_Start"] + p["Fwd_Len"]),
            "Rev pos (nt)": "%d..%d (R)" % (p["Rev_Start"] + 1, p["Rev_Start"] + p["Rev_Len"]),
            "Amplicon (nt)": "%d..%d" % (a0 + 1, a1),
            "CDS / annotation": _cds_ctx(a0, a1, f_mid, r_mid),
            "Tm F/R (°C)": "%.1f / %.1f" % (p["Fwd_Tm"], p["Rev_Tm"]),
            "Product (bp)": p["Product"],
            "Hotspots in amplicon": amp_hs,
            "Penalty": p["Penalty"],
        })

    summary = dmc.Group([
        dmc.Badge(f"{len(sequences)} seqs aligned", color="teal", variant="light"),
        dmc.Badge(f"reference {ref_acc} · {ref_len:,} bp", color="blue", variant="light"),
        dmc.Badge(f"consensus usable {usable:,} bp ({usable * 100 // max(1, ref_len)}%)", color="indigo", variant="light"),
        dmc.Badge(f"{len(hotspot_set)} hotspots masked (±{_HOTSPOT_FLANK} bp)", color="orange", variant="light"),
        dmc.Badge(f"{len(cds_feats)} CDS annotated" if cds_feats else "no CDS annotation for this reference",
                  color="cyan" if cds_feats else "gray", variant="light"),
        dmc.Badge("viroid relaxed params" if is_viroid else "standard params", color="gray", variant="light"),
    ], gap="xs", mb="sm")

    prim_table = dash_table.DataTable(
        data=table_rows,
        columns=[{"name": c, "id": c} for c in table_rows[0].keys()],
        style_table={'overflowX': 'auto'},
        style_cell={'fontFamily': 'Consolas, monospace', 'fontSize': '12px',
                    'padding': '6px', 'textAlign': 'left', 'whiteSpace': 'normal', 'height': 'auto'},
        style_header={'backgroundColor': '#f1f3f5', 'fontWeight': 'bold'},
        style_cell_conditional=[
            {'if': {'column_id': 'CDS / annotation'}, 'fontFamily': 'Inter, sans-serif', 'minWidth': '220px'},
        ] + [
            {'if': {'column_id': c}, 'fontFamily': 'Inter, sans-serif'} for c in ("Fwd pos (nt)", "Rev pos (nt)", "Amplicon (nt)")
        ],
        page_size=10,
    )
    return html.Div([
        summary,
        dmc.Text("Coordinates are on the MSA reference accession (%s), matching its GenBank CDS annotation. Primers bind only in conserved blocks (majority base ≥90%% across the MSA) and never overlap a Top-10 hotspot (±15 bp masked). “Hotspots in amplicon” = variable sites the product spans — relevant for probes / strain typing." % ref_acc,
                 size="xs", c="dimmed", mb="sm"),
        prim_table,
    ], className="hotspot-primer-result")


@callback(
    [Output("alignment-heatmap", "figure"),
     Output("variation-line-chart", "figure")],
    [Input("records-table", "data"),
     Input("mutation-virus-select", "value"),
     Input("main-tabs", "value")]
)
def render_genomic_plots(table_data, selected_virus, tab_value):
    # 懒加载守卫：不在 Variation 页时不做 MSA 比对（30 条序列对齐 + 矩阵，切换病毒时
    # 原本每次都在后台白算一遍）。打开 Variation 页时按需构建。
    if tab_value != "mutation":
        return no_update, no_update
    if not selected_virus:
        return go.Figure(), go.Figure()

    # 表格被截断到 TABLE_MAX_ROWS 行：若目标物种恰好不在截断表里，直接按物种名
    # 从全量数据取序列（回退），避免选了物种却出空图。
    df_virus_accs = set()
    if table_data:
        df_table = pd.DataFrame(table_data)
        df_virus_accs = set(df_table[df_table['Organism'] == selected_virus]['Accession'].tolist())

    # Sequences come from the FASTA index, not from df_global: only the handful needed for
    # this alignment is ever materialised.
    if df_virus_accs:
        accs = list(df_virus_accs)
    else:
        accs = df_global.loc[df_global['Organism'] == selected_virus, 'Accession'].tolist()
    # limit aligned sequences for rendering performance (before reading the FASTA)
    accs = accs[:MAX_ALIGN_SEQS]
    seq_map = SEQ_INDEX.get_many(accs)
    sequences = [seq_map[a] for a in accs if seq_map.get(a)]
    sequences = [seq for seq in sequences if seq and len(seq) > 0]

    if len(sequences) == 0:
        return go.Figure(), go.Figure()

    # Use first molecule as coordinate reference; apply Bio.Align coordinate mapping
    reference = sequences[0]
    aligned_seqs = align_to_reference(sequences, reference)
    
    # Frequency and mutation entropy calculation
    freq_matrix, variation_rates = compute_alignment_matrices(aligned_seqs)
    
    # Dynamic coordinate range: default to full reference length (safety truncation for extreme cases)
    ref_len = len(reference)
    display_len = min(ref_len, MAX_DISPLAY_BP)
    positions = list(range(1, display_len + 1))

    # Slice matrix and mutation rate to display range
    freq_display = freq_matrix[:, :display_len]
    var_display = variation_rates[:display_len]

    # 1. Base abundance heatmap (Plasma colormap distinguishes single-base from heterozygous sites)
    nucleotides = ['A', 'T', 'G', 'C']
    x_label = f"Alignment Reference Coordinate (nt, full length {ref_len} bp — drag to zoom)" if ref_len <= MAX_DISPLAY_BP else f"Alignment Reference Coordinate (first {MAX_DISPLAY_BP} / {ref_len} bp)"
    fig_heatmap = px.imshow(
        freq_display,
        y=nucleotides,
        x=positions,
        color_continuous_scale="Plasma",
        labels=dict(x=x_label, y="Base", color="Frequency"),
        aspect="auto"
    )
    fig_heatmap.update_layout(
        coloraxis_showscale=True,
        margin=dict(l=45, r=20, t=15, b=40),
        height=280,
        font=dict(family="Inter, sans-serif", size=10)
    )
    
    # 2. Mutation rate curve with Top 10 hotspot annotation
    sorted_indices = np.argsort(var_display)[::-1]
    top_n = min(10, len(sorted_indices))
    top_pos = sorted_indices[:top_n]
    top_rates = var_display[top_pos]
    
    fig_line = go.Figure()
    
    fig_line.add_trace(go.Scatter(
        x=positions,
        y=var_display,
        mode='lines',
        name='Polymorphism Rate',
        line=dict(color='#a01a1a', width=1.5)
    ))
    
    fig_line.add_trace(go.Scatter(
        x=top_pos + 1,
        y=top_rates,
        mode='markers',
        name=f'Key Hotspots (Top {top_n})',
        marker=dict(color='#fd7e14', size=8, symbol='triangle-down', line=dict(color='black', width=1))
    ))
    
    # Insert high-precision annotation arrows into chart
    for idx, pos in enumerate(top_pos):
        fig_line.add_annotation(
            x=pos + 1,
            y=top_rates[idx],
            text=f"{pos+1}nt",
            showarrow=True,
            arrowhead=2,
            ax=0,
            ay=-25,
            arrowcolor='black',
            font=dict(size=9, color='black', family="Inter, sans-serif")
        )
    
    info_text = f"{selected_virus[:40]}  |  {len(aligned_seqs)} sequences aligned  |  Reference {ref_len} bp"
    fig_line.update_layout(
        title=dict(text=info_text, font=dict(size=10, color='#555')),
        plot_bgcolor='white',
        paper_bgcolor='white',
        margin=dict(l=45, r=20, t=35, b=40),
        height=350,
        showlegend=True,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
        font=dict(family="Inter, sans-serif", size=10)
    )
    fig_line.update_yaxes(range=[-0.05, 1.15], showgrid=True, gridcolor='#f1f3f5', linecolor='#ced4da')
    fig_line.update_xaxes(showgrid=True, gridcolor='#f1f3f5', linecolor='#ced4da')
    
    return fig_heatmap, fig_line

@callback(
    [Output("download-dataframe-csv", "data"),
     Output("export-note", "children")],
    Input("export-btn", "n_clicks"),
    State("host-filter", "value"),
    State("country-select", "value"),
    State("category-filter", "value"),
    State("family-filter", "value"),
    State("virus-filter", "value"),
    State("completeness-filter", "value"),
    State("year-slider", "value"),
    State("year-source", "value"),
    State("filter-na", "checked"),
    State("global-q-committed", "data"),
    State("export-mode", "value"),
    prevent_initial_call=True
)
def export_table_csv(_n, host, countries, categories, families, viruses,
                     completeness, year_range, year_source, filter_na, global_q, export_mode):
    # 导出=服务端按当前左侧筛选重算全量行（_apply_filters 与 pipeline 共用同一份筛选
    # 语义），不受表格 1000 行截断影响；精简/全量只决定列集（默认精简）。
    if _n:
        fams = [families] if isinstance(families, str) else (families or [])
        df = _apply_filters(host, countries, categories, fams, viruses, completeness,
                            year_range, year_source, filter_na, q=global_q)
        if df.empty:
            return None, "Current filter matches no records — nothing to export."
        n_total = len(df)
        df = df.drop(columns=['_search_blob'], errors='ignore')
        if export_mode == "full":
            df_out = df
        else:
            df_out = df[[c for c in EXPORT_SLIM_COLS if c in df.columns]]
        if n_total > EXPORT_CSV_MAX_ROWS:
            df_out = df_out.head(EXPORT_CSV_MAX_ROWS)
            note = ("⚠ 筛选命中 %s 行，超出单次导出上限 %s 行：已导出前 %s 行；"
                    "整库级导出请用数据下载入口（data/site/）。"
                    % (format(n_total, ","), format(EXPORT_CSV_MAX_ROWS, ","),
                       format(EXPORT_CSV_MAX_ROWS, ",")))
        else:
            note = ("✓ 已导出全部 %s 行（%s）"
                    % (format(n_total, ","), "全量列" if export_mode == "full" else "精简列"))
        return dcc.send_data_frame(df_out.to_csv, "plantvirus_alignment_metadata.csv", index=False), note
    return None, no_update

@callback(
    Output("download-fasta", "data"),
    Output("export-note", "children", allow_duplicate=True),
    Input("export-fasta-btn", "n_clicks"),
    State("host-filter", "value"),
    State("country-select", "value"),
    State("category-filter", "value"),
    State("family-filter", "value"),
    State("virus-filter", "value"),
    State("completeness-filter", "value"),
    State("year-slider", "value"),
    State("year-source", "value"),
    State("filter-na", "checked"),
    State("global-q-committed", "data"),
    State("export-mode", "value"),
    prevent_initial_call=True
)
def export_table_fasta(_n, host, countries, categories, families, viruses,
                       completeness, year_range, year_source, filter_na, global_q, export_mode):
    # 同 CSV：服务端按当前筛选全量重算；精简头 = ">accession"，全量头 = 原始完整描述。
    if _n:
        fams = [families] if isinstance(families, str) else (families or [])
        df = _apply_filters(host, countries, categories, fams, viruses, completeness,
                            year_range, year_source, filter_na, q=global_q)
        accessions = [a for a in df['Accession'].tolist() if a]
        if not accessions:
            return None, "Current filter matches no records — nothing to export."
        slim = (export_mode != "full")
        hits = {a for a in accessions if a in SEQ_INDEX}
        wanted = sorted(hits, key=lambda a: SEQ_INDEX.offset[a][0])
        n_total = len(wanted)
        if n_total > EXPORT_FASTA_MAX_SEQS:
            wanted = wanted[:EXPORT_FASTA_MAX_SEQS]
            note = ("⚠ 筛选命中 %s 条序列，超出单次导出上限 %s 条：已导出前 %s 条；"
                    "整库级导出请改用数据下载入口（data/site/）。"
                    % (format(n_total, ","), format(EXPORT_FASTA_MAX_SEQS, ","),
                       format(EXPORT_FASTA_MAX_SEQS, ",")))
        else:
            note = ("✓ 已导出全部 %s 条序列（%s）"
                    % (format(n_total, ","), "原始完整头" if not slim else "简洁头"))
        import io
        fasta_io = io.StringIO()
        # Stream straight from the source FASTA in file order: one sequential pass, and records
        # outside the selection are skipped by offset lookup rather than parsed into SeqRecords.
        with open(DATA_FASTA, "rb") as src:
            for acc in wanted:
                start, length = SEQ_INDEX.offset[acc]
                src.seek(start)
                # Read the header line to recover the original description.
                header = src.readline().decode("ascii", "replace").strip()
                desc = header.split(None, 1)[1] if " " in header else ""
                seq_str = SEQ_INDEX.get(acc)
                if slim:
                    fasta_io.write(">%s\n" % acc)
                else:
                    fasta_io.write((">%s %s" % (acc, desc)).strip() + "\n")
                for i in range(0, len(seq_str), 80):
                    fasta_io.write(seq_str[i:i+80] + "\n")
        fasta_io.seek(0)
        return dcc.send_string(fasta_io.getvalue(), "plantvirus_sequences.fasta"), note
    return None, no_update



# ── Primer Database Panel ──────────────────────────────────────
def _primer_rows_for(names):
    """按物种名（含别名）从偏移索引取行；只读命中的那几十行，不扫全表。"""
    if not (os.path.exists(_PRIMER_TSV) and _PRIMER_HEADER):
        return []
    keys = []
    for n in names:
        k = (n or "").strip().lower()
        if k and k in _PRIMER_OFFSETS:
            keys.append(k)
    if not keys:
        return []
    want = set()
    for k in keys:
        want.update(_PRIMER_OFFSETS[k])
    rows = []
    with open(_PRIMER_TSV, "rb") as f:
        for off in sorted(want):
            f.seek(off)
            line = f.readline().decode("utf-8", "replace").rstrip("\r\n")
            cells = line.split("\t")
            rows.append({h: (cells[i] if i < len(cells) else "") for i, h in enumerate(_PRIMER_HEADER)})
    return rows


@callback(
    Output("primers-content", "children"),
    Input("primers-virus-select", "value"),
    Input("main-tabs", "value"),
)
def load_primers_panel(selected_virus, tab_value):
    # 懒加载守卫：不在 Primers 页时不构建面板
    if tab_value != "primers":
        return no_update
    if not _PRIMER_HEADER:
        return dmc.Alert("Primer data has not been synced yet.", color="yellow", variant="light", mb="md")
    try:
        if not selected_virus:
            # 旧行为是读全库前 500 行，完全忽略左侧筛选 —— 多物种检索时看起来
            # 像"引物页没跟着筛选走"。现在空选时只提示在上方覆盖表里选一个。
            return dmc.Text(
                "Pick a species in the selector above to see its primer pairs. "
                "The coverage table above lists every species in the current filter "
                "(pair counts are per species; primers are not designed across species).",
                size="sm", c="dimmed")
        # 名称别名（ICTV/通用名/缩写）都要试，库里的 Species 用 ICTV 名
        rows = _primer_rows_for(_lookup_names(selected_virus))
        if not rows:
            return dmc.Text("No primer records for %s in the primer database." % selected_virus, c="dimmed")
        primer_df = pd.DataFrame(rows)

        from urllib.parse import quote
        ictv_name = primer_df.iloc[0].get("Species", selected_virus or "")
        embed_url = "/species/%s" % quote(ictv_name) if ictv_name else None
        return [
            dmc.Text("%d primer pairs — %s" % (len(primer_df), ictv_name), fw=600, mb="sm"),
            dash_table.DataTable(
                data=primer_df.head(100).to_dict("records"),
                columns=[{"name": c, "id": c} for c in primer_df.columns],
                page_size=10,
                style_table={"overflowX": "auto"},
                style_cell={"fontSize": "12px", "padding": "6px"},
                style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"}
            ),
            dmc.Anchor("View Full Primer Details →", href=embed_url, target="_blank",
                       size="sm", c="blue", mt="md") if embed_url else None
        ]
    except Exception as e:
        return dmc.Alert("Primer data failed to load: %s" % e, color="red", variant="light")


# ── Host Range Panel ────────────────────────────────────────
def _host_section(selected_virus, host_range_path):
    """单个物种的宿主分布：属级条形图 + 属/种明细表。"""
    search_terms = _lookup_names(selected_virus)
    matched = []
    if os.path.exists(host_range_path):
        with open(host_range_path, encoding='utf-8') as f:
            for row in csv.DictReader(f, delimiter='\t'):
                if any(t in row.get('Species','').lower() for t in search_terms):
                    matched.append(row)
    if not matched:
        return [dmc.Text(f"No records found for {selected_virus}", c="dimmed")]
    # Count ALL hosts and group by genus -> species
    genus_species = defaultdict(Counter)
    for r in matched:
        for h in r.get('Host_List','').split(';'):
            h = h.strip()
            if not h: continue
            parts = h.split()
            genus = parts[0] if parts else h
            genus_species[genus][h] += 1
    genus_totals = {g: sum(sp.values()) for g, sp in genus_species.items()}
    genera_sorted = sorted(genus_totals.items(), key=lambda x: -x[1])

    # Bar chart - ALL genera
    fig = px.bar(x=[g[0] for g in genera_sorted], y=[g[1] for g in genera_sorted],
        labels={'x':'Host Genus', 'y':'Records'}, title=f"Host Genera of {selected_virus[:40]} ({len(genera_sorted)} genera)")
    fig.update_layout(margin=dict(l=10,r=10,t=40,b=10), height=350)
    fig.update_xaxes(tickfont=dict(size=10))

    # Genus table - one row per genus, species wrapped fully
    total_spp = sum(len(v) for v in genus_species.values())
    genus_rows = []
    for genus, total in genera_sorted:
        spp = genus_species[genus]
        sp_text = '; '.join(f"{s}({c})" for s, c in spp.most_common())
        genus_rows.append({'Host Genus': genus, 'Records': total, 'Host Species': sp_text})

    return [dcc.Graph(responsive=True, figure=fig, config={'displayModeBar': False, 'responsive': True}),
        dmc.Text(f"Host Genus Distribution ({len(genera_sorted)} genera, {total_spp} species)", fw=600, mb="xs", mt="md"),
        dash_table.DataTable(data=genus_rows,
            columns=[{"name": "Host Genus", "id": "Host Genus"}, {"name": "Records", "id": "Records"}, {"name": "Host Species", "id": "Host Species"}],
            page_size=20, style_table={'overflowX': 'auto'},
            style_cell={'fontSize':'12px','padding':'6px','whiteSpace':'normal','height':'auto'},
            style_header={'backgroundColor':'#f1f3f5','fontWeight':'bold'}
        ),
        dmc.Anchor("Open host-plant tree / 寄主植物树 →", href="/relations/?q=" + _urlq(selected_virus) + "#hosts",
                   size="sm", c="blue", mt="sm")]


# Relations & Evidence Panel (2026-11-17)
# 原 Hosts + Vectors 两面板合并为单 tab：一张统一关系表汇总四源记录。
def _doi_md(dois):
    out, seen = [], set()
    for d in dois or []:
        d = (d or "").strip()
        if not d or d in seen:
            continue
        seen.add(d)
        if d.startswith("http"):
            out.append("[link](%s)" % d)
        else:
            out.append("[%s](https://doi.org/%s)" % (d, d))
    return " · ".join(out) if out else "—"

def _relations_virus_block(virus, data_dir):
    rec = _vector_lookup(virus)
    rels = rec["relationships"] if rec else []
    lit = (rec.get("lit") or {}) if rec else {}
    lit_edges = lit.get("edges") or []
    genus_rows = {}
    host_range_path = os.path.join(data_dir, "host_analysis", "virus_host_range.tsv")
    if os.path.exists(host_range_path):
        terms = _lookup_names(virus)
        with open(host_range_path, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="	"):
                if not any(t in row.get("Species", "").lower() for t in terms):
                    continue
                dois = [d.strip() for d in (row.get("Evidence_DOI") or "").replace(";", " ").split() if d.strip()]
                for h in row.get("Host_List", "").split(";"):
                    h = h.strip()
                    if not h:
                        continue
                    parts = h.split()
                    genus = parts[0] if parts else h
                    g = genus_rows.setdefault(genus, {"records": 0, "species": Counter(), "dois": []})
                    g["records"] += 1
                    g["species"][h] += 1
                    g["dois"].extend(dois)

    vec_set = {r["vector"] for r in rels if r.get("vector")}
    for e in lit_edges:
        if e.get("relation") == "transmitted_by" and e.get("target"):
            vec_set.add(e["target"])
    host_lit = {e.get("target") for e in lit_edges if e.get("relation") == "infects_host" and e.get("target")}
    modes = {r.get("transmission_category") for r in rels if r.get("transmission_category")}
    stats = dmc.Group(mb="md", gap="md", style={"flexWrap": "wrap"}, children=[
        _vec_stat("Vectors · 媒介", len(vec_set), "teal"),
        _vec_stat("Transmission modes · 传播方式", len(modes), "indigo"),
        _vec_stat("Hosts (LIT) · 宿主文献", len(host_lit), "lime"),
        _vec_stat("Host genera (GenBank)", len(genus_rows), "gray"),
        _vec_stat("Literature edges · 文献边", len(lit_edges), "orange"),
    ])

    rows = []
    for r in rels:
        dois = list(r.get("doi_insect_all") or []) + list(r.get("doi_transmission_all") or [])
        detail = r.get("vector_family") or r.get("vector_order") or ""
        if r.get("host"):
            detail = (detail + " - " if detail else "") + "experimental host: " + r["host"]
        rows.append({
            "type": "🐛 Vector · VH",
            "name": r.get("vector") or "—",
            "mode": r.get("transmission_category") if r.get("transmission_category") not in (None, "", "Unknown") else (r.get("transmission_mode") or "Unknown"),
            "evidence": ("curated - " + ", ".join(r.get("evidence_statuses") or [])) if r.get("evidence_statuses") else "curated",
            "ref": _doi_md(dois),
            "detail": detail or "—",
        })

    for e in lit_edges:
        if e.get("relation") == "transmitted_by":
            rows.append({
                "type": "🐛 Vector · LIT",
                "name": e.get("target") or "—",
                "mode": "—",
                "evidence": "AI-mined - " + str(e.get("year") or "?") + " - " + str(e.get("n_papers") or 1) + " paper(s)",
                "ref": _doi_md([e.get("doi")]),
                "detail": e.get("evidence") or "—",
            })

    for e in lit_edges:
        if e.get("relation") == "infects_host":
            rows.append({
                "type": "🌿 Host · LIT",
                "name": e.get("target") or "—",
                "mode": "—",                "evidence": "AI-mined · " + str(e.get("year") or "?") + " · " + str(e.get("n_papers") or 1) + " paper(s)",
                "ref": _doi_md([e.get("doi")]),
                "detail": e.get("evidence") or "—",
            })
    for genus, g in sorted(genus_rows.items(), key=lambda kv: -kv[1]["records"]):
        spp = "; ".join("%s(%d)" % (sp, c) for sp, c in g["species"].most_common())
        rows.append({
            "type": "🌿 Host · GenBank",
            "name": genus,
            "mode": "—",
            "evidence": "GenBank co-occurrence · " + str(g["records"]) + " records",
            "ref": _doi_md(g["dois"]),
            "detail": spp or "—",
        })
    table = dash_table.DataTable(
        data=rows,
        columns=[
            {"name": "Type", "id": "type"},
            {"name": "Name", "id": "name"},
            {"name": "Transmission", "id": "mode"},
            {"name": "Evidence", "id": "evidence"},
            {"name": "Reference (DOI)", "id": "ref", "presentation": "markdown"},
            {"name": "Detail", "id": "detail"},
        ],
        page_size=15, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"fontSize": "12px", "padding": "6px", "textAlign": "left",
                    "fontFamily": "Inter, sans-serif", "maxWidth": "300px",
                    "whiteSpace": "normal", "height": "auto"},
        style_cell_conditional=[
            {"if": {"column_id": "type"}, "maxWidth": "110px"},
            {"if": {"column_id": "ref"}, "maxWidth": "200px"},
        ],
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
        markdown_options={"link_target": "_blank"},
    )
    return [
        stats,
        dmc.Group(justify="space-between", align="center", mb="xs", children=[
            dmc.Title("Unified relations table / 统一关系表", order=5),
            dmc.Group(gap="xs", children=[
                dmc.Anchor("Full vector DB (/vector/) →", href="/vector/", target="_blank", size="sm", c="blue"),
                dmc.Anchor("Host tree (/relations/#hosts) →", href="/relations/#hosts", target="_blank", size="sm", c="blue"),
            ]),
        ]),
        table,
    ]
@callback(
    Output("host-content", "children"),
    Input("host-virus-select", "value"),
)
def load_host_panel(selected_viruses):
    """Hosts Tab：逐物种渲染属级条形图 + 属/种明细表（原版呈现，懒加载）。"""
    import config
    data_dir = os.path.dirname(config.PIPELINE_OUTPUTS.get("full_tsv", ""))
    host_range_path = os.path.join(data_dir, "host_analysis", "virus_host_range.tsv")
    host_summary_path = os.path.join(data_dir, "host_analysis", "virus_host_range_summary.tsv")
    host_freq_path = os.path.join(data_dir, "host_analysis", "host_frequency.tsv")
    if not os.path.exists(host_summary_path):
        return dmc.Alert("Host data has not been synced yet.", color="yellow", variant="light", mb="md")
    if isinstance(selected_viruses, str):
        selected_viruses = [selected_viruses]
    selected_viruses = [v for v in (selected_viruses or []) if v]
    try:
        if selected_viruses:
            out = []
            for i, sv in enumerate(selected_viruses):
                if i:
                    out.append(dmc.Divider(label=sv, labelPosition="center", my="lg"))
                out.extend(_host_section(sv, host_range_path))
            return out
        else:
            hdf = pd.read_csv(host_summary_path, sep='\t')
            # Quick stats
            stats = ""
            if os.path.exists(host_freq_path):
                ff = pd.read_csv(host_freq_path, sep='\t', nrows=3)
                stats = f"Top hosts: {ff.iloc[0]['Host']} ({ff.iloc[0]['Count']}), {ff.iloc[1]['Host']} ({ff.iloc[1]['Count']})"
            return [
                dmc.Text(stats, size="sm", c="dimmed", mb="sm") if stats else None,
                dmc.Text(f"Host Range by Family ({len(hdf)} families)", fw=600, mb="xs"),
                dash_table.DataTable(data=hdf.head(30).to_dict('records'),
                    columns=[{"name": c, "id": c} for c in hdf.columns],
                    page_size=15, style_table={'overflowX': 'auto'},
                    style_cell={'fontSize':'12px','padding':'6px','maxWidth':'350px','overflow':'hidden','textOverflow':'ellipsis'},
                    style_header={'backgroundColor':'#f1f3f5','fontWeight':'bold'})
            ]
    except Exception as e:
        return dmc.Alert(f"Host data failed to load: {e}", color="red", variant="light")


# ── Vector Transmission Panel ────────────────────────────────────────
@callback(
    Output("vector-content", "children"),
    [Input("filtered-virus-counts", "data"),
     Input("vector-virus-select", "value")],
)
def load_vector_panel(virus_counts, selected_viruses):
    """Vectors Tab：原版呈现——关系三元组明细表 + Sankey 传播网络（懒加载）。"""
    if not VECTOR_DB:
        return dmc.Alert("Vector data not loaded (virus_vector_merged.json missing; run build_vector_db.py first).",
                         color="yellow", variant="light")
    if not virus_counts:
        return dmc.Text("Set filters on the left — charts update automatically.", c="dimmed")

    # 用全量筛选结果（非 5000 行截断表）取物种，避免选中物种不在截断表里时无内容
    organisms = sorted({str(v) for v, _ in virus_counts})
    # 展示层多选：只保留被选中的物种（空选 = 全部，避免清空后无内容）
    if selected_viruses:
        _sel = set(selected_viruses)
        organisms = [o for o in organisms if o in _sel]
    matched = {}
    for org in organisms:
        rec = _vector_lookup(org)
        if rec:
            matched[rec["canonical_name"]] = rec

    n_total, n_matched = len(organisms), len(matched)

    # Route summary: the Schematic Atlas transmission panel, now inside Explorer.
    _route_counts = Counter()
    for _rec in matched.values():
        for _route in _vector_routes(_rec):
            _route_counts[_route] += 1
    _route_rows = sorted(_route_counts.items(), key=lambda kv: (kv[1], kv[0]))
    if _route_rows:
        _route_cards = [
            dmc.Card(
                withBorder=True, shadow="xs", p="sm", radius="md",
                children=[
                    dmc.Text(label, size="sm", fw=600),
                    dmc.Text("%d species" % int(count), size="xs", c="dimmed"),
                ],
            )
            for label, count in sorted(_route_rows, key=lambda kv: (-kv[1], kv[0]))
        ]
        route_block = [
            dmc.Title("(1) Transmission Routes (species count)", order=5),
            dmc.Text("Number of matched species with each route, from virus_vector_merged.json; "
                     "route presence, not prevalence. Literature-only vector evidence: "
                     "/relations/?tab=vector.", size="xs", c="dimmed", mb="xs"),
            dmc.SimpleGrid(
                cols={"base": 2, "sm": 3, "md": 4, "lg": 5},
                spacing="sm", children=_route_cards,
            ),
            dmc.Space(h="lg"),
        ]
    else:
        route_block = [dmc.Alert(
            "No transmission-route terms for the matched species in virus_vector_merged.json.",
            color="blue", variant="light", mb="md")]

    # Summary statistics (always shown)
    coverage = dmc.Group(mb="md", gap="md", children=[
        _vec_stat("Filtered Species", n_total, "gray"),
        _vec_stat("With Vector Records", n_matched, "teal"),
        _vec_stat("Relationship Triplets", sum(len(v["relationships"]) for v in matched.values()), "indigo"),
    ])

    if n_matched == 0:
        return [coverage, dmc.Alert(
            "No vector transmission records found for the current filter range "
            "(expected for viroids/non-arthropod-borne genera). "
            "Try filtering for vector-borne families (e.g. Geminiviridae, Luteoviridae, Tospoviridae) and refresh.",
            color="blue", variant="light")]

    # Expand focal relationships (detail table/transmission mode based on focal virus only)
    rels = []
    for rec in matched.values():
        for r in rec["relationships"]:
            rels.append((rec["canonical_name"], r, rec))

    if not rels:
        return [coverage] + route_block + [dmc.Alert(
            "No structured vector-host triplets available for matched species "
            "(WUR literature-level data may exist). Check /vector/ independent for literature evidence.", color="blue", variant="light")]

    focus_names = set(matched.keys())

    # Sankey 背景扩展：锚定焦点病毒的媒介物种，把同媒介的其他病毒拉进来做背景，
    # 焦点病毒高亮，单病毒场景图不至于稀疏
    focus_vectors = {r["vector"] for _, r, _ in rels if r["vector"]}
    sankey_rels = list(rels)
    if focus_vectors:
        for cn, rec in VECTOR_DB.items():
            if cn in focus_names:
                continue
            for r in rec["relationships"]:
                if r["vector"] in focus_vectors:
                    sankey_rels.append((cn, r, rec))

    # (2) Sankey: Virus → Vector Order → Host（焦点红色，背景蓝色）
    sankey = dcc.Graph(responsive=True, figure=_build_vector_sankey(sankey_rels, focus_names),
                       config={"displayModeBar": False, "responsive": True}, style={"height": "480px"})

    # ① 关系明细表（含 /virus/ 链接与来源）
    from urllib.parse import quote
    rows = []
    for cname, r, rec in rels:
        src = "＋".join(rec["sources"])
        rows.append({
            "virus": f"[{cname}](/virus/{quote(cname)})",
            "vector_order": r["vector_order"] or "—",
            "vector": r["vector"] or "—",
            "host": r["host"] or "—",
            "transmission": r["transmission_category"] if r["transmission_category"] != "Unknown" else (r["transmission_mode"] or "—"),
            "source": src,
        })
    rows.sort(key=lambda x: (x["virus"].lower(), x["vector_order"]))
    table = dash_table.DataTable(
        data=rows,
        columns=[{"name": "Virus", "id": "virus", "presentation": "markdown"},
            {"name": "Vector Order", "id": "vector_order"},
            {"name": "Vector", "id": "vector"},
            {"name": "Host", "id": "host"},
            {"name": "Transmission Mode", "id": "transmission"},
            {"name": "Source", "id": "source"},
        ],
        page_size=15, sort_action="native", filter_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"fontSize": "12px", "padding": "6px", "textAlign": "left",
                    "fontFamily": "Inter, sans-serif", "maxWidth": "260px",
                    "whiteSpace": "normal", "height": "auto"},
        style_header={"backgroundColor": "#f1f3f5", "fontWeight": "bold"},
        markdown_options={"link_target": "_blank"},
    )

    return [
        coverage,
    ] + route_block + [
        dmc.Group(justify="space-between", align="center", mb="xs", children=[
            dmc.Title("(2) Vector-Host Relationship Details", order=5),
            dmc.Anchor("Open Full Vector Database (/vector/) →", href="/vector/", target="_blank", size="sm", c="blue"),
        ]),
        table,
        dmc.Space(h="lg"),
        dmc.Title("(3) Transmission Network: Virus → Vector Species → Host", order=5, mb="xs"),
        dmc.Text("Focal virus (red) placed within its vector ecological network. "
                 "Other viruses sharing the same vector species shown as background (blue). "
                 "Link width = record count. Nodes truncated by abundance when too many; focal virus always preserved.",
                 size="xs", c="dimmed", mb="xs"),
        sankey,
    ]


def _vec_stat(label, value, color):
    return dmc.Card(withBorder=True, shadow="xs", p="sm", radius="md", children=[
        dmc.Text(label, size="xs", c="dimmed"),
        dmc.Title(f"{value:,}", order=3, c=color),
    ])


# ── 展示层物种选择器（Trends / Profile / Host / Vector）────────────────────────
# 左栏 Target Virus Species 负责「筛数据」；这里四个多选框只负责「显示哪些」。
# 统一行为：默认 = 当前筛选结果里最丰富（记录数最多）的物种；筛选变化时同步刷新；
# 若原选择仍在新结果里则保留，否则回落到最丰富。仅 1 个物种时自然就等于它。
def _ordered_organism_counts(table_data):
    """按记录数降序返回 [(species, count)]；同数按名称排序以保证确定性。
    入参兼容两种形态：表格记录列表（含 Organism 键）或 [[species, count], ...] 计数列表。"""
    if table_data and isinstance(table_data[0], (list, tuple)):
        return [(str(v), int(c)) for v, c in table_data]
    cnt = Counter(r.get("Organism", "") for r in (table_data or []) if r.get("Organism"))
    return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))


def _pick_display_default(ordered, current=None, valid=None):
    """展示选择器的默认值 = 当前筛选结果里最丰富（记录数最多）的物种。
    每次筛选变化都重置到该默认值（筛选已即时生效，无需点按钮）；
    valid 用于 Profile：只在「参考库里有 Profile」的物种里挑最丰富的一个。"""
    for v, _ in ordered:
        if valid is None or v in valid:
            return [v]
    return []


@callback(
    [Output("trends-virus-select", "data"),
     Output("trends-virus-select", "value"),
     Output("profile-select", "data"),
     Output("profile-select", "value", allow_duplicate=True),
     Output("host-virus-select", "data"),
     Output("host-virus-select", "value"),
     Output("vector-virus-select", "data"),
     Output("vector-virus-select", "value"),
     Output("primers-virus-select", "data"),
     Output("primers-virus-select", "value"),
     Output("ai-virus-select", "data"),
     Output("ai-virus-select", "value")],
    Input("filtered-virus-counts", "data"),
    Input("url", "search"),
    # 左侧主筛选选中具体物种时，各模块必须跟着它走 —— 这正是「检索后模块不联动」的症结：
    # 旧实现每次重算都把展示选择器重置成「记录数最多的物种」，用户在上方筛了某个病毒，
    # 下面各 Tab 却仍然显示另一个，看起来就是"没关联"。
    State("virus-filter", "value"),
    # 以下 State 仅用于和 filter-signature 比对，识别乱序到达的过期响应
    State("host-filter", "value"),
    State("country-select", "value"),
    State("category-filter", "value"),
    State("family-filter", "value"),
    State("completeness-filter", "value"),
    State("year-slider", "value"),
    State("year-source", "value"),
    State("filter-na", "checked"),
    State("global-q-committed", "data"),
    State("filter-signature", "data"),
    prevent_initial_call=True,
)
def sync_display_virus_selectors(virus_counts, search, focused_viruses,
                                 host, countries, categories, families,
                                 completeness, year_range, year_source, filter_na,
                                 global_q, used_signature):
    # 过期响应：它携带的筛选条件已不是当前值（快速连点/慢回调乱序），
    # 直接 no_update，避免把展示选择器覆盖回旧默认值（如 Citrus tristeza）。
    _cur_fams = [families] if isinstance(families, str) else (families or [])
    current_signature = _filter_signature(host, countries, categories, _cur_fams,
                                          focused_viruses, completeness,
                                          year_range, year_source, filter_na, global_q)
    if used_signature != current_signature:
        return tuple(no_update for _ in range(12))

    ordered = _ordered_organism_counts(virus_counts)
    if not ordered:
        return [], [], [], [], [], [], [], [], [], [], [], None
    opts = [{"value": v, "label": "%s (%s)" % (v, format(c, ","))} for v, c in ordered]
    # Profile 只列参考库里确实有 Profile 的物种（NCBI 名 / ICTV 名均可命中）
    p_opts = [o for o in opts if _has_profile(o["value"])]
    p_valid = {o["value"] for o in p_opts}
    # 深链 ?profile=<物种> 优先于「最丰富物种」默认值：selector 每次同步都检查 URL，
    # 否则首载 filter 链路完成后的这次同步会把深链物种覆盖回默认值
    from urllib.parse import parse_qs, unquote
    req = None
    if search:
        req = parse_qs(search.lstrip("?")).get("profile", [None])[0]
        if req:
            req = unquote(req)
            if not _has_profile(req):
                req = None
    if req:
        p_default = [req]
        if req not in p_valid:
            p_opts = p_opts + [{"value": req, "label": req}]
    else:
        p_default = _pick_display_default(ordered, valid=p_valid)

    # 左侧选了具体物种 → 全模块统一显示这些物种（并集内仍保留在结果里的那些）；
    # 左侧没选（= 全部物种）→ 回落到「记录数最多」的默认值。
    avail = {v for v, _ in ordered}
    focused = [v for v in (focused_viruses or []) if v in avail]
    if focused:
        common_default = focused
        if req is None:
            p_default = [v for v in focused if v in p_valid] or p_default
    else:
        common_default = _pick_display_default(ordered)

    # AI Summary 深链：?ai=<物种> 优先（次选 ?profile= / 左侧筛选 / 最丰富默认），
    # 未命中任何物种时回落。AI 选择器是单选。
    ai_opts = opts
    ai_req = None
    if search:
        ai_req = parse_qs(search.lstrip("?")).get("ai", [None])[0]
        if ai_req:
            ai_req = unquote(ai_req)
    if not (ai_req and ai_req in avail):
        ai_req = (p_default or common_default or [None])[0]
    ai_default = ai_req or None  # 单选 Select：空值给 None（[] 会被 Mantine 当非法值）

    # Primers 是单选，且只列「引物库里确实有记录」的物种 —— 否则用户选了却看到「无记录」。
    primer_opts = [o for o in opts
                   if any(k in _PRIMER_OFFSETS for k in _lookup_names(o["value"]))]
    # 多选时取第一个有引物记录的；都没有则留空（显示全部前 500 行）
    primer_default = None
    for v in common_default:
        if any(k in _PRIMER_OFFSETS for k in _lookup_names(v)):
            primer_default = v
            break

    return (opts, common_default,
            p_opts, p_default,
            opts, common_default,
            opts, common_default,
            primer_opts, primer_default,
            ai_opts, ai_default)


@callback(
    Output("ai-summary-content", "children"),
    Input("ai-summary-btn", "n_clicks"),
    Input("main-tabs", "value"),
    Input("ai-virus-select", "value"),
    State("ai-summary-lang", "value"),
    State("ai-summary-refresh", "checked"),
    prevent_initial_call=True,
)
def generate_ai_summary(_n_clicks, tab_value, sp_selected, lang, refresh):
    """AI Summary 的三个触发入口（都只在 AI Tab 上起作用）：
    1) 点 Generate 按钮：查询（Regenerate 打开时绕过缓存）；
    2) 切到 AI Tab：命中缓存立即回显，未命中自动生成一次；
    3) 在 AI Tab 上换物种：同上（筛选链同步默认物种时，因不在 AI Tab 而直接跳过）。
    物种未就绪（筛选链还在加载、value=None）一律 no_update，绝不弹误导性警告。"""
    from dash import callback_context
    trig = {t["prop_id"] for t in callback_context.triggered if t.get("value") is not None}
    on_ai_tab = tab_value == "ai"
    tab_opened = "main-tabs.value" in trig and on_ai_tab
    species_changed = "ai-virus-select.value" in trig
    btn_clicked = bool(trig & {"ai-summary-btn.n_clicks"})
    if not (btn_clicked or tab_opened or (species_changed and on_ai_tab)):
        return no_update
    sp = (sp_selected or "").strip() if isinstance(sp_selected, str) else None
    if not sp:
        return no_update
    lang = "en" if lang == "en" else "zh"
    key = (sp.lower(), lang, _AI_SUMMARY_CACHE_VER)
    hit = _AI_SUMMARY_CACHE.get(key)
    cached = hit is not None and time.time() - hit[0] < _AI_SUMMARY_TTL
    if cached and not (btn_clicked and bool(refresh)):
        return _ai_summary_view(sp, hit[1], lang)
    data, err = _ai_summary_query(sp, lang, bool(refresh) if btn_clicked else False)
    if err:
        return dmc.Alert("AI summary unavailable: %s" % err, color="red", variant="light")
    return _ai_summary_view(sp, data, lang)


@callback(
    Output("ai-summary-btn", "disabled"),
    Input("ai-virus-select", "value"),
)
def ai_toggle_generate_btn(sp):
    """物种未就绪时禁用 Generate，杜绝「点了却提示先选物种」的困惑。"""
    return not (sp and str(sp).strip())


# ── AI Summary：快捷跳转 / 外链 / 导出 / 复制 / 深链开 Tab ────────────────────
@callback(
    Output("main-tabs", "value", allow_duplicate=True),
    Output("profile-select", "value", allow_duplicate=True),
    Output("trends-virus-select", "value", allow_duplicate=True),
    Output("mutation-virus-select", "value", allow_duplicate=True),
    Output("primers-virus-select", "value", allow_duplicate=True),
    Output("host-virus-select", "value", allow_duplicate=True),
    Output("vector-virus-select", "value", allow_duplicate=True),
    [Input("jump-ai-profile", "n_clicks"),
     Input("jump-ai-table", "n_clicks"),
     Input("jump-ai-trends", "n_clicks"),
     Input("jump-ai-mutation", "n_clicks"),
     Input("jump-ai-primers", "n_clicks"),
     Input("jump-ai-hosts", "n_clicks"),
     Input("jump-ai-vectors", "n_clicks")],
    State("ai-virus-select", "value"),
    State("profile-select", "data"),
    State("trends-virus-select", "data"),
    State("mutation-virus-select", "data"),
    State("primers-virus-select", "data"),
    State("host-virus-select", "data"),
    State("vector-virus-select", "data"),
    prevent_initial_call=True,
)
def ai_jump_to_tab(_n_profile, _n_table, _n_trends, _n_mut, _n_primers,
                   _n_hosts, _n_vectors, sp,
                   prof_data, trends_data, mut_data, primer_data,
                   host_data, vector_data):
    """AI 面板跳转到其他模块 Tab，并把目标模块的物种选择器同步成 AI 面板
    当前物种（仅当该物种在目标模块候选里时才覆盖，否则保持模块默认）。
    Data Tab 是纯筛选表格、无物种选择器；Symptoms 是外链不经过本回调。"""
    from dash import callback_context
    trig = callback_context.triggered[0]["prop_id"].split(".")[0] if callback_context.triggered else ""
    tab = {"jump-ai-profile": "profile", "jump-ai-table": "table",
           "jump-ai-trends": "trends", "jump-ai-mutation": "mutation",
           "jump-ai-primers": "primers", "jump-ai-hosts": "host",
           "jump-ai-vectors": "vector"}.get(trig)
    if tab is None:
        return tuple(no_update for _ in range(7))
    sp = (sp or "") if isinstance(sp, str) else ""
    _MULTI = {"profile", "trends", "mutation", "host", "vector"}

    def pick(data):
        opts = {o["value"] for o in (data or [])}
        if not sp or sp not in opts:
            return no_update
        return [sp] if tab in _MULTI else sp

    return (tab,
            pick(prof_data) if tab == "profile" else no_update,
            pick(trends_data) if tab == "trends" else no_update,
            pick(mut_data) if tab == "mutation" else no_update,
            pick(primer_data) if tab == "primers" else no_update,
            pick(host_data) if tab == "host" else no_update,
            pick(vector_data) if tab == "vector" else no_update)


@callback(
    Output("ai-quick-links", "children"),
    Output("jump-ai-symptoms", "href"),
    Input("ai-virus-select", "value"),
    State("ai-summary-lang", "value"),
)
def ai_update_quick_links(sp, lang):
    if not sp or not str(sp).strip():
        return no_update, no_update
    sp = str(sp).strip()
    sym_href = "/photos/?q=" + _urlq(sp)
    return _ai_quick_links(sp, "en" if lang == "en" else "zh"), sym_href


@callback(
    Output("ai-summary-dl", "data"),
    Input("ai-dl-btn", "n_clicks"),
    State("ai-virus-select", "value"),
    State("ai-summary-lang", "value"),
    prevent_initial_call=True,
)
def ai_download_summary(_n, sp, lang):
    sp = (sp or "").strip() if isinstance(sp, str) else ""
    if not sp:
        return no_update
    lang = "en" if lang == "en" else "zh"
    key = (sp.lower(), lang, _AI_SUMMARY_CACHE_VER)
    hit = _AI_SUMMARY_CACHE.get(key)
    if hit and time.time() - hit[0] < _AI_SUMMARY_TTL:
        md = _ai_summary_markdown(sp, lang, hit[1])
    else:
        data, err = _ai_summary_query(sp, lang, False)
        if err:
            return no_update
        md = _ai_summary_markdown(sp, lang, data)
    return dcc.send_string(md, filename="ai_summary_%s.md" % sp.replace(" ", "_"), mime_type="text/markdown")


app.clientside_callback(
    """
    function(search) {
        if (!search) return window.dash_clientside.no_update;
        const p = new URLSearchParams(search.replace(/^\\?/, ''));
        const ai = p.get('ai');
        if (ai || p.get('tab') === 'ai') {
            const q = ai ? ('?q=' + encodeURIComponent(ai)) : '';
            window.location.replace('/viruspage/' + q + '#ai');
        }
        return window.dash_clientside.no_update;
    }
    """,
    Output("ai-redirect-dummy", "children"),
    Input("url", "search"),
)


app.clientside_callback(
    """
    function(v) {
        const s = Array.isArray(v) && v.length ? v[0] : '';
        return '/viruspage/' + (s ? '?q=' + encodeURIComponent(s) : '');
    }
    """,
    Output("profile-open-full", "href"),
    Input("profile-select", "value"),
)


app.clientside_callback(
    """
    function(n) {
        if (!n) { return ""; }
        const el = document.getElementById('ai-summary-content');
        if (!el) { return "nothing to copy"; }
        const text = el.innerText || el.textContent || "";
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text);
        } else {
            const ta = document.createElement('textarea');
            ta.value = text; document.body.appendChild(ta);
            ta.select(); document.execCommand('copy'); document.body.removeChild(ta);
        }
        return "copied ✓";
    }
    """,
    Output("ai-copy-status", "children"),
    Input("ai-copy-btn", "n_clicks"),
    prevent_initial_call=True,
)


@callback(
    Output("profile-content", "children"),
    Input("profile-select", "value"),
    Input("main-tabs", "value"),
)
def load_profile_panel(names, tab_value):
    # 懒加载守卫：不在 Profile 页时不构建面板（build_profile 要解析最多 80 个 .gb，
    # 原本每次切换病毒都在后台白算一遍）。打开 Profile 页时按需构建。
    if tab_value != "profile":
        return no_update
    if isinstance(names, str):
        names = [names]
    names = [n for n in (names or []) if n]
    if not names:
        return dmc.Text("Please select a virus species above (defaults to the most abundant in the current filter).",
                        size="sm", c="dimmed")
    out = []
    for i, name in enumerate(names):
        if i:
            out.append(dmc.Divider(label=name, labelPosition="center", my="lg"))
        try:
            out.extend(build_profile(name))
        except Exception as e:
            out.append(dmc.Alert(f"Profile failed to load ({name}): {e}", color="red", variant="light"))
    return out


def _build_vector_sankey(rels, focus_names, max_viruses=22, max_hosts=25):
    """Build 3-layer Sankey: Virus → Vector Species → Host.

    focus_names viruses = focal (red highlight, priority retention, darker links);
    others = background viruses sharing same vector species (blue).
    Truncate by record count when too many nodes; focal virus always preserved.
    """
    vv = Counter()   # (virus, vector_species)
    vh = Counter()   # (vector_species, host)
    virus_tot, host_tot = Counter(), Counter()
    for cname, r, _ in rels:
        vec = r["vector"] or "Unknown"
        host = r["host"] or "Unknown"
        vv[(cname, vec)] += 1
        vh[(vec, host)] += 1
        virus_tot[cname] += 1
        host_tot[host] += 1

    # Focal viruses prioritized; remaining slots filled by background viruses by record count
    keep_v = set(sorted((v for v in virus_tot if v in focus_names),
                        key=lambda v: -virus_tot[v])[:max_viruses])
    for v, _ in virus_tot.most_common():
        if len(keep_v) >= max_viruses:
            break
        keep_v.add(v)

    vv = {k: c for k, c in vv.items() if k[0] in keep_v}
    kept_vecs = {k[1] for k in vv}                        # keep only focal vector species
    keep_h = {h for h, _ in host_tot.most_common(max_hosts)}
    vh = {k: c for k, c in vh.items() if k[0] in kept_vecs and k[1] in keep_h}

    viruses = sorted({k[0] for k in vv})
    vectors = sorted(kept_vecs | {k[0] for k in vh})
    hosts = sorted({k[1] for k in vh})
    labels = viruses + vectors + hosts
    idx = {name: i for i, name in enumerate(labels)}
    colors = ([("#e03131" if v in focus_names else "#4c6ef5") for v in viruses]
              + ["#12b886"] * len(vectors) + ["#f59f00"] * len(hosts))

    src, tgt, val, lcolor = [], [], [], []
    for (v, vec), c in vv.items():
        src.append(idx[v]); tgt.append(idx[vec]); val.append(c)
        lcolor.append("rgba(224,49,49,0.45)" if v in focus_names else "rgba(150,150,150,0.22)")
    for (vec, h), c in vh.items():
        if vec in idx and h in idx:
            src.append(idx[vec]); tgt.append(idx[h]); val.append(c)
            lcolor.append("rgba(245,159,0,0.30)")

    fig = go.Figure(go.Sankey(
        arrangement="snap",
        node=dict(label=labels, color=colors, pad=11, thickness=14,
                  line=dict(color="rgba(0,0,0,0.15)", width=0.5)),
        link=dict(source=src, target=tgt, value=val, color=lcolor),
    ))
    n_focus = sum(1 for v in viruses if v in focus_names)
    n_ctx = len(viruses) - n_focus
    subtitle = f"Focal virus (red) {n_focus} · Same-vector virus (blue) {n_ctx} · Vector species {len(vectors)} · Hosts {len(hosts)}"
    if len(virus_tot) > len(viruses) or len(host_tot) > max_hosts:
        subtitle += " (truncated by record count)"
    fig.update_layout(margin=dict(l=6, r=6, t=6, b=6), font=dict(size=10),
                      title=dict(text=subtitle, font=dict(size=10, color="#888")))
    return fig



# ── 深链兼容: /explorer/?profile=<物种>（/virus/<物种> 重定向而来）──
# （原「📋 Virus Profiles (filtered)」跳转按钮已删：Virus Profile 自 2026-10-11 起为默认标签，按钮冗余）
@callback(
    Output("main-tabs", "value", allow_duplicate=True),
    Output("profile-select", "value", allow_duplicate=True),
    Input("url", "search"),
    # "initial_duplicate"：首载触发（否则 ?profile= 硬加载不生效），同时满足 allow_duplicate 的约束
    prevent_initial_call="initial_duplicate",
)
def parse_profile_deeplink(search):
    from urllib.parse import parse_qs, unquote
    if not search:
        return no_update, no_update
    sp = parse_qs(search.lstrip("?")).get("profile", [None])[0]
    if not sp:
        return no_update, no_update
    sp = unquote(sp)
    if not _has_profile(sp):
        return no_update, no_update
    return "profile", [sp]


# ── 侧边栏收起/展开（纯客户端切换，零服务端往返）──
#    点 Search & Filters 右上 ❮ 收起：sidebar-pane 隐藏、左侧窄条 rail 显示；
#    点 rail 上的 ❯ 展开。状态写入 sidebar-collapsed store，页面内导航不丢，
#    刷新回到展开态（与布局注释约定一致）。
app.clientside_callback(
    """
    function(nCollapse, nExpand, collapsed) {
        const ctx = dash_clientside.callback_context;
        const trig = ctx.triggered.map(t => t.prop_id.split('.')[0]);
        let next;
        if (trig.includes('sidebar-collapse-btn')) next = true;
        else if (trig.includes('sidebar-expand-btn')) next = false;
        else next = Boolean(collapsed);
        const paneStyle = next
            ? {"display": "none"}
            : {"width": "340px", "flexShrink": "0", "minWidth": "0"};
        const railStyle = next
            ? {"display": "flex", "flexDirection": "column", "alignItems": "center",
               "gap": "10px", "padding": "10px 2px", "position": "sticky",
               "top": "54px", "flexShrink": "0"}
            : {"display": "none"};
        return [next, paneStyle, railStyle];
    }
    """,
    Output("sidebar-collapsed", "data"),
    Output("sidebar-pane", "style"),
    Output("sidebar-rail", "style"),
    Input("sidebar-collapse-btn", "n_clicks"),
    Input("sidebar-expand-btn", "n_clicks"),
    State("sidebar-collapsed", "data"),
    prevent_initial_call=True,
)


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 8888))
    app.run(debug=False, host="127.0.0.1", port=port, dev_tools_ui=False)


# ── 启动预热 ────────────────────────────────────────────────────────────────
# 目标：消除「重启/部署后第一个访客挨冷启动」——主回调结果与热门物种 Profile
# 各按最常见的两种筛选组合预跑一遍，写进 _PIPE_CACHE / _PROFILE_CACHE。
# --preload 部署下：master 在 fork worker 之前同步跑完预热，fork 出的 worker
# 经写时复制直接继承热缓存（只读命中不触发复制）。开发直跑同样受益。
# 设 EXPLORER_SKIP_WARMUP=1 可跳过（调试/本地改代码时用）。
def _warm_caches():
    try:
        _warm_base = dict(
            pathname="/explorer/",
            _host_in=None, _country_in=None,
            _cat_in=["Segmented", "NonSegmented"], _fam_in=None, _virus_in=[],
            _comp_in=["complete", "partial"], _year_in=None, _src_in="auto",
            _na_in=True, _gq_in="", _q_in=0,
            host=None, selected_countries=None,
            selected_categories=["Segmented", "NonSegmented"],
            selected_families=None, selected_completeness=["complete", "partial"],
            year_range=[_YEAR_LO, _YEAR_HI], year_source="auto", filter_na=True,
        )
        for _sel in ([_LAYOUT_DEFAULT_VIRUS], []):  # 布局默认物种 + 全库两种常见入口
            _update_data_pipeline_impl(**{**_warm_base,
                                          "_virus_in": _sel, "selected_viruses": _sel})
        _n_prof = 0
        for _org, _ in df_global['Organism'].value_counts().items():
            if _n_prof >= 12:
                break
            if _has_profile(_org):
                build_profile(_org)
                _n_prof += 1
        # 首屏默认物种（布局初始值）的 Profile 也预热，首访快照立即就绪
        build_profile(_LAYOUT_DEFAULT_VIRUS)
        # 首屏物种候选列表（update_virus_options 的未收窄分支）预热
        update_virus_options(None, ["Segmented", "NonSegmented"], None)
        print("Warm caches ready: pipe=%d profiles=%d" % (len(_PIPE_CACHE), _n_prof),
              flush=True)
    except Exception as _e:
        print("Warm caches failed: %s" % _e, flush=True)



# VGV Multiple Alignment / Tree embedded in Explorer Variation
_VGV_JOB_CACHE = {}


def _vgv_job_status(job_id):
    import urllib.request, json as _json
    try:
        with urllib.request.urlopen("http://127.0.0.1:8072/jobs/" + job_id, timeout=10) as r:
            return _json.load(r)
    except Exception:
        return None


def _vgv_polling_page(job_id, species):
    import html as _html, json as _json
    sp = _html.escape(species or "")
    jid = _json.dumps(job_id)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>VGV alignment</title>
<style>body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;padding:24px;color:#2c3e50}}
.bar{{height:6px;background:#eef2f5;border-radius:4px;overflow:hidden;margin-top:12px}}
.bar i{{display:block;height:6px;width:35%;background:#2c6e49;animation:m 1.2s infinite}}
@keyframes m{{0%{{margin-left:-35%}}100%{{margin-left:100%}}}}</style></head><body>
<h3>Building VGV multiple alignment</h3>
<p id="s">Species: {sp}</p>
<div class="bar"><i></i></div>
<script>
const id={jid};
async function tick(){{
  try{{
    const r=await fetch('/tools/vgv/api/jobs/'+id,{{cache:'no-store'}});
    if(r.ok){{const st=await r.json();
      if(st.state==='done'){{location.replace('/tools/vgv/mul/?embed=1&jobID='+id);return;}}
      if(st.state==='error'){{document.getElementById('s').textContent='VGV job failed: '+(st.message||'');return;}}
      document.getElementById('s').textContent='VGV alignment: '+(st.state||'queued')+' · '+(st.message||'');
    }}
  }}catch(e){{document.getElementById('s').textContent='Waiting for VGV service...';}}
  setTimeout(tick,2000);
}}
tick();
</script></body></html>"""


@server.route("/explorer/vgv-job")
def explorer_vgv_job():
    from flask import request as _req, redirect as _redirect
    import urllib.request, json as _json
    species = (_req.args.get("species") or "").strip()
    if not species:
        return "missing species", 400
    sub = df_global[df_global["Organism"] == species]
    accs = [str(a) for a in sub["Accession"].tolist()]
    seq_map = SEQ_INDEX.get_many(accs)
    keep = [(a, seq_map.get(a) or "") for a in accs]
    keep = [(a, s) for a, s in keep if s and len(s) <= 60000]
    keep = keep[:MAX_ALIGN_SEQS]
    if len(keep) < 3:
        return "need at least 3 sequences (<=60 kb) for VGV alignment", 400
    key = species.lower() + "|" + "|".join(a for a, _ in keep)
    ent = _VGV_JOB_CACHE.get(key)
    if ent:
        st = _vgv_job_status(ent["id"])
        if st and st.get("state") == "done":
            return _redirect("/tools/vgv/mul/?embed=1&jobID=" + ent["id"])
        if st and st.get("state") not in ("error", None):
            return _vgv_polling_page(ent["id"], species)
        if st is None and time.time() - ent.get("ts", 0) < 120:
            return _vgv_polling_page(ent["id"], species)
    fasta = "".join(">%s\n%s\n" % (a, s) for a, s in keep)
    payload = _json.dumps({"fasta": fasta, "title": "Explorer · " + species}).encode()
    req = urllib.request.Request("http://127.0.0.1:8072/submit", data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            job_id = _json.load(r)["job_id"]
    except Exception as e:
        return "VGV submit failed: %s" % e, 502
    _VGV_JOB_CACHE[key] = {"id": job_id, "ts": time.time()}
    return _vgv_polling_page(job_id, species)


@callback(
    [Output("variation-vgv-frame", "src"),
     Output("variation-vgv-open", "href")],
    [Input("mutation-virus-select", "value"),
     Input("main-tabs", "value")]
)
def variation_vgv_src(species, tab_value):
    if tab_value != "mutation" or not species:
        return "", "#"
    url = "/explorer/vgv-job?species=" + _urlq(species)
    return url, url


if os.environ.get("EXPLORER_SKIP_WARMUP") != "1":
    _warm_caches()
