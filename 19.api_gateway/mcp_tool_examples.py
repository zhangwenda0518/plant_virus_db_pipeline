# -*- coding: utf-8 -*-
"""Example data for every MCP tool, resource and prompt.

This module is the single source of truth for the comprehensive tool test
(``mcp_tools_test.py``) and doubles as executable documentation: every entry
below is a real, verified input against the deployed API snapshot.

Structure
---------
EXAMPLES        tool name -> ordered list of cases
                case = {
                    'case':  short stable id,
                    'args':  exact tool arguments,
                    'expect': declarative assertions (see mcp_tools_test.py),
                    'doc':   one-line intent (optional),
                }
                Cases whose ``args`` contain ``{plans.<case>}`` are resolved at
                run time from the plan_id produced by an earlier agent_plan case.

RESOURCES       MCP resource URIs with example parameters
PROMPTS         MCP prompt names with example arguments

The dataset keys used here (reference.refseqs, primers.catalog, ...) come from
``api_catalog()``; sample values (MW365399.1, Potyviridae, TYLCV, ...) were
verified against the live catalog.  Counts are not asserted as literals — the
suite only asserts positive/structural facts so it survives nightly rebuilds.
"""

# ---------------------------------------------------------------------------
# Tool examples
# ---------------------------------------------------------------------------
EXAMPLES = {
    # ------------------------------------------------------------------
    # 1. api_catalog — discovery, every call starts here
    # ------------------------------------------------------------------
    'api_catalog': [
        dict(case='all', doc='Full catalog: modules, datasets, columns, pk.',
             args={},
             expect=dict(json=True, keys=['name', 'version', 'modules'],
                         min_len=5000, check='catalog')),
        dict(case='module_reference', doc='Filter to the reference module.',
             args={'module': 'reference'},
             expect=dict(json=True, keys=['modules'], check='catalog')),
        dict(case='module_primers', doc='Filter to the primers module.',
             args={'module': 'primers'},
             expect=dict(json=True, keys=['modules'], check='catalog')),
        dict(case='error_unknown_module', doc='Unknown module must be rejected.',
             args={'module': 'nosuchmodule'},
             expect=dict(error='unknown module')),
    ],

    # ------------------------------------------------------------------
    # 1b. aggregate_dataset — grouped counts without paging all rows
    # ------------------------------------------------------------------
    'aggregate_dataset': [
        dict(case='refseqs_by_family',
             doc='Group curated refseqs by VMR family.',
             args={'dataset': 'reference.refseqs', 'group_by': 'VMR_Family', 'limit': 5},
             expect=dict(json=True, keys=['meta', 'data'])),
        dict(case='sequences_filtered_group',
             doc='Two-column grouping on filtered GenBank sequence records.',
             args={'dataset': 'reference.sequences', 'group_by': 'Family',
                   'filters': {'Family': 'Potyviridae'}, 'limit': 3},
             expect=dict(json=True, keys=['meta', 'data'])),
    ],

    # ------------------------------------------------------------------
    # 2. dataset_query — filters, search, sort, fields, pagination
    # ------------------------------------------------------------------
    'dataset_query': [
        dict(case='refseqs_filter_fields_sort',
             doc='Family filter + column subset + descending numeric sort.',
             args={'dataset': 'reference.refseqs',
                   'filters': {'VMR_Family': 'Potyviridae'},
                   'fields': 'Accession,Species_ICTV,Length',
                   'sort': 'Length', 'order': 'desc', 'page_size': 3},
             expect=dict(json=True, check='rows', rows_exact=3,
                         total_positive=True, fields_only=True,
                         sort_desc='Length')),
        dict(case='sequences_family',
             doc='Main 213k-row table filtered by Family.',
             args={'dataset': 'reference.sequences',
                   'filters': {'Family': 'Geminiviridae'}, 'page_size': 5},
             expect=dict(json=True, check='rows', total_positive=True,
                         rows_at_most=5)),
        dict(case='primers_family',
             doc='Primer catalog filtered by virus family.',
             args={'dataset': 'primers.catalog',
                   'filters': {'Family': 'Potyviridae'},
                   'fields': 'Species,Family,Num_Seqs', 'page_size': 3},
             expect=dict(json=True, check='rows', total_positive=True,
                         fields_only=True)),
        dict(case='associations_pairs',
             doc='Custom composite dataset (virus-host pairs).',
             args={'dataset': 'associations.pairs',
                   'filters': {'virus_family': 'Geminiviridae'}, 'page_size': 3},
             expect=dict(json=True, check='rows', total_positive=True)),
        dict(case='genes_vsirna',
             doc='VSIRNA dataset with an abbreviation filter.',
             args={'dataset': 'genes.vsirna',
                   'filters': {'Virus_Abbr': 'PVY'}, 'page_size': 2},
             expect=dict(json=True, check='rows', total_positive=True)),
        dict(case='hosts_range_sort',
             doc='Host range sorted by Num_Hosts descending.',
             args={'dataset': 'hosts.range', 'sort': 'Num_Hosts',
                   'order': 'desc', 'page_size': 3},
             expect=dict(json=True, check='rows', total_positive=True,
                         sort_desc='Num_Hosts')),
        dict(case='primers_q',
             doc='Fuzzy search over the primer catalog search columns.',
             args={'dataset': 'primers.catalog', 'q': 'Potyvirus',
                   'page_size': 2},
             expect=dict(json=True, check='rows', rows_at_most=2)),
        dict(case='names_q',
             doc='Search the 49k name-mapping table by acronym.',
             args={'dataset': 'reference.names', 'q': 'TYLCV', 'page_size': 3},
             expect=dict(json=True, check='rows', total_positive=True)),
        dict(case='pagination',
             doc='Second page keeps the requested page/size.',
             args={'dataset': 'reference.refseqs', 'page': 2, 'page_size': 2},
             expect=dict(json=True, check='rows', page=2, rows_exact=2)),
        dict(case='or_filter',
             doc='List filter value = OR semantics.',
             args={'dataset': 'reference.refseqs',
                   'filters': {'Species_ICTV': ['Begomovirus coheni',
                                                'Potyvirus yituberosi']},
                   'page_size': 3},
             expect=dict(json=True, check='rows', total_positive=True)),
        dict(case='unknown_column_notes',
             doc='Unknown filter must be reported in meta.notes, not silently dropped.',
             args={'dataset': 'reference.refseqs',
                   'filters': {'Nosuch_Column': 'x'}, 'page_size': 1},
             expect=dict(json=True, check='rows', ignored_notes=True)),
        dict(case='error_no_module',
             doc='Dataset id without "module." prefix is rejected locally.',
             args={'dataset': 'nope'},
             expect=dict(error='module.name')),
        dict(case='error_unknown_dataset',
             doc='Valid shape but unknown dataset surfaces the API 404.',
             args={'dataset': 'reference.nosuchdataset'},
             expect=dict(error='404')),
    ],

    # ------------------------------------------------------------------
    # 3. get_record — primary-key lookup
    # ------------------------------------------------------------------
    'get_record': [
        dict(case='refseqs_docstring_example',
             doc='The docstring example must resolve on the live snapshot.',
             args={'dataset': 'reference.refseqs', 'key': 'MW080369.1'},
             expect=dict(json=True, check='record', field='Accession',
                         value='MW080369.1')),
        dict(case='sequences_full_row',
             doc='Main table full row (metadata + host + title).',
             args={'dataset': 'reference.sequences', 'key': 'MW365399.1'},
             expect=dict(json=True, check='record', field='Accession',
                         value='MW365399.1')),
        dict(case='refseqs_second_key',
             doc='A second known key guards against hard-coded single-row passing.',
             args={'dataset': 'reference.refseqs', 'key': 'MW365399.1'},
             expect=dict(json=True, check='record', field='Accession',
                         value='MW365399.1')),
        dict(case='error_unknown_key',
             doc='Unknown accession must be a 404, not an empty row.',
             args={'dataset': 'reference.refseqs', 'key': 'MW000000.0'},
             expect=dict(error='404')),
    ],

    # ------------------------------------------------------------------
    # 4. fetch_document — raw JSON documents / custom endpoints
    # ------------------------------------------------------------------
    'fetch_document': [
        dict(case='stats_platform',
             doc='Headline counts used in citations.',
             args={'path': 'stats/platform'},
             expect=dict(json=True, keys=['generated', 'stats'],
                         gte={'stats.reference_records': 1,
                              'stats.full_sequences': 1})),
        dict(case='stats_dashboard',
             doc='Reference-DB KPI dashboard.',
             args={'path': 'stats/dashboard'},
             expect=dict(json=True, keys=['full'],
                         gte={'full.kpis.sequences': 1})),
        dict(case='phylo_taxonomy',
             doc='296k taxonomy document: must come back as a valid-JSON envelope.',
             args={'path': 'phylo/taxonomy'},
             expect=dict(json=True, check='envelope',
                         eq={'truncated': True},
                         contains=['meta', 'tree'])),
        dict(case='phylo_molecular_family',
             doc='Molecular trees for one family.',
             args={'path': 'phylo/molecular/Potyviridae'},
             expect=dict(json=True, keys=['data'],
                         eq={'data.family': 'Potyviridae'})),
        dict(case='pamir_genome',
             doc='One annotated viral genome with gene list.',
             args={'path': 'pamir/genomes/NC_116488'},
             expect=dict(json=True, keys=['data'],
                         contains=['NC_116488'])),
        dict(case='literature_year',
             doc='1.8M bare list: rows are trimmed into a valid-JSON envelope.',
             args={'path': 'literature/years/2024'},
             expect=dict(json=True, check='truncated_list')),
        dict(case='virus360_document',
             doc='Cross-module profile through the document path.',
             args={'path': 'virus360/TYLCV'},
             expect=dict(json=True, keys=['ok', 'canonical', 'sections'])),
        dict(case='openapi_json_pretty',
             doc='60k cap must truncate and flag the huge OpenAPI document.',
             args={'path': 'openapi.json', 'pretty': True},
             expect=dict(contains=['openapi', 'truncated'])),
        dict(case='error_unknown_document',
             doc='Unknown document path surfaces 404.',
             args={'path': 'stats/nosuchdoc'},
             expect=dict(error='404')),
    ],

    # ------------------------------------------------------------------
    # 5. global_search — cross-module discovery
    # ------------------------------------------------------------------
    'global_search': [
        dict(case='tylcv',
             doc='Acronym search across all index types.',
             args={'q': 'tylcv', 'limit': 3},
             expect=dict(json=True, check='hits', max_hits=3)),
        dict(case='gene_nlr',
             doc='Typed search restricted to genes.',
             args={'q': 'NLR', 'record_type': 'gene', 'limit': 5},
             expect=dict(json=True, check='hits', max_hits=5,
                         contains=['gene'])),
        dict(case='mosaic',
             doc='Symptom keyword search.',
             args={'q': 'mosaic', 'limit': 10},
             expect=dict(json=True, check='hits', max_hits=10)),
        dict(case='limit_clamped',
             doc='MCP clamps limit to 100; 77k result is trimmed but stays valid JSON.',
             args={'q': 'virus', 'limit': 500},
             expect=dict(json=True, check='hits', max_hits=100,
                         eq={'meta.truncated': True})),
        dict(case='error_empty_q',
             doc='Empty q must surface the API 400.',
             args={'q': ''},
             expect=dict(error='400')),
    ],

    # ------------------------------------------------------------------
    # 6. suggest — as-you-type completion
    # ------------------------------------------------------------------
    'suggest': [
        dict(case='partial_name',
             doc='Incomplete common name.',
             args={'q': 'tomato spo', 'limit': 5},
             expect=dict(json=True, check='hits', max_hits=5)),
        dict(case='acronym',
             doc='Acronym alias expansion.',
             args={'q': 'CTV', 'limit': 5},
             expect=dict(json=True, check='hits', max_hits=5)),
        dict(case='typed_virus',
             doc='Prefix + record_type filter.',
             args={'q': 'poty', 'record_type': 'virus', 'limit': 5},
             expect=dict(json=True, check='hits', max_hits=5)),
        dict(case='limit_clamped',
             doc='MCP clamps suggest limit to 30.',
             args={'q': 'virus', 'limit': 100},
             expect=dict(json=True, check='hits', max_hits=30)),
        dict(case='error_empty_q',
             doc='Empty q must surface the API 400.',
             args={'q': ''},
             expect=dict(error='400')),
    ],

    # ------------------------------------------------------------------
    # 7. resolve_virus_name — common name -> ICTV canonical name
    # ------------------------------------------------------------------
    'resolve_virus_name': [
        dict(case='acronym_tylcv',
             doc='Acronym resolves to a name-mapping row.',
             args={'query': 'TYLCV'},
             expect=dict(json=True, check='names')),
        dict(case='common_name',
             doc='Common name with surrounding words.',
             args={'query': 'Tomato yellow leaf curl'},
             expect=dict(json=True, check='names',
                         contains=['ICTV_Name'])),
        dict(case='canonical_input',
             doc='Canonical species name still resolves.',
             args={'query': 'Begomovirus coheni'},
             expect=dict(json=True, check='names')),
        dict(case='potato_virus_y',
             doc='Common name -> Potyvirus yituberosi.',
             args={'query': 'potato virus Y'},
             expect=dict(json=True, check='names',
                         contains=['Potyvirus yituberosi'])),
        dict(case='no_match',
             doc='No hit is an empty result, not an error.',
             args={'query': 'zzzz definitely not a virus'},
             expect=dict(json=True, check='names', allow_empty=True)),
    ],

    # ------------------------------------------------------------------
    # 8. virus_profile — one-call cross-module profile
    # ------------------------------------------------------------------
    'virus_profile': [
        dict(case='acronym_tylcv',
             doc='Acronym input resolves and returns sections.',
             args={'name': 'TYLCV'},
             expect=dict(json=True, check='profile')),
        dict(case='common_name',
             doc='Full common name variant.',
             args={'name': 'Tomato yellow leaf curl virus'},
             expect=dict(json=True, check='profile',
                         eq={'ictv_species': 'begomovirus coheni'})),
        dict(case='canonical_name',
             doc='ICTV canonical species name.',
             args={'name': 'Begomovirus coheni'},
             expect=dict(json=True, check='profile')),
        dict(case='pvY',
             doc='A second virus exercises a different module mix.',
             args={'name': 'PVY'},
             expect=dict(json=True, check='profile')),
        dict(case='error_empty_name',
             doc='Empty name rejected locally before any HTTP call.',
             args={'name': '   '},
             expect=dict(error='name is required')),
    ],

    # ------------------------------------------------------------------
    # 9. get_sequence — actual residues
    # ------------------------------------------------------------------
    'get_sequence': [
        dict(case='fasta_versioned',
             doc='Single versioned accession as FASTA.',
             args={'accessions': 'MW365399.1', 'format': 'fasta'},
             expect=dict(check='fasta', headers=['MW365399.1'])),
        dict(case='json_versionless',
             doc='Versionless accession in JSON form (query-param path returns a list).',
             args={'accessions': 'MW365399', 'format': 'json'},
             expect=dict(json=True, check='seq_json',
                         eq={'data.0.accession': 'MW365399.1'},
                         gte={'data.0.length': 1000})),
        dict(case='batch_two',
             doc='Batch of two accessions.',
             args={'accessions': 'MW365399.1,MW080369.1', 'format': 'fasta'},
             expect=dict(check='fasta',
                         headers=['MW365399.1', 'MW080369.1'])),
        dict(case='source_ref',
             doc='Explicit source=ref.',
             args={'accessions': 'MW365399.1', 'format': 'json',
                   'source': 'ref'},
             expect=dict(json=True, check='seq_json',
                         eq={'meta.source': 'ref'})),
        dict(case='missing_among_real',
             doc='Missing accessions are reported, real ones returned.',
             args={'accessions': 'ZZ000000.1,MW365399.1', 'format': 'json'},
             expect=dict(json=True, check='seq_json',
                         eq={'meta.returned': 1})),
        dict(case='error_all_missing',
             doc='All-missing batch surfaces 404.',
             args={'accessions': 'ZZ000000.1', 'format': 'json'},
             expect=dict(error='404')),
        dict(case='error_bad_format',
             doc='Invalid format rejected locally.',
             args={'accessions': 'MW365399.1', 'format': 'csv'},
             expect=dict(error='fasta or json')),
        dict(case='error_no_accessions',
             doc='Empty accession list rejected locally.',
             args={'accessions': ' , '},
             expect=dict(error='accessions is required')),
        dict(case='error_too_many',
             doc='Batch cap of 20 enforced locally.',
             args={'accessions': ','.join('MW%06d.1' % i for i in range(21))},
             expect=dict(error='at most 20 accessions')),
        dict(case='error_bad_source',
             doc='Invalid source rejected locally.',
             args={'accessions': 'MW365399.1', 'source': 'bogus'},
             expect=dict(error='source must be auto, ref or full')),
    ],

    # ------------------------------------------------------------------
    # 10. agent_plan — controlled plans (no side effects)
    # ------------------------------------------------------------------
    'agent_plan': [
        dict(case='primers_for_tswv',
             doc='Species lookup planner detects the virus name.',
             args={'message': 'primers for Tomato spotted wilt virus',
                   'context': 'mcp'},
             expect=dict(json=True, check='plan',
                         eq={'plan.task_type': 'species_lookup',
                             'plan.requires_confirmation': True})),
        dict(case='primer_design_fasta',
             doc='FASTA primer-design plan (sequence never logged).',
             args={'message': 'design primers for >s1 '
                              'ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG',
                   'context': 'mcp'},
             expect=dict(json=True, check='plan',
                         eq={'plan.task_type': 'primer_design'},
                         contains=['prompt_sha256'],
                         not_contains=['ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG'])),
        dict(case='research_topic',
             doc='Research planner produces a research plan.',
             args={'message': 'research: potyvirus host range',
                   'context': 'mcp'},
             expect=dict(json=True, check='plan',
                         eq={'plan.task_type': 'research'})),
    ],

    # ------------------------------------------------------------------
    # 11. agent_run — controlled execution (allow-listed only)
    # ------------------------------------------------------------------
    'agent_run': [
        dict(case='run_species_lookup',
             doc='Execute the plan drafted by primers_for_tswv.',
             args={'plan_id': '{plans.primers_for_tswv}', 'confirm': True},
             expect=dict(json=True, check='run',
                         eq={'task_type': 'species_lookup', 'status': 'ok'})),
        dict(case='refuse_without_confirm',
             doc='confirm=False must be refused locally, before any HTTP call.',
             args={'plan_id': 'whatever', 'confirm': False},
             expect=dict(error='requires confirm=True')),
    ],

    # ------------------------------------------------------------------
    # 12. agent_research — plan + run end-to-end
    # ------------------------------------------------------------------
    'agent_research': [
        dict(case='potyvirus_host_range',
             doc='Research with web disabled and a 2-step budget.',
             args={'topic': 'potyvirus host range', 'include_web': False,
                   'max_steps': 2},
             expect=dict(json=True, check='research')),
        dict(case='empty_topic',
             doc='Empty topic is rejected by the research runner, not answered.',
             args={'topic': '   ', 'include_web': False, 'max_steps': 1},
             expect=dict(error='non-empty query')),
    ],

    # ------------------------------------------------------------------
    # 13. agent_log — redacted audit trail
    # ------------------------------------------------------------------
    'agent_log': [
        dict(case='recent_five',
             doc='Newest audit entries carry ts/event/status.',
             args={'limit': 5},
             expect=dict(json=True, check='log', max_entries=5)),
        dict(case='clamp_low',
             doc='limit below 1 is clamped to 1.',
             args={'limit': 0},
             expect=dict(json=True, check='log', max_entries=1)),
        dict(case='clamp_high',
             doc='limit above 200 is clamped to 200; oversized log is row-trimmed.',
             args={'limit': 500},
             expect=dict(json=True, check='log', max_entries=200,
                         eq={'truncated': True})),
    ],
    # ------------------------------------------------------------------
    # 14-20. Phylodynamics tools (EvoTempo / DeepPoW / phylo job status)
    # ------------------------------------------------------------------
    'phylo_catalog': [
        dict(case='catalog',
             doc='List phylodynamics tools, endpoints, limits and citations.',
             args={},
             expect=dict(json=True, min_len=20)),
        dict(case='catalog_repeat',
             doc='Catalog is read-only and repeatable.',
             args={},
             expect=dict(json=True, min_len=20)),
    ],
    'evolution_temporal_signal': [
        dict(case='existing_job_no_run',
             doc='Read temporal signal for an existing job without running.',
             args={'job_id': 'vgv_20260101_000000_00000000', 'run': False,
                   'wait': False, 'timeout': 5},
             expect=dict(json=True, min_len=10)),
        dict(case='invalid_job_id_rejected',
             doc='Malformed job id is rejected with a readable error.',
             args={'job_id': 'not-a-job-id', 'run': False, 'wait': False},
             expect=dict(error='job_id')),
    ],
    'evolution_tdrp': [
        dict(case='existing_job_no_run',
             doc='Read TDRP diagnostics for an existing job without running.',
             args={'job_id': 'vgv_20260101_000000_00000000', 'run': False,
                   'wait': False, 'timeout': 5},
             expect=dict(json=True, min_len=10)),
        dict(case='invalid_job_id_rejected',
             doc='Malformed job id is rejected with a readable error.',
             args={'job_id': 'bad', 'run': False, 'wait': False},
             expect=dict(error='job_id')),
    ],
    'deeppow_mode_b': [
        dict(case='minimal_inputs',
             doc='Validate BEAST input texts via the async job service.',
             args={'rate_log': 'meanRate\n1.0\n', 'trees': 'tree STATE_0 = [&R] (A:1,B:1);\n',
                   'hky_log': '', 'sub_model': 'JC69', 'sample_size': 10,
                   'wait': False, 'timeout': 5},
             expect=dict(json=True, min_len=10)),
        dict(case='empty_inputs_rejected',
             doc='Empty rate_log/trees is rejected.',
             args={'rate_log': '', 'trees': ''},
             expect=dict(error='required')),
    ],
    'evotempo_drt_xml': [
        dict(case='minimal_xml',
             doc='Generate one randomized-date XML replicate.',
             args={'xml': '<beast version="1.10"><taxa id="taxa"/></beast>', 'nreps': 1,
                   'prefix': 'DRT'},
             expect=dict(json=True, min_len=10)),
        dict(case='empty_xml_rejected',
             doc='Empty XML text is rejected.',
             args={'xml': '   '},
             expect=dict(error='xml is required')),
    ],
    'evotempo_bets': [
        dict(case='numeric_mle',
             doc='Compare numeric log marginal likelihoods (Bayes factor).',
             args={'het_mle': -100.0, 'iso_mle': -110.0},
             expect=dict(json=True, min_len=10)),
        dict(case='missing_inputs_rejected',
             doc='No logs and no MLE values is rejected.',
             args={},
             expect=dict(error='required')),
    ],
    'phylo_job_status': [
        dict(case='valid_id',
             doc='Query status for a phylo upload job id.',
             args={'job_id': 'phylo_20260101_000000_00000000'},
             expect=dict(json=True, min_len=10)),
        dict(case='malformed_id_rejected',
             doc='Malformed phylo job id is rejected.',
             args={'job_id': 'bad'},
             expect=dict(error='phylo_YYYYMMDD_HHMMSS_xxxxxxxx')),
    ],
}

# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------
RESOURCES = [
    dict(uri='pvdb://catalog', doc='Full catalog resource.',
         expect=dict(json=True, keys=['modules'])),
    dict(uri='pvdb://catalog/reference', doc='One module catalog.',
         expect=dict(json=True, keys=['reference'])),
    dict(uri='pvdb://dataset/reference.refseqs', doc='Dataset metadata.',
         expect=dict(json=True, keys=['endpoint', 'columns'])),
    dict(uri='pvdb://stats/platform', doc='Headline counts.',
         expect=dict(json=True, keys=['stats'])),
    dict(uri='pvdb://conventions', doc='Pagination/filter/rate-limit rules.',
         expect=dict(json=True, keys=['pagination'])),
    dict(uri='pvdb://sequence/MW365399.1', doc='FASTA resource.',
         expect=dict(check='fasta', headers=['MW365399.1'])),
    dict(uri='pvdb://catalog/nosuchmodule', doc='Unknown module resource.',
         expect=dict(error='unknown module')),
    dict(uri='pvdb://dataset/nosuch.nosuch', doc='Unknown dataset resource.',
         expect=dict(error='unknown dataset')),
    dict(uri='pvdb://sequence/ZZ000000.1', doc='Unknown accession resource.',
         expect=dict(error='404')),
]

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
PROMPTS = [
    dict(name='virus_brief', args={'name': 'TYLCV'},
         expect=dict(contains=['virus_profile("TYLCV")', 'resolve_virus_name',
                               'plant-virus-evidence'])),
    dict(name='evidence_check',
         args={'claim': 'TYLCV is vectored by Bemisia tabaci', 'virus': 'TYLCV'},
         expect=dict(contains=['TYLCV is vectored by Bemisia tabaci',
                               'verdict', 'dataset'])),
    dict(name='dataset_recipe', args={'dataset': 'reference.refseqs'},
         expect=dict(contains=['reference.refseqs', 'dataset_query',
                               'api_catalog'])),
]
