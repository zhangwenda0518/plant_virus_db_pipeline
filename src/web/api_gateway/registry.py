# -*- coding: utf-8 -*-
"""API v1 数据集注册表 —— 全平台数据资产在这里声明。

三类注册：
- DATASETS     走 SQLite 查询引擎的表（TSV/CSV/JSON 列表，支持过滤/搜索/分页）
- PASSTHROUGH  小中型结构化 JSON 文档原样透出（ETag 缓存，?pretty 可选）
- CUSTOM_ROUTES  手写端点（复合数据/详情页），仅声明元数据供目录与 OpenAPI 使用

路径均相对仓库根（服务器 = /opt/plant_virus_db/plant_virus_db_pipeline）。
filter 列支持精确过滤，search 列支持 ?q= 模糊搜索，numeric 列排序按数值。
"""
import csv
import json
import os
import re
import unicodedata

_VIRUS_FK_CACHE = {}


def _virus_fk_norm(value):
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    s = re.sub(r"[^0-9a-z一-鿿]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _virus_fk_index(root):
    cache_key = str(root)
    cached = _VIRUS_FK_CACHE.get(cache_key)
    if cached and cached[0]:
        return cached[1]
    path = None
    for rel in ("docs/data/virus_registry.json", "data/site/virus_registry.json"):
        cand = os.path.join(str(root), rel)
        if os.path.isfile(cand):
            path = cand
            break
    if not path:
        _VIRUS_FK_CACHE[cache_key] = (None, {})
        return {}
    try:
        stamp = os.path.getmtime(path)
        doc = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        _VIRUS_FK_CACHE[cache_key] = (None, {})
        return {}
    if cached and cached[0] == stamp:
        return cached[1]
    by_name = {k: v for k, v in (doc.get("by_name") or {}).items() if isinstance(v, str)}
    for k, v in (doc.get("segment_by_name") or {}).items():
        if isinstance(v, dict) and v.get("virus_id"):
            by_name.setdefault(k, v["virus_id"])
    tax = {}
    for vid, entry in (doc.get("entries") or {}).items():
        for tx in str(entry.get("taxids") or "").split(";"):
            tx = tx.strip()
            if tx and tx not in tax:
                tax[tx] = vid
    idx = {"by_name": by_name, "tax": tax}
    _VIRUS_FK_CACHE[cache_key] = (stamp, idx)
    return idx


def _virus_fk(root, *names, taxid=None):
    idx = _virus_fk_index(root)
    if not idx:
        return ""
    by_name, tax = idx["by_name"], idx["tax"]
    vals = [str(x).strip() for x in names if x not in (None, "") and str(x).strip()]
    if taxid not in (None, ""):
        vals.append(str(taxid).strip())
    for value in vals:
        if value.isdigit():
            vid = tax.get(value)
            if vid:
                return vid
            continue
        cur = value
        for _ in range(4):
            k = _virus_fk_norm(cur)
            if k in by_name:
                return by_name[k]
            nxt = re.sub(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]\s*$", "", cur)
            nxt = re.sub(r"\s+[-–—]\s+(?:strain|isolate|variant|pathotype).*$", "", nxt, flags=re.I)
            nxt = re.sub(r"\s+(?:strain|isolate|variant|pathotype).*$", "", nxt, flags=re.I)
            nxt = nxt.strip(" ,;")
            if not nxt or nxt == cur:
                break
            cur = nxt
    return ""

# ---------------------------------------------------------------------------
# 复合数据集的行生成器（format='custom'）
# ---------------------------------------------------------------------------

def _associations_pairs(root):
    """宿主-病毒关联对：pairs 三元组与 vtax/htax 分类学在构建期 join 成宽表。"""
    with open(os.path.join(root, 'src/web/site/association/associations.json'),
              encoding='utf-8') as fh:
        doc = json.load(fh)
    vtax, htax = doc.get('vtax', {}), doc.get('htax', {})
    for virus, host, count in doc.get('pairs', []):
        v = vtax.get(virus, [None, None, None])
        h = htax.get(host, [None, None, None])
        yield {'virus_id': _virus_fk(root, virus), 'virus': virus, 'host': host, 'pairs': count,
               'virus_order': v[0] if len(v) > 0 else None,
               'virus_family': v[1] if len(v) > 1 else None,
               'virus_genus': v[2] if len(v) > 2 else None,
               'host_group': h[0] if len(h) > 0 else None,
               'host_order': h[1] if len(h) > 1 else None,
               'host_family': h[2] if len(h) > 2 else None,
               'host_genus': h[3] if len(h) > 3 else None,
               'host_taxid': h[4] if len(h) > 4 else None}


def _network_triplets(root):
    """病毒-媒介-宿主三元组（mode 序号解析为传播方式标签）。"""
    with open(os.path.join(root, 'src/web/site/network/network.json'), encoding='utf-8') as fh:
        doc = json.load(fh)
    modes = doc.get('modes', [])
    for virus, vector, host, mode_idx, taxids in doc.get('vh', []):
        yield {'virus_id': _virus_fk(root, virus), 'virus': virus, 'vector': vector, 'host': host,
               'mode': modes[mode_idx] if isinstance(mode_idx, int) and 0 <= mode_idx < len(modes) else mode_idx,
               'taxids': json.dumps(taxids, ensure_ascii=False)}


def _pamir_mirnas(root):
    """全量植物 miRNA（80,783 条）：dict 键即 miRNA id。"""
    with open(os.path.join(root, 'src/tools/pamirdb/data/mirna/plant_mirnas_full.json'),
              encoding='utf-8') as fh:
        data = json.load(fh)
    for mirna_id, v in data.items():
        yield {'mirna_id': mirna_id, 'sequence': v.get('sequence'),
               'species_code': v.get('species_code'), 'species_name': v.get('species_name'),
               'length': v.get('length')}


def _pamir_genomes(root):
    """病毒基因组（含基因注释统计）：列表视图不含 genes 明细。"""
    with open(os.path.join(root, 'src/tools/pamirdb/data/virus_genomes/viruses_full_annotated.json'),
              encoding='utf-8') as fh:
        data = json.load(fh)
    for acc, v in data.items():
        genes = v.get('genes') or []
        yield {'virus_id': _virus_fk(root, v.get('name')), 'accession': acc, 'name': v.get('name'), 'family': v.get('family'),
               'genome_length': v.get('genome_length'), 'n_genes': len(genes)}


def _rvpsd_species(root):
    with open(os.path.join(root, 'src/tools/rvpsd_structures/webapp/data/structures_index.json'),
              encoding='utf-8') as fh:
        doc = json.load(fh)
    for sp in doc.get('species', []):
        yield {'virus_id': _virus_fk(root, sp.get('name'), sp.get('abbrev')), 'name': sp.get('name'), 'family': sp.get('family'),
               'abbrev': sp.get('abbrev'), 'count': sp.get('count'),
               'n_proteins': len(sp.get('proteins') or [])}


def _rvpsd_proteins(root):
    with open(os.path.join(root, 'src/tools/rvpsd_structures/webapp/data/structures_index.json'),
              encoding='utf-8') as fh:
        doc = json.load(fh)
    for sp in doc.get('species', []):
        for p in sp.get('proteins', []):
            yield {'virus_id': _virus_fk(root, sp.get('name')), 'acc': p.get('acc'), 'species': sp.get('name'),
                   'family': sp.get('family'), 'product': p.get('product'),
                   'plddt': p.get('plddt'), 'host': p.get('host'), 'fas': p.get('fas')}


def _vad_species(root):
    with open(os.path.join(root, 'src/tools/rvpsd_structures/webapp/data/vad_index.json'),
              encoding='utf-8') as fh:
        doc = json.load(fh)
    for sp in doc.get('species', []):
        yield {'virus_id': _virus_fk(root, sp.get('name'), sp.get('key'), taxid=sp.get('taxid')), 'key': sp.get('key'), 'name': sp.get('name'), 'taxid': sp.get('taxid'),
               'clade': sp.get('clade'), 'host': sp.get('host'),
               'n_proteins': len(sp.get('proteins') or [])}


def _uniprot_proteins(root):
    """UniProt 结构条目：短键名展开为可读列。"""
    with open(os.path.join(root, 'src/tools/uniprot_structures/webapp/data/proteins.json'),
              encoding='utf-8') as fh:
        items = json.load(fh)
    for p in items:
        yield {'virus_id': _virus_fk(root, p.get('o')), 'accession': p.get('a'), 'entry': p.get('e'),
               'organism': p.get('o'), 'length': p.get('L'),
               'rvpsd_model': p.get('rv'), 'afdb': p.get('af'),
               'selffold': p.get('sf'), 'bfvd': p.get('bf'),
               'sources': json.dumps(p.get('s') or [], ensure_ascii=False),
               'pdb_ids': json.dumps(p.get('p') or [], ensure_ascii=False)}


def _uniprot_reps(root):
    with open(os.path.join(root, 'src/tools/uniprot_structures/webapp/data/genome.json'),
              encoding='utf-8') as fh:
        doc = json.load(fh)
    for r in doc.get('reps', []):
        yield {'virus_id': _virus_fk(root, r.get('v')), 'rep_id': r.get('a'), 'virus': r.get('v'), 'protein_id': r.get('p'),
               'length': r.get('L'), 'sources': json.dumps(r.get('s') or [], ensure_ascii=False),
               'n_models': len(r.get('m') or [])}


def _uniprot_structures_index(root):
    """Per-protein structure index (structures_index.tsv): PDB / AFDB / RVPSD flags."""
    path = os.path.join(root, 'src/tools/uniprot_structures/structures_index.tsv')
    with open(path, encoding='utf-8', errors='replace', newline='') as fh:
        for row in csv.DictReader(fh, delimiter='\t'):
            clean = {k: (v or '').strip() for k, v in row.items() if k}
            yield {
                'accession': clean.get('accession') or '',
                'entry': clean.get('entry') or '',
                'reviewed': clean.get('reviewed') or '',
                'organism': clean.get('organism') or '',
                'virus_id': _virus_fk(root, clean.get('organism')),
                'length': clean.get('length') or '',
                'protein_ids': clean.get('protein_ids') or '',
                'pdb_ids': clean.get('pdb_ids') or '',
                'has_pdb': 'yes' if clean.get('pdb_ids') else 'no',
                'afdb_model': clean.get('afdb_model') or '',
                'rvpsd_model': clean.get('rvpsd_model') or '',
                'rvpsd_batch': clean.get('rvpsd_batch') or '',
                'sources': clean.get('sources') or '',
                'bfvd_cluster': clean.get('bfvd_cluster') or '',
                'selffold_model': clean.get('selffold_model') or '',
                'af3_model': clean.get('af3_model') or '',
            }


def _onekp_associations(root):
    """OneKP virus-host association records (118 rows)."""
    path = os.path.join(root, 'src/tools/onekp_virus/virus_host_full_analysis.csv')
    with open(path, encoding='utf-8-sig', errors='replace', newline='') as fh:
        for row in csv.DictReader(fh):
            clean = {k: (v or '').strip() for k, v in row.items() if k}
            yield {
                'virus': clean.get('virus') or '',
                'virus_id': _virus_fk(root, clean.get('virus'), clean.get('db_matched_name')),
                'host_species': clean.get('host_species') or '',
                'host_genus': clean.get('host_genus') or '',
                'host_family': clean.get('host_family') or '',
                'host_clade': clean.get('host_clade') or '',
                'host_order': clean.get('host_order') or '',
                'category': clean.get('category') or '',
                'detail': clean.get('detail') or '',
                'db_matched_name': clean.get('db_matched_name') or '',
                'known_hosts_sample': clean.get('known_hosts_sample') or '',
                'coverage': clean.get('coverage') or '',
                'depth': clean.get('depth') or '',
                'reads': clean.get('reads') or '',
                'tpm': clean.get('tpm') or '',
            }


def _compounds(root):
    with open(os.path.join(root, 'data/site/antivirals.json'), encoding='utf-8') as fh:
        doc = json.load(fh)
    for c in doc.get('compounds') or []:
        yield {'name': c.get('name'),
               'n_viruses': c.get('n_viruses'), 'n_pairs': c.get('n_pairs'),
               'n_papers': c.get('n_papers')}


# ---------------------------------------------------------------------------
# DATASETS —— 查询引擎表
# 字段：id 全局唯一；path 相对仓库根；filter 精确过滤列；search ?q= 列；
#       numeric 数值排序列；pk 单条详情路由列；default_exclude 默认不返回的大字段
# ---------------------------------------------------------------------------

DATASETS = [
    # ============ isolate 分离物实体层 (PVDB-I) ============
    dict(id='isolate.entities', path='data/site/isolate_index.tsv', format='tsv',
         description='PVDB-I: sequence-derived isolate entities. Each row groups at least two GenBank '
                     'accessions that share one isolate/strain designation inside one ICTV species '
                     '(12,008 entities in the 2026-12-09 snapshot: 11,845 active, 163 under review). '
                     'Evidence level is sequence_derived; a row is not a culture voucher.',
         pk='isolate_id',
         filter=['status', 'review_reason', 'species_ictv', 'family', 'token_class',
                 'multi_host', 'collision_suspect', 'evidence_level', 'designation_source'],
         search=['isolate_id', 'species_ictv', 'designation_raw', 'designation_canon',
                 'family', 'hosts', 'countries', 'accessions'],
         numeric=['n_accessions', 'n_segments', 'n_hosts', 'n_countries', 'completeness',
                  'year_min', 'year_max'],
         default_exclude=['accessions']),
    dict(id='isolate.accessions', path='data/site/isolate_accessions.tsv', format='tsv',
         description='PVDB-I member accessions: one row per GenBank accession with its isolate_id, '
                     'segment, host, country and collection date (33,636 rows in the 2026-12-09 snapshot).',
         pk='accession',
         filter=['isolate_id', 'segment', 'nuc_completeness'],
         search=['accession', 'isolate_id', 'host', 'country', 'genbank_title'],
         numeric=['length']),

    # ============ reference 参考序列库 ============
    dict(id='reference.sequences', path='data/site/Plant_Virus_Full.Info.tsv', format='tsv',
         description='All plant-virus GenBank sequence records with taxonomy, host and metadata (main table; 213,112 in the 2026-11-12 frozen snapshot).',
         pk='Accession', filter=['Family', 'Species_NCBI', 'Species_ICTV', 'Host', 'Molecule_type',
                                 'Sequence_Type', 'Segment', 'Nuc_Completeness', 'NCBI_Status', 'Segment_std',
                                 'Category'],
         search=['Accession', 'Species_NCBI', 'Species_ICTV', 'Family', 'GenBank_Title', 'Host'],
         numeric=['Length', 'Taxid']),
    dict(id='reference.refseqs', path='data/site/Plant_Virus_Ref.Info.tsv', format='tsv',
         description='8,787 curated reference-sequence records cross-referenced with ICTV VMR MSL41.',
         pk='Accession', filter=['Species_NCBI', 'Species_ICTV', 'Category', 'Sequence_Type',
                                 'VMR_Species', 'VMR_Family', 'VMR_Genus', 'Segment_std', 'Nuc_Completeness'],
         search=['Accession', 'Species_NCBI', 'Virus name(s)'], numeric=['Length', 'Taxid']),
    dict(id='reference.clusters', path='data/site/final.cluster.ref_info.tsv', format='tsv',
         description='8,465 species-level clustering representative sequences (vsearch 99%).',
         pk='Accession', filter=['Species_NCBI', 'VMR_Family', 'VMR_Genus'],
         search=['Accession', 'Species_NCBI'], numeric=['Length']),
    dict(id='reference.complete', path='data/site/Plant_Virus.complete_ref_info.tsv', format='tsv',
         description='5,773 complete reference genomes.',
         pk='Accession', filter=['Species_NCBI', 'VMR_Family', 'VMR_Genus'],
         search=['Accession', 'Species_NCBI'], numeric=['Length']),
    dict(id='reference.names', path='data/site/name_mapping.tsv', format='tsv',
         description='49,304 virus name mappings: lookup key, ICTV name, common name, abbreviation.',
         pk='Lookup_Key', filter=[], search=['Lookup_Key', 'ICTV_Name', 'Common_Name', 'Abbreviation']),
    dict(id='reference.species-canonical', path='data/site/species_canonical.tsv', format='tsv',
         description='Accession to canonical species assignment with the rule that decided it.',
         pk='Accession', filter=['canonical', 'by'], search=['Accession', 'canonical']),
    dict(id='reference.species-crosswalk', path='data/site/species_crosswalk.tsv', format='tsv',
         description='ICTV species crosswalk across modules: primer/vector/photo/symptom DB membership and counts.',
         pk='ictv_name', filter=['origin', 'in_primer_taxonomy', 'in_vector_db', 'in_photo_db', 'in_symptom_db'],
         search=['ictv_name', 'ncbi_names'], numeric=['ref_records', 'ref_complete', 'primers_count']),
    dict(id='viruses.registry', path='data/site/virus_registry.tsv', format='tsv',
         description='Stable cross-module virus identities (PVDB-V): canonical ICTV label, common name, '
                     'abbreviation, Chinese name, taxonomy, taxids, aliases, static page URL and PVDB-V id.',
         pk='virus_id', filter=['family', 'genus'], search=[
             'virus_id', 'canonical_name', 'common_name', 'abbreviation', 'chinese_name',
             'family', 'genus', 'ictv_id', 'aliases', 'segments', 'taxids']),
    dict(id='reference.segments', path='data/site/segment_canonical.tsv', format='tsv',
         description='Accession to standardized segment naming with style and source.',
         pk='Accession', filter=['Segment_Std2', 'Style', 'Source'], search=['Accession']),

    # ============ taxonomy 分类 ============
    dict(id='taxonomy.vmr', path='data/site/VMR_MSL41.txt', format='tsv',
         description='ICTV Virus Metadata Resource MSL41: 19,271 isolates with full realm-to-species lineage and hosts.',
         filter=['Realm', 'Kingdom', 'Phylum', 'Class', 'Order', 'Family', 'Subfamily', 'Genus',
                 'Species', 'Exemplar or additional isolate', 'Host source'],
         search=['Species', 'Virus name(s)', 'Isolate ID'], numeric=['Species Sort']),
    dict(id='taxonomy.species', path='src/web/site/phylo/data/MSL41_species.tsv', format='tsv',
         description='17,554 ICTV MSL41 virus species (all host kingdoms; 2,782 list plants in VMR Host source) with full lineage and genome type.',
         pk='Species', filter=['Realm', 'Phylum', 'Class', 'Order', 'Family', 'Subfamily', 'Genus', 'Genome'],
         search=['Species', 'ICTV_ID']),
    dict(id='taxonomy.plant-taxa', path='src/web/site/phylo/data/plant_taxa.tsv', format='tsv',
         description='2,837 plant taxa (42 families / 200 genera / 2,637 species, ICTV MSL41 strict plant-host baseline).',
         filter=['rank', 'family', 'genus'], search=['species', 'family', 'genus']),
    dict(id='taxonomy.plant-crosswalk', path='data/site/plant_virus_taxonomy_crosswalk.tsv', format='tsv',
         description='ICTV↔NCBI crosswalk for the 42 plant-virus families: 3,632 species with ICTV_ID, genome type, '
                     'VMR host source, NCBI taxids/names and full/ref record coverage (2,637 strict-baseline + '
                     '995 family-associated species).',
         pk='Species_ICTV', filter=['Family', 'Genus', 'Genome', 'VMR_Host_source', 'In_strict_baseline'],
         search=['Species_ICTV', 'NCBI_Names', 'ICTV_ID'], numeric=['Full_records', 'Ref_records', 'Complete_records']),
    dict(id='taxonomy.segmentation', path='data/site/segmentation_suvtk_compare.tsv', format='tsv',
         description='Genome segmentation comparison for 46 plant-virus families and 212 genera: local authoritative '
                     'status vs suvtk VMR-exemplar segmented fractions (258 rows). Local status wins; suvtk is '
                     'supporting evidence only. suvtk fractions are per exemplar accession count and may underestimate.',
         pk='Taxon_ID', filter=['Rank', 'Family', 'Our_Status', 'Compare', 'suvtk_Status'],
         search=['Taxon', 'Family', 'Note'], numeric=['suvtk_Total', 'suvtk_Segmented', 'suvtk_Fraction_Num']),
    dict(id='taxonomy.genus-master', path='data/site/genus_master_summary.tsv', format='tsv',
         description='Genus-level master table (212 plant-virus genera): genome segmentation, topology '
                     '(linear/circular), Baltimore class, dominant molecule type, segmentation confidence and '
                     'suvtk comparison.',
         pk='Genus', filter=['Family', 'Segmentation', 'Topology', 'Baltimore', 'Mol_Consensus',
                             'Seg_Confidence', 'suvtk_Compare'],
         search=['Genus', 'Family', 'MolType', 'Seg_Note', 'Mol_Note', 'Seg_Basis'], numeric=['Species', 'Seqs']),
    dict(id='taxonomy.genus-molecule', path='data/site/genus_molecule_summary.tsv', format='tsv',
         description='Genus-level molecule-type/Baltimore detail for 212 plant-virus genera, including record '
                     'counts, class-record counts, ambiguity and conflict flags.',
         pk='Genus', filter=['Family', 'Final_Baltimore', 'DataConsensus', 'Final_Basis'],
         search=['Genus', 'Family', 'Note'], numeric=['Species', 'Seqs', 'ClassRecords', 'Ambiguous', 'Conflict']),
    dict(id='taxonomy.family-molecule', path='data/site/family_molecule_summary.tsv', format='tsv',
         description='Family-level molecule type and Baltimore classification for 46 plant-virus families plus the '
                     'unclassified bucket: raw molecule-type counts, ICTV genome description, suvtk prediction and '
                     'conflict counts.',
         pk='Family', filter=['Authoritative_Baltimore', 'DataConsensus', 'suvtk_pred'],
         search=['Family', 'ICTV_Genome', 'Note'], numeric=['Genera', 'Species', 'Seqs', 'ClassRecords', 'Ambiguous', 'Conflict']),
    dict(id='taxonomy.genus-length', path='data/site/genus_length_summary.tsv', format='tsv',
         description='Genus-level genome length summary for 195 plant-virus genera with complete records: '
                     'non-segmented whole-genome stats (avg/median/min/max) and segmented two-scope stats '
                     '(avg segment length plus per-species summed genome length and segments/species). '
                     'Segment cores are normalized (RNA1/S1/BBTV-R/DNA-U1 variants merged; satellites and '
                     'functional labels dropped); non-segmented genera keep Seg_* blank with a noise count.',
         pk='Genus', filter=['Family', 'Segmentation', 'Topology', 'Baltimore', 'Seg_Note'],
         search=['Genus', 'Family', 'MolType'], numeric=['Species', 'Seqs',
                'NonSeg_Seqs', 'NonSeg_AvgLen', 'NonSeg_MedianLen', 'NonSeg_MinLen', 'NonSeg_MaxLen',
                'Seg_Seqs', 'Seg_AvgSegLen', 'Seg_MedianSegLen', 'Seg_MinSegLen', 'Seg_MaxSegLen',
                'Seg_Species_Used', 'Seg_Genome_AvgLen', 'Seg_Genome_MedianLen', 'Seg_Genome_MinLen',
                'Seg_Genome_MaxLen', 'Seg_SegmentsPerSpecies_Avg', 'Seg_SegmentsPerSpecies_Min',
                'Seg_SegmentsPerSpecies_Max']),
    dict(id='taxonomy.begomovirus-components', path='data/site/begomovirus_component_evidence.tsv', format='tsv',
         description='Begomovirus species-level component evidence (466 species): VMR exemplar DNA-A/DNA-B, local '
                     'segment records, record-level labels and evidence level. Documents the monopartite/bipartite '
                     'caveat behind the genus-level Segmented call.',
         pk='Species', filter=['Level', 'VMR_E_Components', 'Note'],
         search=['Species', 'Evidence'], numeric=['Local_A', 'Local_B', 'Local_NoTag', 'Cat_Seg', 'Cat_NonSeg',
                                                  'VMR_Species_Matched_Rows']),

    # ============ hosts 宿主分析 ============
    dict(id='hosts.range', path='data/site/host_analysis/virus_host_range.tsv', format='tsv',
         description='Host range per virus species: Num_Hosts counts semicolon-separated Host_List '
                     'entries (not deduplicated species; may include genus-/family-level labels, '
                     'synonyms, typos and unidentified plant). Join Host_List names to hosts.taxonomy '
                     'for NCBI taxids; treat rows as recorded host labels, not verified host range.',
         pk='Species', filter=['Family', 'Host_Range'], search=['Species', 'Host_List'], numeric=['Num_Hosts']),
    dict(id='hosts.range-summary', path='data/site/host_analysis/virus_host_range_summary.tsv', format='tsv',
         description='Host-range aggregate per virus family (46 families).',
         pk='Family', filter=[], search=['Family'], numeric=['Num_Species', 'Total_Hosts']),
    dict(id='hosts.frequency', path='data/site/host_analysis/host_frequency.tsv', format='tsv',
         description='Host plant frequency across all virus records (200 hosts).',
         pk='Host', filter=[], search=['Host'], numeric=['Count', 'Percentage']),
    dict(id='hosts.taxonomy', path='data/site/host_analysis/host_taxonomy.tsv', format='tsv',
         description='Host identity table: canonical host name -> NCBI taxid, group/order/family/genus, '
                     'the raw matched taxid (infraspecific names are collapsed to the displayed rank) '
                     'and homonym audit (Candidates column). Built from the same taxdump as '
                     'virus_host_full.json; 3,396 canonical hosts, 100% taxid-resolved.',
         pk='Host', filter=['Group', 'Order', 'Family', 'Ambiguous'],
         search=['Host', 'Genus'], numeric=['TaxID']),

    # ============ primers 引物库 ============
    dict(id='primers.catalog', path='data/site/primers/primer_reference.tsv', format='tsv',
         description='103,642 designed PCR/qPCR primer pairs with Tm, GC, degeneracy, tiling and method.',
         pk='Pair_ID', filter=['Species', 'Type', 'Segment', 'Family', 'Genus', 'Method'],
         search=['Species', 'Pair_ID', 'Fwd_Seq', 'Rev_Seq'], numeric=['Num_Seqs', 'Total_Degeneracy', 'Product']),
    dict(id='primers.top-species', path='data/site/primers/primer_top_species.tsv', format='tsv',
         description='Top 20 species by primer count.',
         pk='Species', filter=[], search=['Species', 'Family'], numeric=['Num_Primers']),
    dict(id='primers.stats', path='data/site/primers/primer_summary.tsv', format='tsv',
         description='Primer collection summary metrics.',
         pk='Metric', filter=[], search=['Metric', 'Value']),

    # ============ gallery 症状图库 ============
    dict(id='gallery.photos', path='data/site/unified_gallery.json', format='json_list',
         description='3,183 curated symptom photos (DPV/EPPO/Book/PDF/Open-i). List fields are JSON arrays; filter them with q=.',
         pk='code', filter=['source'], search=['virus', 'virus_latin', 'virus_ictv', 'caption',
                                               'hosts', 'hosts_latin', 'symptoms', 'symptoms_std']),
    dict(id='symptoms.table', path='data/site/symptom_table.json', format='json_list',
         description='3,818 virus-host symptom records with standardized symptom and tissue vocabularies.',
         filter=['source', 'family'], search=['virus', 'host_cn', 'host_latin', 'symptoms', 'symptoms_std', 'parts_std']),

    # ============ features 序列特征层 ============
    dict(id='features.proteins', path='data/site/sequence_features.json', format='json_list', record_path=['entities'],
         description='Unified residue-level feature layer: protein entities with reference (UniProt reviewed) and prediction (ViralMap ESM-2, pending/ok) tracks - signal/TM/topology, glycosylation, cleavage, disulfide, disorder, coiled-coil. Prediction layer is computational, not experimental validation.',
         pk='entity_id', search=['name', 'protein_name', 'organism']),

    dict(id='features.library', path='data/site/vmap_library.tsv', format='tsv',
         description='ViralMap library-level layer: 22,100 proteins (66% of CDS annotations) with 10-class residue-level feature counts (SP/TM/CY/EX/NG/FR/CH/DB/CC/DR) + profile. Prediction, not experimental validation.',
         pk='protein_id'),
    # ============ compounds 抗病毒化合物 ============
    # 列表与详情走手写端点 /api/v1/compounds、/api/v1/compounds/{name}（app.py），
    # 因为 /api/v1/compounds/<x> 会被详情路由优先匹配，无法再挂通用数据集路由。
    # _compounds() 生成器同时被手写端点复用。

    # ============ eve 内源性病毒 ============
    dict(id='eve.audit.host-families', path='src/web/site/eve/data/_audit/host_families.tsv', format='tsv',
         description='EVE loci/genomes per 284 host families with plant group and top virus families.',
         pk='host_family', filter=['plant_group', 'order'], search=['host_family'], numeric=['loci', 'genomes', 'rna_loci', 'cauli_loci']),
    dict(id='eve.audit.matrix', path='src/web/site/eve/data/_audit/matrix_host_virus.tsv', format='tsv',
         description='Host-family x virus-family EVE loci matrix (390 non-zero cells).',
         filter=['host_family', 'virus_family'], search=['host_family', 'virus_family'], numeric=['loci']),
    dict(id='eve.audit.virus-taxa', path='src/web/site/eve/data/_audit/virus_taxa.tsv', format='tsv',
         description='EVE loci/genomes per 25 viral families with genome type and top hosts.',
         pk='viral_family', filter=['genome_type'], search=['viral_family', 'top_hosts'], numeric=['loci', 'genomes', 'host_families']),
    dict(id='eve.audit.unmapped-genomes', path='src/web/site/eve/data/_audit/unmapped_genomes.tsv', format='tsv',
         description='Genomes without taxonomy mapping in the EVE audit.',
         pk='genome', filter=[], search=['genome'], numeric=['viral_supported_loci']),

    # ============ genes 抗病基因 ============
    dict(id='genes.master', path='src/web/site/genes/data/plant_antiviral_genes_master.tsv', format='tsv',
         description='12,606 plant antiviral-related genes (master table: NLR, sRNA pathway, UPS, miRNA genes).',
         pk='GeneID', filter=['Family', 'GeneType', 'Species'],
         search=['Symbol', 'FullName', 'Species'], ),
    dict(id='genes.srna', path='src/web/site/genes/data/sRNA_all_genes.tsv', format='tsv',
         description='11,781 RNA-silencing pathway genes (AGO/DCL/RDR/DRB/HEN1/SGS3/SE/Other).',
         pk='GeneID', filter=['Family', 'Species', 'Chromosome'],
         search=['Symbol', 'FullName', 'OtherAliases']),
    dict(id='genes.ups', path='src/web/site/genes/data/UPS_all_genes.tsv', format='tsv',
         description='3,996 ubiquitin-proteasome system genes.',
         pk='GeneID', filter=['Family', 'Species'], search=['Symbol', 'FullName']),
    dict(id='genes.nlr', path='src/web/site/genes/data/NLR_all_genes.tsv', format='tsv',
         description='NLR immune receptor genes with domain type and validation status.',
         pk='GeneID', filter=['DomainType', 'Validated', 'Species'], search=['Symbol', 'FullName']),
    dict(id='genes.mirna', path='src/web/site/genes/data/miRNA_genes.tsv', format='tsv',
         description='337 miRNA genes.',
         pk='GeneID', filter=['Species'], search=['Symbol', 'FullName']),
    dict(id='genes.vsirna', path='src/web/site/genes/data/pvsirnadb_vsirna.tsv', format='tsv',
         description='322,214 virus-derived siRNAs from PVsiRNAdb: plant, virus, tissue and sequence.',
         pk='PVsiRNA_ID', filter=['Plant_Common', 'Plant_Scientific', 'Virus_Abbr', 'Virus_Name', 'Tissue'],
         search=['Virus_Name', 'Virus_Abbr', 'Plant_Scientific', 'Sequence']),
    dict(id='genes.mirna-targets', path='src/web/site/genes/data/plantrg_mirna_targets.tsv', format='tsv',
         description='128,925 plant miRNA-to-viral-target predictions with alignment and score.',
         filter=['Species'], search=['miRNA_ID', 'Target_Gene', 'miRNA_Sequence'], numeric=['Score']),

    # ============ associations 宿主-病毒关联 ============
    dict(id='associations.pairs', path=None, format='custom', records=_associations_pairs,
         description='15,197 host-virus association pairs with full taxonomy on both sides '
                     '(host side includes NCBI taxid; source: 208,477 GenBank records).',
         filter=['virus_family', 'virus_genus', 'virus_order', 'host_family', 'host_genus',
                 'host_order', 'host_group', 'host_taxid'],
         search=['virus', 'host'], numeric=['pairs']),

    # ============ network 关系网络 ============
    dict(id='network.triplets', path=None, format='custom', records=_network_triplets,
         description='Curated/literature virus-vector-host transmission triplets from network.json '
                     '(read evidence_status from vectors.triplets before treating any row as validated).',
         filter=['mode'], search=['virus', 'vector', 'host']),

    # ============ vectors 媒介库（src/tools/plant_insect）============
    dict(id='vectors.triplets', path='src/tools/plant_insect/virus_vector_host.tsv', format='tsv',
         description='Virus-vector-host records with DOI and transmission mode. evidence_status marks '
                     'verification strength (verified_fulltext/verified_abstract/weak/database_only/'
                     'legacy_unverified); legacy_unverified rows are not validated and can include '
                     'nonvector mentions. Check evidence_status and corroborate the DOI before calling '
                     'a species a vector.',
         filter=['Virus Family', 'Virus Genus', 'Vector Order', 'Vector Family', 'Vector Genus',
                 'Vector', 'Virus Transmission Mode', 'evidence_status', 'source_batch'],
         search=['Virus Name', 'Vector', 'Virus Host'],
         default_exclude=['DOI for Validation Virus-Insect Relationships',
                          'DOI for Validation Virus Transmission Mode', 'Lineage']),
    dict(id='vectors.wur', path='src/tools/plant_insect/wur_virus_full.tsv', format='tsv',
         # 2026-10-26: scrape_wur.py 重建后新增两列 —— modes(受控词表, 72% 非空) 与
         # duplicated(重名标记)。transmission 保留为原文全量文本(97% 非空)，语义未变。
         description='1,654 Rothamsted WUR virus-vector records: vector organism, transmission, references.',
         filter=['family', 'genus', 'transmission', 'modes', 'duplicated'],
         search=['name', 'vector_org', 'modes'],
         default_exclude=['refs']),

    # ============ pamir 植物 miRNA ============
    dict(id='pamir.mirnas', path=None, format='custom', records=_pamir_mirnas,
         description='80,783 plant mature miRNAs (full library; the /pamirdb/ demo subset is only 134).',
         pk='mirna_id', filter=['species_code', 'species_name'], search=['mirna_id'], numeric=['length']),
    dict(id='pamir.predictions', path='src/tools/pamirdb/data/predictions_v7_annotated.json', format='json_list',
         record_path=['results'],
         description='218,466 miRNA-to-viral-genome predictions (v7, orientation-fixed 2026-11-17): algorithms, seed quality, alignment, gene annotation.',
         pk=None, filter=['consensus_level', 'target_virus_family', 'targeting_status', 'targeting_category', 'num_algorithms'],
         search=['mirna_id', 'target_virus_name', 'target_gene'],
         numeric=['num_algorithms', 'best_energy', 'seed_quality_score', 'alignment_length'],
         default_exclude=['consensus_detail', 'miranda_detail', 'psrnatab_detail', 'rnahybrid_detail']),
    dict(id='pamir.virus-hosts', path='src/tools/pamirdb/data/virus_host/virus_host.csv', format='csv',
         description='22 virus-host curated pairs used by PAmiRDB (legacy local virus_id plus cross-module pvdb_virus_id).',
         pk='pvdb_virus_id', filter=['pvdb_virus_id'], search=['virus_id', 'pvdb_virus_id', 'virus_name', 'host_species', 'host_common_name']),

    # ============ literature 文献 ============
    dict(id='literature.papers', path='src/knowledge/literature_tracker/data/papers.json', format='json_list',
         record_path=['papers'],
         description='33,325 tracked plant-virus papers (PubMed daily harvest). Full record: fields=abstract.',
         pk='pmid', filter=['year', 'relevant', 'ai_done', 'journal'],
         search=['title', 'abstract', 'first_author', 'doi'], numeric=['year'],
         default_exclude=['abstract', 'authors', 'categories']),
    dict(id='literature.curated', path='src/knowledge/literature_tracker/web/data/data.json', format='json_list',
         description='6,525 AI deep-read papers: extracted virus, taxonomy, host, vector, methods, results.',
         pk='pmid', filter=['year', 'journal', 'source', 'source_strategy'],
         search=['title', 'abstract', 'overview', 'methods', 'results', 'discussion',
                 'virus_name', 'host_plant', 'vector', 'first_author'], numeric=['year'],
         default_exclude=['abstract', 'overview', 'methods', 'results', 'discussion', 'authors', 'categories']),

    # ============ onekp 宿主关联 ============
    dict(id='onekp.associations', path=None, format='custom', records=_onekp_associations,
         description='OneKP virus-host association analysis (118 records): known / extended / novel '
                     'association categories with host taxonomy and coverage/depth/reads/TPM stats.',
         filter=['category', 'host_family', 'host_genus', 'host_clade', 'host_order'],
         search=['virus', 'host_species', 'host_genus', 'host_family', 'detail', 'db_matched_name'],
         numeric=['coverage', 'depth', 'reads', 'tpm']),

    # ============ structures 结构 ============
    dict(id='structures.rvpsd.species', path=None, format='custom', records=_rvpsd_species,
         description='Virus species in the separate raw model archive (protein count per species). Detail: /api/v1/structures/rvpsd/species/{name}.',
         pk='name', filter=['family'], search=['name'], numeric=['count', 'n_proteins']),
    dict(id='structures.rvpsd.proteins', path=None, format='custom', records=_rvpsd_proteins,
         description='Raw model archive records, not the deduplicated 3D library.',
         pk='acc', filter=['species', 'family', 'host'], search=['acc', 'product'], numeric=['plddt']),
    dict(id='structures.vad.species', path=None, format='custom', records=_vad_species,
         description='328 virus-associated domain (VAD) species with 2,033 proteins.',
         pk='key', filter=['clade', 'host'], search=['name'], numeric=['taxid', 'n_proteins']),
    dict(id='structures.uniprot.proteins', path=None, format='custom', records=_uniprot_proteins,
         description='Coverage atlas proteins from representative genomes, including those without a model file.',
         pk='accession', filter=[], search=['accession', 'entry', 'organism'], numeric=['length']),
    dict(id='structures.uniprot.reps', path=None, format='custom', records=_uniprot_reps,
         description='11,017 representative protein clusters across 8,787 reference genomes.',
         pk='rep_id', filter=[], search=['rep_id', 'virus', 'protein_id'], numeric=['length', 'n_models']),
    dict(id='structures.uniprot.coverage', path='src/tools/uniprot_structures/webapp/data/virus_coverage.json',
         format='json_list',
         description='Coverage atlas by species: available files, source counts and percentages.',
         pk='organism', filter=[], search=['organism'],
         numeric=['n_proteins', 'n_pdb', 'n_afdb', 'n_rvpsd', 'own_pct', 'any_pct']),
    dict(id='structures.uniprot.index', path=None, format='custom', records=_uniprot_structures_index,
         description='Per-protein structure index (structures_index.tsv, 7,857 plant-virus proteins): '
                     'PDB IDs, AlphaFoldDB model, RVPSD model and BFVD/AF3/self-fold flags. '
                     'Species counts: GET /api/v1/structures/uniprot/summary/{name}.',
         pk='accession', filter=['reviewed', 'organism', 'has_pdb'],
         search=['accession', 'entry', 'organism', 'protein_ids', 'sources'],
         numeric=['length']),

    # ============ proteomes 基因组/蛋白组 ============
    dict(id='proteomes.coverage', path='src/db_builder/genome_proteome/coverage_report.tsv', format='tsv',
         description='11,017 representative proteins with structure-source coverage flags.',
         pk='rep_id', filter=['covered', 'rvpsd', 'pdb', 'afdb', 'bfvd'],
         search=['rep_id', 'protein_id', 'uniprot']),
    dict(id='proteomes.reps', path='src/db_builder/genome_proteome/reps50_with_pid.tsv', format='tsv',
         description='50%-identity representative sequences with RVPSD hit flag.',
         pk='protein_id', filter=['rvpsd_hit'], search=['rep_header', 'protein_id']),

    # ============ coverage / evidence 覆盖与证据层 ============
    dict(id='coverage.matrix', path='data/site/coverage_matrix.json', format='json_list',
         description='Per-species coverage matrix (5,098 species entries, of which 2,233 are official ICTV MSL41 species and the rest working/NCBI names; 4,966 flagged plant-scope) x 10 dimensions: presence flags, '
                     'gap columns, priority score and candidate-evidence count.',
         pk='ictv_name',
         filter=['family', 'has_vector', 'has_photo', 'has_symptom', 'has_dpv', 'plant_scope'],
         search=['ictv_name', 'family', 'genus', 'ncbi_names'],
         numeric=['n_full', 'n_complete', 'n_hosts_curated', 'n_vector_rel', 'primers_count',
                  'structure_proteins', 'photos_count', 'n_papers', 'n_dims_present',
                  'priority_score', 'evidence_count']),
    dict(id='evidence.records', path='data/site/evidence.json', format='json_list',
         description='Beta candidate-evidence records with supporting quotes, source links, automated checks, '
                     'curation status and review flags. Not a validated fact table.',
         pk='id',
         filter=['status', 'dimension', 'fact_type', 'in_plant_scope', 'confidence'],
         search=['species', 'value', 'quote', 'source_title', 'vector_taxon', 'transmission_mode'],
         numeric=['confidence_score', 'check_value_cover']),

    # ============ context 疫情上下文层 ============
    dict(id='context.events', path='data/site/outbreak_context.json', format='json_list',
         description='Outbreak-context events from official reports, curated alerts, signals and regulatory '
                     'notices. Source-specific, no risk score; absence of a report is not absence of disease.',
         pk='event_id',
         filter=['source_id', 'tier', 'status', 'event_type', 'country_iso3', 'official',
                 'virus_ictv_name'],
         search=['title', 'summary', 'pest_name_raw', 'virus_ictv_name', 'country_raw'],
         numeric=['revision']),
    dict(id='context.sources', path='data/site/outbreak_sources.json', format='json_list',
         description='Outbreak-context source registry with tier, access mode, last run, status and license note.',
         pk='source_id',
         filter=['tier', 'access', 'last_status'],
         search=['name', 'source_id', 'update_note', 'license_note']),

    # ============ regulatory 病毒检疫法规（src/knowledge/quarantine_registry）============
    dict(id='regulatory.status', path='data/site/virus_regulatory_status.json', format='json_list',
         description='Plant-virus quarantine/regulatory status: core jurisdictions from official legal/program texts '
                     '(EU 2019/2072 Annex II/IV, China 2007+2021+2024 lists, Japan, Korea, USA, Canada) plus 27 NPPO '
                     'lists indexed from QPests and official national supplements (COL/ZAF/SAU/PAK/KEN).',
         pk='status_id',
         filter=['jurisdiction_id', 'status_group', 'status_raw', 'virus_ictv_name', 'match_status'],
         search=['virus_name_raw', 'virus_ictv_name', 'section', 'eppo_code', 'status_raw'],
         numeric=['year_added']),
    dict(id='regulatory.jurisdictions', path='data/site/virus_regulatory_jurisdictions.json', format='json_list',
         description='Regulatory jurisdiction registry: authority, official source, coverage level and applies_to list.',
         pk='jurisdiction_id',
         filter=['coverage', 'region'],
         search=['jurisdiction_name', 'authority', 'list_name', 'notes']),
    dict(id='regulatory.country-reported', path='data/site/virus_country_reported.json', format='json_dict',
         description='Per-country top-40 plant viruses reported in our own GenBank metadata (not QPD distribution).',
         filter=[], search=[]),
    dict(id='regulatory.summary', path='data/site/virus_regulatory_summary.json', format='json_dict',
         description='Regulatory registry aggregate: entries, viruses, match status, jurisdiction/status/freshness coverage.',
         filter=[], search=[]),

    # ============ protein_annotation 蛋白功能/结构域注释（src/db_builder/protein_annotation）============
    dict(id='protein_annotation.cds', path='analysis/protein_annotation/cds_annot.tsv', format='tsv',
         description='Per-CDS protein function/domain annotation: verbatim vs canonical function, '
                     'Pfam/CDD/VOG architecture, evidence tier, EC, pLDDT, fold class and family context.',
         pk='key',
         filter=['species', 'genus', 'family', 'in_42fam', 'evidence_tier', 'fold_class', 'ec',
                 'family_id', 'function_source', 'structure_orphan', 'conflict'],
         search=['key', 'accession', 'protein_id', 'species', 'canonical_function',
                 'verbatim_function', 'domain_architecture', 'family_consensus'],
         numeric=['family_size', 'family_n_species', 'plddt', 'tm_score']),
    dict(id='protein_annotation.families', path='analysis/protein_annotation/families.tsv', format='tsv',
         description='Cluster-family aggregates: size, species/genera counts, consensus function, '
                     'top domains and exemplar protein.',
         pk='family_id', filter=['families'],
         search=['family_id', 'consensus_function', 'top_domains', 'exemplar_accession', 'exemplar_species'],
         numeric=['family_size', 'n_species', 'n_genera', 'n_members_hyp']),
    dict(id='protein_annotation.heatmap', path='analysis/protein_annotation/heatmap.tsv', format='tsv',
         description='Function-by-family counts backing the domain/function heatmap (family, canonical_function, n).',
         filter=['family'], search=['family', 'canonical_function'], numeric=['n']),
    dict(id='protein_annotation.synonyms', path='analysis/protein_annotation/synonyms.tsv', format='tsv',
         description='Verbatim-to-canonical function synonym mapping with record counts and sources.',
         filter=['canonical'], search=['verbatim_normalized', 'canonical', 'sources'], numeric=['n_records']),
    dict(id='protein_annotation.conflicts', path='analysis/protein_annotation/conflicts.tsv', format='tsv',
         description='Records where verbatim/consensus/syntax evidence disagree, with a review note '
                     '(columns: key, accession, species, family, verbatim, canonical, why).',
         pk='key', filter=['species', 'family'],
         search=['key', 'accession', 'species', 'verbatim', 'canonical', 'why']),
    dict(id='protein_annotation.sign2func', path='analysis/protein_annotation/sign2func.tsv', format='tsv',
         description='Domain signature to most frequent function mapping (signature, type, name, function_text).',
         pk='signature', filter=['type'], search=['signature', 'name', 'function_text'], numeric=['n']),

    # ============ orf_annotation ORF 预测 / 蛋白注释（src/db_builder/orf_annotation）============
    # The module's web app (src/db_builder/orf_annotation/app.py, port 8160) serves these tables as
    # genome maps and ORF cards; the gateway exposes the same tables as datasets.
    dict(id='orf_annotation.demo_orfs',
         path='src/db_builder/orf_annotation/tests/demo3/run2/orfs_annotated.tsv', format='tsv',
         description='Demo run (3 complete plant-virus genomes, 334 ORFs): predicted ORF coordinates, '
                     'canonical function, evidence tier, DIAMOND identity/description and transferred '
                     'Pfam/VOG/VFAM domain architecture. Produced by run_pipeline.sh.',
         pk='orf_id',
         filter=['genome', 'strand', 'tier', 'canonical_function', 'function_source',
                 'function_confidence'],
         search=['orf_id', 'genome', 'canonical_function', 'verbatim', 'domains',
                 'diamond_desc', 'naming_ref'],
         numeric=['start', 'end', 'length', 'diamond_pid', 'diamond_eval']),
    dict(id='orf_annotation.lite_ref',
         path='src/db_builder/orf_annotation/static_data/orfann_lite_ref.tsv', format='tsv',
         description='Local annotation reference: 15,000 proteins subsampled from our 29,053 CDS '
                     '(one row per reference protein with canonical function, species, family, '
                     'sequence family, domain architecture and selection stage). Built by '
                     'src/db_builder/orf_annotation/build_lite_ref.py for the offline web app.',
         pk='ref_id',
         filter=['family', 'in_42fam', 'canonical_function', 'selection', 'evidence_tier'],
         search=['ref_id', 'key', 'accession', 'protein_id', 'species', 'canonical_function',
                 'domains', 'family_consensus'],
         numeric=['aa_len', 'family_size', 'family_n_species']),
]

# ---------------------------------------------------------------------------
# 2026-12-26: every virus-keyed bottom table now carries a stable PVDB-V id;
# expose it as an exact filter on the corresponding API dataset.
# ---------------------------------------------------------------------------
_VIRUS_FK_DATASETS = {
    'isolate.entities', 'isolate.accessions',
    'reference.sequences', 'reference.refseqs', 'reference.clusters',
    'reference.complete', 'reference.names', 'reference.species-canonical',
    'reference.species-crosswalk', 'reference.segments',
    'taxonomy.vmr', 'taxonomy.species', 'taxonomy.plant-crosswalk',
    'taxonomy.begomovirus-components',
    'hosts.range', 'primers.catalog', 'primers.top-species',
    'gallery.photos', 'symptoms.table', 'features.proteins',
    'genes.vsirna', 'associations.pairs', 'network.triplets',
    'vectors.triplets', 'vectors.wur',
    'structures.rvpsd.species', 'structures.rvpsd.proteins',
    'structures.vad.species', 'structures.uniprot.proteins',
    'structures.uniprot.reps', 'structures.uniprot.index',
    'structures.uniprot.coverage',
    'coverage.matrix', 'evidence.records', 'context.events',
    'regulatory.status', 'literature.curated', 'onekp.associations',
    'orf_annotation.lite_ref',
    'protein_annotation.cds', 'protein_annotation.families',
    'protein_annotation.conflicts', 'pamir.predictions',
}
for _vds in DATASETS:
    if _vds.get('id') in _VIRUS_FK_DATASETS and 'virus_id' not in (_vds.get('filter') or []):
        _vds['filter'] = list(_vds.get('filter') or []) + ['virus_id']

# ---------------------------------------------------------------------------
# PASSTHROUGH —— 结构化 JSON 文档原样透出（支持 ?pretty，ETag 协商缓存）
# ---------------------------------------------------------------------------

PASSTHROUGH = {
    'qpd': {
        'taxa': ('data/site/qpd_virus_taxa.json', 'QPD-derived Viruses/Viroids taxon index (808 records; provenance and local match flags).'),
        'countries': ('data/site/qpd_countries.json', 'QPD country/region source index (231 records; file status and links).'),
    },
    'viruses': {
        'directory': ('data/site/virus_directory.json', 'Plant-scope virus directory: taxonomy, sequence/host/country counts, regulatory status and data assets.'),
    },
    'hosts': {
        'tree': ('data/site/host_tree.json', 'Host-plant taxonomy tree (Cultivated/Wild, crop categories, families, host-virus counts).'),
    },
    'stats': {
        'platform': ('data/site/platform_stats.json', '17 platform-level headline stats (monthly refresh).'),
        'dashboard': ('data/site/dashboard_stats.json', 'Reference DB KPIs and distributions (full vs ref).'),
        'charts': ('data/site/chart_data.json', 'Lightweight chart aggregates for the portal.'),
        'site': ('data/site/site_stats.json', 'Legacy 7-item site stats.'),
        'visitors': ('data/site/visitor_map.json', 'Visitor countries (privacy-light aggregate).'),
        'ingest': ('data/site/incremental_status.json', 'NCBI monthly incremental ingest status.'),
    },
    'geo': {
        'world': ('data/site/world.json', 'World GeoJSON used by the map views (1 MB).'),
    },
    'eve': {
        'landscape': ('src/web/site/eve/data/eve_landscape.json', 'EVE overview: 150,136 loci, taxa, host families, matrices.'),
        'phylo': ('src/web/site/eve/data/eve_phylo.json', 'EVE RT phylogeny: Newick tree and nearest-reference analysis.'),
        'dynamics': ('src/web/site/eve/data/eve_dynamics.json', 'EVE past/present quadrants, amplification and rarefaction.'),
    },
    'genes': {
        'classified': ('src/web/site/genes/data/all_genes_classified.json', 'All classified genes: nlr/srna/ups/mirna arrays.'),
        'refplant': ('src/web/site/genes/data/refplant_nlr_data.json', 'RefPlantNLR 415 genes with domains, exons and structure.'),
        'nlr-validated': ('src/web/site/genes/data/antiviral_nlr_validated.json', '59 experimentally validated antiviral NLRs.'),
        'uniprot-refs': ('src/web/site/genes/data/nlr_uniprot_refs.json', 'UniProt NLR entries with PMID references.'),
        'ups-references': ('src/web/site/genes/data/ups_references.json', 'UPS family definitions and key references.'),
        'manifest': ('src/web/site/genes/data/files_manifest.json', 'Download manifest of all gene-module files.'),
    },
    'associations': {
        'stats': ('src/web/site/association/associations.json', 'Full association document: meta/stats, vtax, htax, pairs. '
                  'For queryable pairs use dataset associations.pairs.'),
    },
    'network': {
        'graph': ('src/web/site/network/network.json', 'Full network document: triplets, taxonomies, aliases, DOIs, links.'),
    },
    'phylo': {
        'taxonomy': ('src/web/site/phylo/taxonomy_tree.json', 'ICTV taxonomy tree: 22,328 nodes, 17,554 species.'),
        'molecular': ('src/web/site/phylo/molecular_trees.json', '38 molecular trees across 25 families (Newick + stats).'),
        'families': ('src/web/site/phylo/molecular/families/family_index.json', 'Per-family tree index with coverage stats.'),
        'genus-map': ('src/web/site/phylo/molecular/genus_map.json', 'Leaf-label to genus mapping for all molecular trees.'),
        'ictv-manifest': ('src/web/site/phylo/ictv_raw/manifest.json', 'Local mirror manifest of ICTV alignments/trees.'),
    },
    'pamir': {
        'stats': ('src/tools/pamirdb/data/mirna/plant_mirnas_full_stats.json', 'miRNA library totals.'),
        'viral-mirnas': ('src/tools/pamirdb/data/viral_mirnas.json', 'Known viral miRNAs by virus.'),
    },
    'literature': {
        'years': ('src/knowledge/literature_tracker/web/data/index.json', 'Per-year curated paper counts and files.'),
        'stats': ('src/knowledge/literature_tracker/web/data/stats.json', 'Curated vs master corpus totals and by-year counts.'),
        'trends': ('src/knowledge/literature_tracker/web/data/trend_milestones.json', 'Research-trend milestones extracted by AI.'),
    },
    'structures': {
        'uniprot-stats': ('src/tools/uniprot_structures/webapp/data/stats.json', 'UniProt atlas build stats.'),
        'fullatom-map': ('src/tools/rvpsd_structures/webapp/data/fullatom_map.json', 'Protein to full-atom model directory map (25,743 entries).'),
    },
}

# ---------------------------------------------------------------------------
# SERVICES —— 独立 Web 服务目录（声明式；非数据集，不产生 /api/v1/<模块>/<名称>）
# 字段：id 服务标识；label 显示名；public_url 对外入口；local_url 本机回环；
#       health 健康检查路径（拼在 public_url / local_url 之后）；
#       capability 能力标签；description 一句话说明。
# 注：app.py 目前只消费 DATASETS/PASSTHROUGH/CUSTOM_ROUTES，本表供目录扩展与运维对账。
# ---------------------------------------------------------------------------

SERVICES = [
    # ============ ncbisub 提交包生成（src/db_builder/ncbi_submission，:8170）============
    # 输入：identify 分类 job（/identify/submission_export/<id>）或 orfann ORF job
    # （/ncbi_export/<id>）；输出：GenBank 提交包 .fsa/.tbl/.sqn + BankIt 表。
    dict(id='ncbisub', label='NCBI Submission',
         public_url='http://39.106.101.94/ncbisub/',
         local_url='http://127.0.0.1:8170/',
         health='/ncbisub/healthz',
         capability=['submission'],
         description='NCBI 提交包生成（病毒鉴定+ORF 注释 → GenBank 提交包 .fsa/.tbl/.sqn/BankIt 表）'),
]

# ---------------------------------------------------------------------------
# CUSTOM_ROUTES —— 手写端点元数据（处理函数在 app.py；此处仅供目录与 OpenAPI）
# ---------------------------------------------------------------------------

CUSTOM_ROUTES = [
    ('/api/v1', 'GET', 'Endpoint catalog: every module, dataset, count and column list.'),
    ('/api/v1/health', 'GET', 'Liveness probe.'),
    ('/api/v1/isolates', 'GET', 'PVDB-I isolate entity list (alias of /api/v1/isolate/entities). '
                                'Params: status=active|review, species_ictv, family, multi_host, q, '
                                'sort (default n_accessions), order (default desc), page, page_size.'),
    ('/api/v1/isolates/{isolate_id}', 'GET', 'One PVDB-I isolate entity by ID, with its review status.'),
    ('/api/v1/isolates/{isolate_id}/accessions', 'GET', 'Member accessions of one PVDB-I isolate entity '
                                                       '(accession, segment, length, host, country, date).'),
    ('/api/v1/openapi.json', 'GET', 'OpenAPI 3.0.3 specification (JSON), generated from the registry.'),
    ('/api/v1/openapi.yaml', 'GET', 'OpenAPI 3.0.3 specification (YAML), same document as openapi.json.'),
    ('/api/v1/reference/sequence', 'GET', 'Sequence residues for ?accessions=A,B,C (max 50). Params: format=json|fasta, source=auto|ref|full.'),
    ('/api/v1/reference/sequence/{accession}', 'GET', 'Sequence residues for one accession (versioned or versionless). Params: format=json|fasta, source=auto|ref|full.'),
    ('/api/v1/search', 'GET', 'Global cross-module search over 36,549 index records. Params: q (required), type, limit.'),
    ('/api/v1/{module}/{name}/aggregate', 'GET', 'Grouped counts for any dataset. Params: group_by=col1[,col2[,col3]] (required, 1-3 columns), the dataset filter columns, q, limit (default 50, max 200). Returns data:[{<group cols>, count}] sorted by count desc, with meta.group_by/total_groups/returned.'),
    ('/api/v1/suggest', 'GET', 'Heuristic as-you-type completion over the global index: exact > prefix > word-start > substring > alias > fuzzy correction, ranked by popularity and type order. Params: q (required), type, limit (default 10, max 30).'),
    ('/api/v1/compounds', 'GET', '1,670 antiviral compounds with virus/pair/paper counts. Params: q, sort, order, page, page_size.'),
    ('/api/v1/compounds/{name}', 'GET', 'One antiviral compound with its full virus/evidence list.'),
    ('/api/v1/chem/stats', 'GET', 'Chemistry layer stats: PubChem mapping, SMILES, activity rows, virus links.'),
    ('/api/v1/chem/compounds', 'GET', 'Chemistry-enriched compounds (PubChem CID/SMILES/formula/MW/XLogP/TPSA + activities). Params: q, virus, has_smiles, has_activity, mapped, sort, order, page, page_size.'),
    ('/api/v1/chem/compounds/{id}', 'GET', 'One compound by PVDB-C id or name with chemistry, viruses and explicit activity rows.'),
    ('/api/v1/chem/similar', 'GET|POST', 'Tanimoto similarity search over Morgan r=2/2048 fingerprints. Params: smiles (required), top, threshold.'),
    ('/api/v1/chem/targets', 'GET', 'Target entities PVDB-T (UniProt atlas + RVPSD models): kind/source/virus filters. Params: q, kind, source, virus, page, page_size.'),
    ('/api/v1/chem/targets/{id}', 'GET', 'One target by PVDB-T id or UniProt accession.'),
    ('/api/v1/chem/inducers', 'GET', 'Immunity inducers PVDB-I (cleaned from the in-house Excel): type/virus filters, mechanism tags, compound links. Params: q, type, virus, page, page_size.'),
    ('/api/v1/chem/inducers/{id}', 'GET', 'One inducer by PVDB-I id.'),
    ('/api/v1/chem/literature', 'GET', 'Compound x virus x activity harvest over the tracked corpus (33,325 papers). Params: q, compound, virus, year, has_activity, page, page_size.'),
    ('/api/v1/chem/general-antiviral-stats', 'GET', 'Merged general antiviral layer stats: 24,925 compounds (PVDCDB general background 24,595 + avMpNp 209 + AVPCD 266; deduplicated), 24,863 with SMILES, 70,134 activity-row counts, source-presence and overlap/new counts.'),
    ('/api/v1/chem/general-antivirals', 'GET', 'General antiviral compounds (not plant-virus-specific): PVDCDB background + avMpNp + AVPCD merged by InChIKey / PubChem CID / normalized name. Params: q (name/formula/id/CID/ChEMBL/source id), source=pvd|avmpnp|avpcd (comma-separated allowed), has_activity, has_structure, sort=name|mw|virus_count|activity_rows|active_rows|target_count, order, page, page_size.'),
    ('/api/v1/chem/general-antivirals/{id}', 'GET', 'One general antiviral compound by compound id, source record id or exact name: list fields + SMILES, InChIKey, CAS, RDKit descriptors, NP class, targets/organisms and provenance refs (avMpNp plant/virus records, AVPCD plant/disease records).'),
    ('/api/v1/chem/pvdcdb-stats', 'GET', 'Legacy PVDCDB full molecule-layer stats (24,982 molecules incl. 387 plant_virus_direct). The site now exposes the plant subset through /chem/compounds and the general subset through /chem/general-antivirals.'),
    ('/api/v1/chem/pvdcdb-molecules', 'GET', 'Legacy PVDCDB molecule-layer endpoint (24,982 rows). Prefer /api/v1/chem/general-antivirals for the deduplicated general layer. Params: q, scope, type, has_activity, has_structure, sort, order, page, page_size.'),
    ('/api/v1/chem/pvdcdb-molecules/{id}', 'GET', 'Legacy: one PVDCDB molecule by AVD-* public id, ChEMBL id, CID or exact name.'),
    ('/api/v1/chem/compound-targets', 'GET', 'ChEMBL-imported compound-target relations (5,655 virus-organism rows; organism_scope=plant filters to plant-virus organisms). Params: organism_scope, compound, organism, standard_type, q, page, page_size.'),
    ('/api/v1/diseases', 'GET', 'Disease entities PVDB-D. Data source priority at read time: curated_v5 > curated_v4 > curated_v3 > curated_v2 > curated > validated > scoped > raw (meta.data_source names the file). curated_v5 = v4 (378 diseases / 510 links: DPV/EPPO + PlantPAD 18 content modules) plus PVDCDB symptom blocks on 91 exact-name matches; curated_v4 remains the PlantPAD-only layer. Params: q, virus, source, confidence, scope, evidence, sort, order, page, page_size. evidence=supported (default: curated/supported/plantpad) | candidate (full reviewed pool) | all (incl. rejected); ignored with meta.evidence_note when no audited layer exists.'),
    ('/api/v1/diseases/stats', 'GET', 'Disease layer stats: curated/validated counts, evidence_counts (incl. plantpad), PVDCDB symptom-layer counts, the 150-link pre-gating audit (11.3% strict precision) and the 364-link manual curation audit (supported tier 88.9% true). meta.data_source names the file in use.'),
    ('/api/v1/diseases/{id}', 'GET', 'One disease by PVDB-D id or exact name with every virus co-occurrence link (source, match, DOI/PMID, snippet, evidence_status=supported/candidate/rejected/plantpad/unverified, gate_reasons when audited). PlantPAD-derived/enriched entities carry a plantpad block (18 content modules, images, references); name-matched entities carry a pvdcdb block (AVD-D id, 15-class symptom assignments, name-rule caveat, image URLs).'),
    ('/api/v1/pvdcdb/stats', 'GET', 'PVDCDB symptom-layer stats: 4,831 diseases, 4,870 disease-symptom links, 15 observed classes (source declares 16; AVD-S00001 has no relations), assignment methods (all disease_name_rule_mapping), 1,757 unspecified links, 91 exact-name matches to PVDB-D, 1,812 image URLs.'),
    ('/api/v1/pvdcdb/symptoms', 'GET', 'The 15 PVDCDB standardized symptom classes with bilingual labels, per-class link counts and equivalents in this platform 76-term symptom vocabulary. No prose description exists in PVDCDB.'),
    ('/api/v1/pvdcdb/diseases', 'GET', 'PVDCDB disease records (4,831) with rule-assigned symptom classes, virus/host counts and image URLs. Params: q (name/symptom), symptom (e.g. symptom_mosaic), page, page_size (default 50, max 500). Assignments are inferred from disease names, not field observations.'),
    ('/api/v1/pvdcdb/diseases/{id}', 'GET', 'One PVDCDB disease by AVD-D public id (e.g. AVD-D04430) with its symptom classes, image URLs and virus cross-references.'),
    ('/api/v1/plantpad', 'GET', 'PlantPAD disease-module layer (46 records; 18 modules each). Returns identity, host, resolved pathogen group and per-module character counts. Params: q, host, taxon (virus|viroid|fungus|bacterium|unknown), module (only records where that module has text), page, page_size (default 50, max 200). Source: plantpad.samlab.cn public JSON API.'),
    ('/api/v1/plantpad/stats', 'GET', 'PlantPAD layer stats: 46 records, module fill counts and total characters, 1,459 images (with phenotype labels/captions), 362 references, and the taxon split (PlantPAD labels every record virus; the builder resolves the pathogen group from the record text and reports disagreements).'),
    ('/api/v1/plantpad/{id}', 'GET', 'One PlantPAD record by plantpad_id: all module bodies (HTML-stripped), inline + section references, phenotype tags, host, taxon resolution with evidence, source URL.'),
    ('/api/v1/plantpad/modules/{key}', 'GET', 'Flat view of one PlantPAD module across all 46 records (18 keys: definition_types, structure_mode, mode_of_transmission, period_environmental, environmental_conditions, development_process, overwintering, symptoms, signs, resistance_level, infection_mechanism, genes_bacteria, apid_detection, type_of_disease, chemical_control, physical_measures, biological_control, agricultural_control). Params: taxon, host, page, page_size. Use this to feed disease-control views without changing the 12-category control vocabulary (which is quarantine/detection oriented).'),
    ('/api/v1/plantpad/{id}/images', 'GET', 'Symptom images of one PlantPAD record: URL (COS), size, dimensions, phenotype labels (colour/texture/morphology) and the generated caption. 1,459 images across 46 records.'),
    ('/api/v1/control/stats', 'GET', 'Control & detection layer stats: the 12 PVDCDB categories (records, viruses, coverage_level, datasheet_records) plus datasheet counts, from control_index_v2.json (EPPO datasheet merge) or the base control_index.json when v2 is absent. meta.data_source names the file read. Layer covers management measures and detection methods, not drugs.'),
    ('/api/v1/control/records', 'GET', 'Control & detection records PVDB-M. Params: category (12 keys), q (action_text/virus/method_label fuzzy), virus (exact), evidence (comma-separated official_status|sentence_quote|datasheet_quote|review_text|in_silico_design|keyword), page, page_size (default 50, max 500).'),
    ('/api/v1/control/categories', 'GET', 'The 12 control/detection categories with records, viruses, coverage_level, coverage_rank and datasheet record counts.'),
    ('/api/v1/litmin/stats', 'GET', 'Literature-mining layers overview (vector/host/impact/resistance): per-layer stats and manual-audit precision from data/site/literature_mining_audit.json.'),
    ('/api/v1/litmin/vector', 'GET', 'Vector-transmission edges mined from 33,325 abstracts (transmission_stated vs detection_only; audited 90%). Params: q, virus, evidence=supported|candidate, page, page_size (max 500).'),
    ('/api/v1/litmin/host', 'GET', 'Host-association edges (natural/experimental/detection tiers; tightened list-host rules, re-audit 30/30). Params: q, virus, evidence=supported|candidate, page, page_size.'),
    ('/api/v1/litmin/impact', 'GET', 'Quantified yield-loss/economic-impact claims (percent/currency/qualitative; audited 92.5%). Params: q, virus, evidence, page, page_size.'),
    ('/api/v1/litmin/resistance', 'GET', 'Host resistance/susceptibility/tolerance claims with cultivar/gene notes (Sw-5b, Tm-1, Ty2, Rx, N...; audited 90%). Params: q, virus, evidence, page, page_size.'),
    ('/api/v1/mirna/stats', 'GET', 'miRNA target layer stats (PAmiRDB: custom Smith-Waterman alignment engine + heuristic recheck, NOT a multi-tool consensus): miRNAs, viruses, predicted edges, by_consensus (MEDIUM share), by_status, linked PVDB-T targets and host species. Reads data/site/mirna_target_index.json; meta.data_source names the file. Missing file returns 404 with "layer building, check src/tools/mirna_targets". Predictions, not experimental validation.'),
    ('/api/v1/mirna/edges', 'GET', 'Predicted host-miRNA -> viral target edges from data/site/mirna_target_index.json (218,466 orientation-fixed predictions; passed through unchanged). Params: q (edge_id/miRNA/virus/gene/product/host), consensus (HIGH|MEDIUM|LOW), status, seed_perfect (true|false|1|0|yes|no), host (exact host_species), virus (substring of name/accession), gene (substring), tier (all|core|medium|low; core = 14,314-edge high-confidence subset), page, page_size (default 50, max 500). PVDB-T links are name-based inferences, not experimental evidence.'),
    ('/api/v1/mirna/chain', 'GET', 'Host-virus miRNA chain aggregates from data/site/mirna_host_chain.json: stats (host species, host-virus pairs, edges, strong edges, loops, top hosts, gene distribution) and paginated pairs (host_species, virus, n_mirna, n_edges, strong_edges, top_mirnas, genes_targeted). Params: host (exact), virus (substring), tier (all|core; core uses mirna_host_chain_core.json), page, page_size (default 50, max 500), include_loops (1 to include the full loops array; meta.loops_total is always present). meta.data_source names the file; missing file returns 404 with the build hint.'),
    ('/api/v1/mirna/antiviral', 'GET', 'CMV esiRNA worked example from NAR 2025 gkaf136 (Knoblich et al., Tables 1-2): 46 virus-derived functional siRNAs, not host miRNAs and not predictions. Includes guide/passenger sequences, AGO arm, slicer cleavage %, symptom-free plant %, edsRNA membership, CMV Fny reference coordinates, local plant-miRNA exact/nearest-match audit, and source metadata. Params: q, rna (RNA2|RNA3), ago (AGO1|AGO2), candidate, edsrna, page, page_size (default 50, max 500). Missing layer returns 404 with the build hint.'),
    ('/api/v1/pamir/genomes/{accession}', 'GET', 'One viral genome with full gene annotation.'),
    ('/api/v1/structures/rvpsd/species/{name}', 'GET', 'One species with its full protein-model list.'),
    ('/api/v1/structures/vad/species/{key}', 'GET', 'One VAD species with its full protein list.'),
    ('/api/v1/structures/uniprot/summary/{name}', 'GET', 'Species-level structure counts from structures_index.tsv: unique PDB IDs, AFDB models, RVPSD models, total = PDB + AFDB + RVPSD. Accepts common name, acronym, or ICTV binomial.'),
    ('/api/v1/phylo/molecular/{family}', 'GET', 'All molecular trees for one virus family.'),
    ('/api/v1/literature/years/{year}', 'GET', 'Curated papers for one year (e.g. 2024).'),
    ('/api/v1/differential/lexicon', 'GET', 'Host + symptom differential dictionary: 51 symptom tags (bilingual aliases), host alias map and top 500 hosts.'),
    ('/api/v1/differential/search', 'GET', 'Host + symptom -> candidate plant viruses. Params: host (Latin/common/Chinese), symptoms (comma-separated tags or Chinese), limit (default 50, max 200), include_review (0/1).'),
]

MODULE_LABELS = {
    'viruses': 'Stable virus identities (PVDB-V) and alias registry',
    'isolate': 'Isolate entities (PVDB-I): sequence-derived isolate groups with member accessions, hosts and countries',
    'reference': 'Reference sequences (GenBank, curated ref, clusters)',
    'taxonomy': 'ICTV taxonomy (VMR MSL41)',
    'hosts': 'Host range analysis',
    'onekp': 'OneKP virus-host association analysis',
    'primers': 'PCR/qPCR primer catalog',
    'gallery': 'Symptom photo gallery',
    'compounds': 'Antiviral compounds',
    'chem': 'Antiviral chemistry (PubChem fields + explicit activity seeds)',
    'diseases': 'Disease entities (PVDB-D) with source-linked virus co-occurrence evidence',
    'control': 'Control & detection: management measures and detection methods (not drugs)',
    'mirna': 'Host miRNA targets and host-virus chains (PAmiRDB: custom SW-DP engine + heuristic recheck)',
    'search': 'Global search',
    'stats': 'Platform statistics',
    'geo': 'Geographic data',
    'eve': 'Endogenous viral elements (EVE)',
    'genes': 'Antiviral genes (NLR/sRNA/UPS/miRNA)',
    'associations': 'Host-virus associations',
    'network': 'Interaction networks',
    'vectors': 'Vector-virus-host database',
    'pamir': 'Plant miRNA & viral targets (PAmiRDB)',
    'literature': 'Literature tracker',
    'phylo': 'Phylogenetics',
    'structures': 'Protein structures (RVPSD/VAD/UniProt)',
    'proteomes': 'Genome/proteome clusters',
    'coverage': 'Per-species coverage matrix and gap triage',
    'evidence': 'Source-linked candidate evidence (beta)',
    'context': 'Outbreak context: official reports, alerts, signals, regulatory notices',
    'regulatory': 'Virus quarantine/regulatory status curated from official legal/program texts',
    'protein_annotation': 'Protein function/domain annotation (Protein Cards, families, heatmap)',
    'orf_annotation': 'ORF prediction & protein annotation (genome maps, ORF cards, benchmarks)',
}


def datasets_by_module():
    out = {}
    for ds in DATASETS:
        out.setdefault(ds['id'].split('.', 1)[0], []).append(ds)
    return out
