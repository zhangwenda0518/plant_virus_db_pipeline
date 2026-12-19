#!/usr/bin/env python
"""Link-by-link manual curation of the validated disease layer.

Input
-----
data/site/disease_index_validated.json (not modified)

Method
------
Every link whose ``evidence_status`` is ``supported`` or ``candidate`` was read
by a human reviewer together with its full ``evidence_sentence`` (plus DOI /
ref only as context, no network access).  Each link gets exactly one verdict:

* ``true``  - the disease name is a real disease name; the sentence states that
  this virus causes / is associated with that disease; no negation and no
  comparative-only or list-only misreading.  For DPV main-virus pages and EPPO
  gallery images the species-page context (caption or disease statement on the
  virus's own page) is accepted as document-level attribution when the sentence
  itself names the disease; DPV **cross-reference** pages are not accepted.
* ``weak``  - real disease name, but attribution is only document-level, a
  list / aside / strain designation / truncated or vague statement.
* ``wrong`` - the virus has no known pathogenic relation to the disease, the
  name is fake or a name fragment, a negative detection was misread, or the
  disease name occurs only inside a virus name without independent disease
  semantics.

The frozen review table below is the only source of verdicts; the script fails
loudly if it does not cover exactly the supported+candidate set (no silent
pass-through, no per-source blanket approval).

Outputs
-------
data/site/disease_index_curated.json      only verdict == true links
data/site/disease_curation_audit.json     precision / error patterns / boundary cases
src/knowledge/disease_entities/data/disease_curation_log.tsv  all reviewed links
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
VALIDATED = ROOT / "data" / "site" / "disease_index_validated.json"
CURATED = ROOT / "data" / "site" / "disease_index_curated.json"
AUDIT = ROOT / "data" / "site" / "disease_curation_audit.json"
LOG = ROOT / "src/knowledge/disease_entities" / "data" / "disease_curation_log.tsv"

VERDICTS = ("true", "weak", "wrong")
TIERS = ("supported", "candidate")
REVIEW_COLUMNS = (
    "seq", "disease_id", "virus", "source", "doi", "pmid", "ref",
    "verdict", "reason", "reviewer_note",
)
MAX_REASON = 100

# ---------------------------------------------------------------------------
# frozen manual review table
# seq \t disease_id \t virus \t source \t doi \t pmid \t ref \t verdict \t reason \t note
# ---------------------------------------------------------------------------
REVIEW_TABLE = """1	PVDB-D00006	Cotton leaf curl virus	literature_pvtext	10.1094/PDIS.2002.86.4.444B	30818738	30818738	weak	document-level; CLCuV absent from the evidence sentence	
2	PVDB-D00006	Tobacco curly shoot virus	literature_pvtext	10.1094/PDIS-01-13-0074-RE	30708480	30708480	true	explicit: TbCSV/AYVCNB caused ageratum yellow vein disease	boundary: multi-virus causal list, each virus attributed
3	PVDB-D00013	Tomato leaf curl New Delhi virus	literature_pvtext	10.1007/s10142-023-01138-5	37389664	37389664	weak	document-level; sentence names disease only, virus absent	
4	PVDB-D00015	Apple necrotic mosaic virus	literature_pvtext	10.3390/v12040474	32331324	32331324	weak	document-level; virus absent from the evidence sentence	
5	PVDB-D00015	Prunus necrotic ringspot virus	literature_pvtext	10.1099/jgv.0.001829	36802334	36802334	wrong	PNRSV only a phylogenetic relative; association claimed for ApNMV	comparative misread
6	PVDB-D00017	Trichovirus mali	EPPO_gallery			eppo_gallery:19455	true	EPPO gallery caption on the Trichovirus mali page; ACLSV causes russet wart	document-level gallery attribution accepted
7	PVDB-D00017	Trichovirus mali	EPPO_gallery			eppo_gallery:19456	true	EPPO gallery caption on the Trichovirus mali page; ACLSV causes russet wart	duplicate caption, second image
8	PVDB-D00018	Apple scar skin viroid	DPV			Apple_scar_skin_viroid.md	true	DPV species page: high incidence of apple scar skin disease	
9	PVDB-D00020	Apple stem grooving virus	DPV			Apple_stem_grooving_virus.md	wrong	sentence differentiates apple stem pitting from ASGV; agent is ASPV	DPV page-level cross-reference
10	PVDB-D00023	Satellite virus	DPV			Satellite_virus.md	wrong	text states satellite plays no part in causing Augusta disease	explicit negation
11	PVDB-D00023	Tobacco necrosis virus	DPV			Tobacco_necrosis_virus.md	true	TNV DPV page equates tulip necrosis with Augusta disease	DPV species page context
12	PVDB-D00023	Tobacco necrosis virus	DPV			dpv:Tobacco_necrosis_virus_d014f05	true	figure caption on TNV page: tulip necrosis = Augusta disease	DPV species page context
13	PVDB-D00025	Banana bunchy top virus	literature_pvtext	10.3389/fpls.2024.1467331	39665103	39665103	weak	sentence truncated at 'is caused by'; virus absent	
14	PVDB-D00027	Banana streak virus	DPV			Banana_streak_virus.md	true	explicit: 'BSV causes banana streak disease'	candidate promoted: DPV species page, explicit cause
15	PVDB-D00030	Barley yellow dwarf virus	literature_pvtext	10.1007/s00705-006-0846-4	17013543	17013543	wrong	negative ELISA: BYD-symptomatic plants not reactive to BYDV	negative detection
16	PVDB-D00030	Barley yellow dwarf virus	literature_pvtext	10.1094/PHYTO.2001.91.10.924	18944118	18944118	weak	disease cited as an example; no virus attribution	
17	PVDB-D00030	Barley yellow dwarf virus	literature_pvtext	10.1007/s00705-009-0415-8	19551470	19551470	wrong	disease name only inside 'barley yellow dwarf GPV isolate'	name-in-virus
18	PVDB-D00030	Bean yellow disorder virus	literature_pvtext	10.1007/s00705-009-0415-8	19551470	19551470	wrong	virus absent; BYDVx unrelated to barley yellow dwarf	
19	PVDB-D00030	Bean yellow disorder virus	literature_pvtext	10.1016/j.cois.2021.01.002	33545435	33545435	wrong	unrelated bean crinivirus; sentence is a BYDV review	
20	PVDB-D00030	Bean yellow disorder virus	literature_pvtext	10.1111/pbi.14204	37855813	37855813	wrong	unrelated bean crinivirus; sentence names only BYDVs	
21	PVDB-D00031	Barley yellow mosaic virus	literature_pvtext	10.1186/s12870-021-03321-x	34823470	34823470	true	explicit: BYMD caused by BaYMV and BaMMV	
22	PVDB-D00031	Barley yellow mosaic virus	literature_pvtext	10.1002/tpg2.20557	39803718	39803718	true	explicit: barley yellow mosaic disease caused by BaYMV	
23	PVDB-D00041	Soybean mosaic virus 4469-4/CHN/2004	literature_pvtext	10.1186/s12870-025-06579-7	40890585	40890585	wrong	SMV isolate unrelated; 'bean pod mosaic' is BPMV's name	name-in-virus
24	PVDB-D00048	Beet curly top Iran virus	literature_pvtext	10.1016/j.jviromet.2021.114380	34838538	34838538	weak	document-level; BCTIV absent from the evidence sentence	
25	PVDB-D00056	Beet yellows virus	DPV			Beet_yellows_virus.md	true	DPV Beet yellows virus page: disease responsible for losses	main-virus page, not the comparison sentence
26	PVDB-D00056	Beet yellows virus	literature_pvtext	10.1006/viro.1996.0366	8661428	8661428	wrong	phylogeny comparison; 'beet yellows (BYV)' is virus shorthand	reported boundary case
27	PVDB-D00060	blackberry leaf mottle-associated virus	literature_pvtext	10.1016/j.virusres.2017.04.006	28396285	28396285	weak	new virus in BYVD-symptomatic plants; no causal claim	
28	PVDB-D00060	Blackberry yellow vein-associated virus	literature_pvtext	10.1094/PDIS-11-23-2428-RE	38557244	38557244	weak	document-level; virus absent from the evidence sentence	
29	PVDB-D00061	Bean common mosaic virus	literature_pvtext	10.1002/ps.1791	19569083	19569083	weak	disease name only in 'blackeye cowpea mosaic strain' of BCMV	strain-name designation
30	PVDB-D00061	Dendrobium mosaic virus	literature_pvtext	10.1002/ps.1791	19569083	19569083	wrong	unrelated orchid virus; sentence names a BCMV strain	alias collision
31	PVDB-D00062	Blueberry mosaic associated virus	literature_pvtext	10.1094/PDIS-09-14-0946-PDN	30699726	30699726	true	explicit: blueberry mosaic disease caused by BMaV	
32	PVDB-D00064	Blueberry red ringspot virus	DPV			Blueberry_red_ringspot_virus.md	true	DPV Blueberry red ringspot virus page; disease symptoms	
33	PVDB-D00067	Pepper ringspot virus	DPV			Pepper_ringspot_virus.md	true	DPV Pepper ringspot virus page: Brazilian tomato ringspot disease	
34	PVDB-D00070	Tobacco ringspot virus	literature_pvtext	10.1186/s12864-016-2487-7	26924079	26924079	true	explicit: TRSV-induced terminal bud necrosis = bud blight	
35	PVDB-D00070	Tobacco ringspot virus	literature_pvtext	10.1094/PDIS-12-13-1249-PDN	30703908	30703908	true	TRSV historically reported associated with bud blight	
36	PVDB-D00070	Tobacco ringspot virus	literature_pvtext	10.1094/PDIS-10-12-0933-PDN	30722248	30722248	weak	disease only as 'bud blight strain' of TRSV	strain-name designation
37	PVDB-D00070	Tobacco ringspot virus	literature_pvtext	10.1094/PDIS-94-1-0126B	30754422	30754422	weak	'bud blight' isolate name only; sequence comparison	
38	PVDB-D00071	Peanut bud necrosis virus	literature_pvtext	10.1007/s00705-012-1483-8	23011312	23011312	true	PBNV N gene used to confer resistance to bud necrosis disease	candidate promoted: transgene targets PBND
39	PVDB-D00072	Black raspberry necrosis virus	DPV			Black_raspberry_necrosis_virus.md	true	DPV BRNV page: induces bushy dwarf disease	
40	PVDB-D00072	Raspberry bushy dwarf virus	DPV			Raspberry_bushy_dwarf_virus.md	wrong	explicit negative: RBDV alone does not cause bushy dwarf	explicit negation
41	PVDB-D00075	Cacao swollen shoot Togo A virus	literature_pvtext	10.1186/s12985-017-0866-6	29052506	29052506	true	explicit: CSSTAV causes cacao swollen shoot disease	
42	PVDB-D00075	Cacao swollen shoot Togo B virus	literature_pvtext	10.3390/v16050735	38793617	38793617	weak	document-level; CSSTBV part of the badnavirus complex	
43	PVDB-D00076	Coconut cadang-cadang viroid	DPV			Coconut_cadang-cadang_viroid.md	true	DPV CCCVd page: cadang-cadang disease limited to Philippines	
44	PVDB-D00076	Cocadviroid cadangi	EPPO_gallery			eppo_gallery:334	true	EPPO gallery caption for Cocadviroid cadangi; cadang-cadang	
45	PVDB-D00079	Camellia ringspot associated virus 1	literature_pvtext	10.1016/j.virusres.2019.197668	31445958	31445958	true	title: three new viruses associated with camellia ringspot disease	
46	PVDB-D00082	Hop latent viroid	literature_pvtext	10.3390/plants13060786	38592798	38592798	true	explicit: cannabis stunt disease caused by hop latent viroid	
47	PVDB-D00089	Carrot red leaf virus	DPV			Carrot_red_leaf_virus.md	true	DPV Carrot red leaf virus page: carrot motley dwarf disease	
48	PVDB-D00089	Carrot mottle virus	literature_pvtext	10.1094/PDIS-93-11-1218B	30754604	30754604	true	explicit: CRLV and CMoV causal agents of carrot motley dwarf	
49	PVDB-D00092	Cassava brown streak virus	literature_pvtext	10.1016/j.pmpp.2018.10.005	31007377	31007377	true	explicit: CBSD caused by CBSV and UCBSV	
50	PVDB-D00092	Cassava brown streak virus	literature_pvtext	10.1371/journal.ppat.1010332	35180277	35180277	true	explicit: CBSD caused by CBSV and UCBSV	
51	PVDB-D00092	Cassava brown streak virus	literature_pvtext	10.3389/fpls.2023.1270963	38023930	38023930	weak	document-level; virus absent from the evidence sentence	
52	PVDB-D00092	Cassava brown streak virus	literature_pvtext	10.1038/s41598-024-62249-y	38816439	38816439	true	explicit: CBSD caused by CBSV	
53	PVDB-D00092	Cassava brown streak virus	literature_pvtext	10.3390/v18030395	41902303	41902303	true	explicit: CBSD caused by CBSV and UCBSV	
54	PVDB-D00092	Ugandan cassava brown streak virus	literature_pvtext	10.1016/j.virusres.2016.01.015	26811902	26811902	true	explicit: CBSV and UCBSV are causal agents of CBSD	candidate promoted: list but explicit causal
55	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1007/s00705-008-0169-8	18661095	18661095	true	explicit: CMD caused by ACMV and EACMCV	
56	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1007/s00705-010-0772-3	20680361	20680361	weak	document-level; symptoms similar to CMD, virus absent	
57	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1094/PDIS-92-12-1709B	30764308	30764308	true	ACMV documented in cassava plants showing CMD	clause break but association stated
58	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1094/PDIS.2003.87.3.229	30812752	30812752	weak	detection/resistance-programme context; no causal assertion	
59	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1016/j.virusres.2021.198400	33753179	33753179	weak	evidence sentence concerns SACMV; ACMV absent	
60	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1038/s41467-021-24720-6	34301941	34301941	weak	document-level; virus absent from the evidence sentence	
61	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.3390/v16060941	38932233	38932233	weak	sentence names SACMV; ACMV absent	
62	PVDB-D00094	African cassava mosaic virus	literature_pvtext	10.1038/s41598-025-25233-8	41271912	41271912	true	explicit: CMD caused by begomoviruses such as ACMV	
63	PVDB-D00094	Cassava brown streak virus	literature_pvtext	10.3389/fpls.2023.1270963	38023930	38023930	wrong	CBSV causes CBSD, not cassava mosaic disease	
64	PVDB-D00094	South African cassava mosaic virus	literature_pvtext	10.1016/j.virusres.2021.198400	33753179	33753179	true	SACMV-infected plants vs CMD tolerance	
65	PVDB-D00094	South African cassava mosaic virus	literature_pvtext	10.3390/v16060941	38932233	38932233	true	explicit: SACMV one of the causal agents of CMD	
66	PVDB-D00094	Sri Lankan cassava mosaic virus	literature_pvtext	10.1186/s12870-023-04181-3	37020181	37020181	weak	document-level; virus absent from the evidence sentence	
67	PVDB-D00094	Sri Lankan cassava mosaic virus	literature_pvtext	10.1111/1744-7917.13336	38369384	38369384	true	explicit: SLCMV causative agent of CMD in Asia	candidate promoted: unknown-scope gate only
68	PVDB-D00094	Sri Lankan cassava mosaic virus	literature_pvtext	10.1186/s12864-024-10315-0	38698332	38698332	true	explicit: CMD caused by SLCMV infection	candidate promoted: unknown-scope gate only
69	PVDB-D00094	Sri Lankan cassava mosaic virus	literature_pvtext	10.3390/metabo15040261	40278390	40278390	true	explicit: CMD caused by SLCMV	candidate promoted: unknown-scope gate only
70	PVDB-D00094	Sri Lankan cassava mosaic virus	literature_pvtext	10.3390/plants14081159	40284047	40284047	true	explicit: CMD caused by viruses such as SLCMV	candidate promoted: unknown-scope gate only
71	PVDB-D00095	Cassava vein mosaic virus	DPV			Cassava_vein_mosaic_virus.md	true	DPV Cassava vein mosaic virus page: disease first described	
72	PVDB-D00097	Carrot virus Y	literature_pvtext	10.1007/s00705-002-0865-8	12376749	12376749	wrong	list of virus names; 'celery mosaic' is virus shorthand	reported boundary case
73	PVDB-D00100	constricta yellow dwarf virus	literature_pvtext	10.1111/j.1365-2745.2006.01101.x	18784788	18784788	wrong	disease name only inside 'cereal yellow dwarf viruses'	name-in-virus
74	PVDB-D00100	constricta yellow dwarf virus	literature_pvtext	10.1016/j.virusres.2011.05.016	21641945	21641945	wrong	disease name only inside 'barley/cereal yellow dwarf viruses'	name-in-virus
75	PVDB-D00103	Chestnut mosaic virus	literature_pvtext	10.1094/PHYTO-09-20-0420-R	33084526	33084526	true	title: novel badnavirus associated with chestnut mosaic disease	
76	PVDB-D00106	Chickpea chlorotic dwarf virus	literature_pvtext	10.3390/v11010005	30577666	30577666	true	explicit: chickpea stunt disease caused by CpCDV	candidate promoted
77	PVDB-D00107	Chilli leaf curl virus-Panipat 4 [India:Panipat:Papaya:2008]	literature_pvtext	10.3389/fmicb.2022.899512	35847087	35847087	weak	document-level; virus isolate absent from the sentence	
78	PVDB-D00108	Tomato leaf curl New Delhi virus	literature_pvtext	10.1007/s12298-025-01570-w	41080515	41080515	true	prevalence of ToLCNDV with chilli leaf curl disease	
79	PVDB-D00119	Citrus leprosis virus	literature_pvtext	10.1094/PHYTO-02-17-0042-R	28398876	28398876	weak	sentence names CiLV-N; generic Citrus leprosis virus not supported	
80	PVDB-D00119	Citrus leprosis virus N	literature_pvtext	10.1094/PHYTO-02-17-0042-R	28398876	28398876	true	explicit: CiLV-N causes citrus leprosis disease	
81	PVDB-D00120	Citrus psorosis virus	DPV			Citrus_psorosis_virus.md	true	DPV Citrus psorosis virus page: disease first described	
82	PVDB-D00121	Citrus tristeza virus	literature_pvtext	10.3389/fpls.2024.1528348	39877743	39877743	weak	document-level; virus absent from the evidence sentence	
83	PVDB-D00121	Citrus tristeza virus	literature_pvtext	10.3390/plants15111674	42280711	42280711	true	explicit: citrus tristeza disease caused by CTV	
84	PVDB-D00128	Tobacco rattle virus	literature_pvtext		19259496	19259496	weak	document-level; virus absent from the evidence sentence	
85	PVDB-D00128	Tobacco rattle virus-SYM	literature_pvtext	10.1094/PDIS-94-1-0130B	30754413	30754413	true	same report links TRV and corky ringspot first reports	
86	PVDB-D00130	Maize rayado fino virus	literature_pvtext	10.1094/PDIS.2001.85.1.99C	30832094	30832094	true	explicit: corn stunt caused by a complex including MRFV	
87	PVDB-D00130	Maize rayado fino virus	literature_pvtext	10.1007/s13744-021-00932-9	34878633	34878633	weak	fragment; MRFV listed after 'associated with' ambiguously	
88	PVDB-D00131	Cotton leafroll dwarf virus	literature_pvtext	10.1186/1743-422X-5-123	18937850	18937850	true	title: Brazilian virus associated with cotton blue disease	
89	PVDB-D00131	Cotton leafroll dwarf virus	literature_pvtext	10.1007/s00705-010-0764-3	20677026	20677026	true	explicit: virus associated with cotton blue disease = CLRDV	
90	PVDB-D00131	Cotton leafroll dwarf virus	literature_pvtext	10.1007/s00705-015-2380-8	25772571	25772571	true	title: isolates associated with cotton blue disease resistance breaking	
91	PVDB-D00132	Ageratum yellow vein virus	literature_pvtext	10.1016/j.vetmic.2003.10.005	14741124	14741124	weak	document-level; AYVV absent from the evidence sentence	
92	PVDB-D00132	Cotton leaf curl Burewala virus	literature_pvtext	10.1007/s00705-014-2097-0	24838851	24838851	weak	document-level; virus absent from the evidence sentence	
93	PVDB-D00132	Cotton leaf curl Multan virus	literature_pvtext	10.1016/j.jbiotec.2017.10.003	29017848	29017848	weak	document-level; virus absent from the evidence sentence	
94	PVDB-D00132	Cotton leaf curl Multan virus	literature_pvtext	10.1016/j.micpath.2023.106504	38122873	38122873	weak	begomoviruses associated with CLCuD; CLCuMuV not named	
95	PVDB-D00132	Cotton leaf curl Multan virus	literature_pvtext	10.1093/jxb/erae257	38829390	38829390	true	explicit: CLCuMuV major causal agent of CLCuD	candidate promoted: unknown-scope gate only
96	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.1006/viro.1999.9766	10364503	10364503	weak	document-level; CLCuV not named in the sentence	
97	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.1006/viro.2001.0949	11437658	11437658	weak	document-level; virus absent from the evidence sentence	
98	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.1094/PDIS.2000.84.7.809C	30832125	30832125	weak	document-level; virus absent from the evidence sentence	
99	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.3389/fmicb.2024.1381883	38952448	38952448	weak	document-level; virus absent from the evidence sentence	
100	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.1007/s12088-024-01191-z	39011016	39011016	true	siRNA against CLCuV complex mediates resistance to CLCuD	
101	PVDB-D00132	Cotton leaf curl virus	literature_pvtext	10.1186/s12870-025-07250-x	41053576	41053576	weak	document-level; virus absent from the evidence sentence	
102	PVDB-D00133	Cotton leafroll dwarf virus	literature_pvtext	10.1111/mpp.13335	37038256	37038256	weak	title names disease only; virus absent	
103	PVDB-D00134	Tobacco mosaic virus	literature_pvtext	10.1007/s00299-013-1546-7	24337817	24337817	wrong	TMV unrelated to cotton wilt (fungal disease)	
104	PVDB-D00141	Mungbean yellow mosaic India virus	literature_pvtext	10.1186/s12870-026-08250-1	41620642	41620642	true	editing MYMIV genome confers resistance to cowpea yellow mosaic	
105	PVDB-D00144	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	unrelated 'sweet potato virus'; list mention only	
106	PVDB-D00145	Colombian datura virus	literature_pvtext	10.1094/PDIS-93-2-0196B	30764129	30764129	wrong	negative ELISA for CMV among tested viruses	negative detection
107	PVDB-D00145	Cucumber mosaic virus	literature_pvtext	10.1094/PDIS.1998.82.10.1172A	30856786	30856786	weak	document-level; virus absent from the evidence sentence	
108	PVDB-D00145	Potato virus Y	literature_pvtext	10.1094/PDIS.2001.85.4.443B	30831984	30831984	wrong	negative serology for CMV and PVY	negative detection
109	PVDB-D00145	Yellow mosaic virus	literature_pvtext	10.3390/v16040517	38675860	38675860	wrong	generic 'Yellow mosaic virus' entity; evidence names ZYMV	alias artifact
110	PVDB-D00145	Zucchini yellow mosaic virus	literature_pvtext	10.3390/v16040517	38675860	38675860	wrong	ZYMV used as biocontrol, not causal agent of cucumber mosaic	
111	PVDB-D00152	Cucurbit yellow stunting disorder virus	literature_pvtext	10.1094/PDIS-03-14-0311-PDN	30703984	30703984	true	explicit: CYSDV named causal agent of cucurbit yellowing	candidate promoted: causal list
112	PVDB-D00153	Cucurbit chlorotic yellows virus	literature_pvtext	10.1094/PDIS-02-17-0164-RE	30677385	30677385	true	'implicated in' cucurbit yellows disease	candidate promoted
113	PVDB-D00155	Tomato bushy stunt virus	literature_pvtext	10.1128/JVI.75.5.2411-2420.2001	11160744	11160744	wrong	chimera study; 'cymbidium ringspot' is CymRSV shorthand	reported boundary case
114	PVDB-D00156	Apple scar skin viroid	literature_pvtext	10.1094/PDIS.2001.85.2.179	30831939	30831939	true	explicit: dapple apple disease induced by ASSVd	
115	PVDB-D00156	Apple scar skin viroid	literature_pvtext	10.1099/0022-1317-77-11-2833	8922478	8922478	true	explicit: dapple apple disease induced by ASSVd	
116	PVDB-D00157	Jujube yellow mottle-associated virus	literature_pvtext	10.3390/v13010025	33375657	33375657	weak	document-level; virus absent from the evidence sentence	
117	PVDB-D00163	Tomato yellow leaf curl Kanchanaburi virus	literature_pvtext	10.1094/PDIS-07-13-0696-PDN	30708424	30708424	true	virus associated with eggplant yellow mosaic was TYLCKaV isolate	candidate promoted
118	PVDB-D00165	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	list mention; unrelated 'sweet potato virus'	
119	PVDB-D00166	Oat sterile dwarf virus	DPV			Oat_sterile_dwarf_virus.md	wrong	OSDV page cross-reference; Fiji disease agent is SFDV	DPV page-level cross-reference
120	PVDB-D00166	Sugarcane Fiji disease virus	DPV			Sugarcane_Fiji_disease_virus.md	true	DPV Sugarcane Fiji disease virus page: causes Fiji disease	
121	PVDB-D00169	Cassava virus X	literature_pvtext	10.1094/PDIS.2001.85.10.1119D	30823290	30823290	weak	mixed infection detection; no causal attribution	
122	PVDB-D00169	Cassava virus X	literature_pvtext	10.1094/PDIS.2001.85.12.1285D	30831795	30831795	weak	document-level; virus absent from the evidence sentence	
123	PVDB-D00170	Cassava virus X	literature_pvtext	10.1094/PDIS.2001.85.12.1285D	30831795	30831795	weak	document-level; virus absent from the evidence sentence	
124	PVDB-D00171	Apple scar skin viroid	DPV			Apple_scar_skin_viroid.md	true	DPV ASSVd page: fruit russet disease of Manchurian apple	
125	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1094/PHYTO-12-14-0386-R	25822183	25822183	weak	generic GLRaV entity; evidence names GLRaV-4	
126	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1371/journal.pone.0142120	26529503	26529503	weak	document-level; no specific virus named	
127	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1094/PDIS-06-14-0619-PDN	30699819	30699819	true	explicit: GLD caused by the grapevine leafroll-associated viruses	
128	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1094/PDIS-93-11-1218C	30754610	30754610	weak	document-level; virus absent from the evidence sentence	
129	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1094/PDIS-92-3-0485C	30769695	30769695	weak	document-level; virus absent from the evidence sentence	
130	PVDB-D00173	Grapevine leafroll-associated virus	literature_pvtext	10.1016/bs.aivir.2024.02.001	38461030	38461030	weak	generic GLRaV entity; evidence names GLRaV-3	
131	PVDB-D00173	Grapevine leafroll-associated virus 3	literature_pvtext	10.1016/bs.aivir.2024.02.001	38461030	38461030	true	explicit: GLRaV-3 results in grapevine leafroll disease	
132	PVDB-D00173	Grapevine leafroll-associated virus 4	literature_pvtext	10.1094/PHYTO-12-14-0386-R	25822183	25822183	true	explicit: GLRaV-4 strain causing grapevine leafroll disease	
133	PVDB-D00173	Little cherry virus 2	literature_pvtext	10.1094/PDIS-12-12-1115-PDN	30722637	30722637	wrong	LChV2 is a cherry virus; only vector comparison	
134	PVDB-D00174	Grapevine red blotch virus	literature_pvtext	10.1093/jee/toaa165	32804241	32804241	true	explicit: GRBV causative agent of grapevine red blotch disease	
135	PVDB-D00174	Grapevine red blotch virus	literature_pvtext	10.1016/j.heliyon.2023.e14528	36967958	36967958	true	explicit: GRBV causative agent of grapevine red blotch disease	
136	PVDB-D00177	Peanut bud necrosis virus	literature_pvtext	10.1094/PDIS.2001.85.4.443B	30831984	30831984	weak	a tospovirus related to GBNV associated; PBNV not itself	
137	PVDB-D00177	Tobacco streak virus	literature_pvtext	10.3390/microorganisms9122511	34946111	34946111	weak	ambiguous list; TSV named for cotton, GBN as separate case	
138	PVDB-D00179	Groundnut rosette assistor virus	DPV			Groundnut_rosette_assistor_virus.md	true	DPV GRAV page: component of groundnut rosette disease	
139	PVDB-D00179	Groundnut rosette virus	DPV			Groundnut_rosette_virus.md	true	DPV GRV page: groundnut rosette disease and its causal agents	
140	PVDB-D00184	Hop stunt viroid	DPV			Hop_stunt_viroid.md	true	DPV Hop stunt viroid page: hop stunt disease	
141	PVDB-D00184	Hop stunt viroid	DPV			dpv:Hop_stunt_viroid_d326f01	true	DPV figure: symptoms of hop stunt disease	
142	PVDB-D00189	Iris yellow spot virus	literature_pvtext	10.1094/PDIS-93-6-0670C	30764415	30764415	weak	document-level; virus absent from the evidence sentence	
143	PVDB-D00192	Indian cassava mosaic virus	literature_pvtext	10.1007/s00705-010-0625-0	20224893	20224893	weak	document-level; ICMV absent from the evidence sentence	
144	PVDB-D00195	Clover yellow mosaic virus	DPV			Clover_yellow_mosaic_virus.md	true	ClYMV isolated from apple trees with leaf pucker disease	
145	PVDB-D00196	Bean leaf roll virus	DPV			Bean_leaf_roll_virus.md	true	DPV BLRV page: leaf roll disease of Vicia beans and peas	candidate promoted: DPV species page
146	PVDB-D00198	Tomato bushy stunt virus	literature_pvtext	10.1094/PDIS-04-14-0394-PDN	30704001	30704001	true	explicit: MPV and TBSV cause lettuce dieback	
147	PVDB-D00205	Ampelovirus nanoavii	EPPO_gallery			eppo_gallery:950	true	EPPO gallery for Ampelovirus nanoavii; little cherry infection	
148	PVDB-D00205	Velarivirus nanoavii	EPPO_gallery			eppo_gallery:948	true	EPPO gallery for Velarivirus nanoavii; little cherry infection	
149	PVDB-D00205	Little cherry virus 1	literature_pvtext	10.1007/s00705-015-2737-z	26733294	26733294	true	explicit: LChV-1 associated with little cherry disease	
150	PVDB-D00205	Little cherry virus 2	literature_pvtext	10.1094/PDIS-12-12-1115-PDN	30722637	30722637	true	explicit: LChV-2 associated with little cherry disease	
151	PVDB-D00205	Little cherry virus 2	literature_pvtext	10.1094/PDIS-03-21-0677-RE	34546772	34546772	true	explicit: LChV-2 main causal agent of little cherry disease	
152	PVDB-D00209	Sugarcane mosaic virus	literature_pvtext	10.3389/fpls.2020.01279	32973838	32973838	true	explicit: SCMV induces maize dwarf mosaic disease	
153	PVDB-D00209	Sugarcane mosaic virus AOP	literature_pvtext	10.3389/fpls.2020.01279	32973838	32973838	weak	entity SCMV-AOP not named; sentence names SCMV	
154	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1007/s00122-015-2559-0	26152570	26152570	true	explicit: MLND caused by MCMV and SCMV synergism	
155	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1094/PDIS-05-14-0484-PDN	30703969	30703969	true	explicit: MLN caused by dual infection of MCMV and SCMV	
156	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1094/PDIS-06-12-0576-PDN	30727337	30727337	true	first report of MCMV and maize lethal necrosis	
157	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1128/JVI.01005-20	32847851	32847851	true	MCMV an obligatory component of MLN disease	
158	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.3390/v14122765	36560769	36560769	true	explicit: MLN caused by MCMV co-infection	
159	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.3389/fpls.2023.1088544	36938014	36938014	true	MCMV diagnosis to control maize lethal necrosis	
160	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1094/PHYTO-05-23-0171-R	38408034	38408034	true	MCMV and potyvirus resistance effects on MLN	
161	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1002/2211-5463.13882	39168939	39168939	true	explicit: MLN is a disease caused by MCMV	
162	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.3389/fpls.2024.1404271	39233912	39233912	true	MLN attributed to accumulation of MCMV	
163	PVDB-D00212	Maize chlorotic mottle virus	literature_pvtext	10.1111/pbi.14472	39403866	39403866	weak	document-level; virus absent from the evidence sentence	
164	PVDB-D00212	Maize streak virus	literature_pvtext	10.1016/j.dib.2024.110359	38586141	38586141	wrong	MSV causes maize streak, not maize lethal necrosis	
165	PVDB-D00212	Maize streak virus	literature_pvtext	10.3389/frai.2024.1384709	39219699	39219699	wrong	two unrelated diseases listed side by side	
166	PVDB-D00212	Sugarcane mosaic virus	literature_pvtext	10.3390/ijms20133146	31252649	31252649	true	explicit: MCMV+SCMV synergism causes maize lethal necrosis	
167	PVDB-D00212	Sugarcane mosaic virus AOP	literature_pvtext	10.1094/PDIS-07-13-0727-PDN	30708716	30708716	weak	entity SCMV-AOP not named; sentence names SCMV	
168	PVDB-D00212	Sugarcane mosaic virus AOP	literature_pvtext	10.3390/ijms20133146	31252649	31252649	weak	entity SCMV-AOP not named; sentence names SCMV	
169	PVDB-D00212	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	list mention; unrelated 'sweet potato virus'	
170	PVDB-D00214	Iranian johnsongrass mosaic virus	literature_pvtext	10.1007/s13337-021-00671-w	33969159	33969159	true	explicit: IJMV causing maize mosaic disease in Iran	
171	PVDB-D00214	Johnsongrass mosaic virus	literature_pvtext	10.1007/s13337-021-00671-w	33969159	33969159	weak	sentence names IJMV only; JgMV absent	
172	PVDB-D00215	Maize rough dwarf virus	literature_pvtext	10.1007/s00438-013-0737-9	23474695	23474695	weak	document-level; virus absent from the evidence sentence	
173	PVDB-D00215	Rice black streaked dwarf virus	literature_pvtext		26955715	26955715	true	explicit: RBSDV is a maize rough dwarf disease pathogen	candidate promoted: explicit sentence
174	PVDB-D00215	Rice black streaked dwarf virus	literature_pvtext	10.1038/s41598-018-31919-z	30201997	30201997	true	explicit: MRDD caused by RBSDV	
175	PVDB-D00215	Rice black streaked dwarf virus	literature_pvtext	10.1094/PDIS-09-18-1532-RE	30856075	30856075	weak	document-level; resistance model title, no causal clause	
176	PVDB-D00215	Rice black streaked dwarf virus	literature_pvtext	10.1016/j.tplants.2023.12.007	38114353	38114353	weak	document-level; virus absent from the evidence sentence	
177	PVDB-D00216	Maize streak virus	DPV			Maize_streak_virus.md	true	DPV MSV page: maize streak disease first documented	candidate promoted: DPV species page
178	PVDB-D00216	Maize streak virus	literature_pvtext	10.1007/s00705-012-1314-y	22543634	22543634	true	MSV detected in maize with maize streak disease symptoms	candidate promoted
179	PVDB-D00226	Carrot mottle virus	DPV			Carrot_mottle_virus.md	true	DPV Carrot mottle virus page: motley dwarf disease	
180	PVDB-D00226	Carrot mottle virus	DPV			dpv:Carrot_mottle_virus_d137f01	true	DPV figure: motley dwarf disease (CMoV + CRLV)	
181	PVDB-D00226	Carrot red leaf virus	DPV			Carrot_red_leaf_virus.md	true	DPV Carrot red leaf virus page: motley dwarf disease	
182	PVDB-D00230	Satsuma dwarf virus	DPV			Satsuma_dwarf_virus.md	true	DPV Satsuma dwarf virus page: natsudaidai dwarf	
183	PVDB-D00231	Northern cereal mosaic virus	DPV			Northern_cereal_mosaic_virus.md	true	DPV NCMV page: northern cereal mosaic disease	
184	PVDB-D00232	Oat blue dwarf virus	DPV			Oat_blue_dwarf_virus.md	true	DPV OBDV page: oat blue dwarf disease	
185	PVDB-D00239	Cotton leaf curl Gezira virus	literature_pvtext	10.1186/1743-422X-7-48	20178575	20178575	true	title: CLCuGeV isolates associated with okra leaf curl disease	
186	PVDB-D00241	Bhendi yellow vein mosaic virus [India:Phalaghat:OY138A:2006]	literature_pvtext	10.1094/PDIS-09-12-0847-PDN	30722339	30722339	true	explicit: BYVMV associated with okra yellow vein mosaic disease	
187	PVDB-D00247	Papaya leaf curl virus	literature_pvtext	10.1007/s00709-017-1126-8	28540512	28540512	true	explicit: PaLCuD caused by PaLCuV	candidate promoted: unknown-scope gate only
188	PVDB-D00250	Papaya meleira virus	literature_pvtext	10.1002/jsfa.70478	41588790	41588790	wrong	PMeV causes sticky disease, not papaya mosaic	
189	PVDB-D00252	Papaya meleira virus	literature_pvtext	10.1002/jsfa.70478	41588790	41588790	wrong	PMeV causes sticky disease, not papaya ringspot	
190	PVDB-D00252	Papaya ringspot virus	literature_pvtext	10.1128/mSystems.00423-19	31937673	31937673	true	PRSV-susceptible cultivar and papaya ringspot symptoms	
191	PVDB-D00252	Papaya ringspot virus	literature_pvtext	10.3390/pathogens12060824	37375514	37375514	true	title: PRSV and papaya ringspot disease management	
192	PVDB-D00252	Papaya ringspot virus	literature_pvtext	10.1038/s41598-025-91612-w	40011697	40011697	true	explicit: PRSD caused by PRSV	
193	PVDB-D00252	Papaya ringspot virus	literature_pvtext	10.3389/fpls.2026.1799408	42239849	42239849	true	explicit: PRSD caused by PRSV	
194	PVDB-D00252	Papaya ringspot virus - Congo 2006	literature_pvtext	10.1038/s41598-018-26596-x	29844514	29844514	true	explicit: PRSD caused by PRSV	
195	PVDB-D00252	Papaya ringspot virus - Congo 2006	literature_pvtext	10.1128/mSystems.00423-19	31937673	31937673	true	PRSV-susceptible cultivar and papaya ringspot symptoms	
196	PVDB-D00252	Papaya ringspot virus - Congo 2006	literature_pvtext	10.3390/molecules27217474	36364302	36364302	true	explicit: PRSD caused by PRSV	
197	PVDB-D00252	Papaya ringspot virus - Congo 2006	literature_pvtext	10.1038/s41598-025-91612-w	40011697	40011697	true	explicit: PRSD caused by PRSV	
198	PVDB-D00252	Papaya ringspot virus - Congo 2006	literature_pvtext	10.3389/fpls.2026.1799408	42239849	42239849	true	explicit: PRSD caused by PRSV	
199	PVDB-D00253	Papaya meleira virus	literature_pvtext	10.1016/j.jprot.2016.06.025	27343761	27343761	true	explicit: PMeV leads to papaya sticky disease	candidate promoted
200	PVDB-D00253	Papaya meleira virus	literature_pvtext	10.1002/jsfa.70478	41588790	41588790	weak	document-level list; virus absent from the sentence	
201	PVDB-D00255	borne mosaic virus	literature_pvtext	10.1186/s40064-015-1263-5	26413443	26413443	wrong	truncated entity 'borne mosaic virus'; sentence names CABMV	malformed virus name
202	PVDB-D00255	borne mosaic virus	literature_pvtext	10.1007/s00705-021-05131-w	34132915	34132915	wrong	truncated entity 'borne mosaic virus'; sentence names CABMV	malformed virus name
203	PVDB-D00255	Cowpea aphid-borne mosaic virus	literature_pvtext	10.1186/s40064-015-1263-5	26413443	26413443	true	explicit: PWD may be caused by CABMV	
204	PVDB-D00255	Cowpea aphid-borne mosaic virus	literature_pvtext	10.1007/s00705-021-05131-w	34132915	34132915	true	explicit: PWD caused by CABMV	
205	PVDB-D00255	Passion fruit woodiness virus	literature_pvtext	10.1186/s12870-023-04546-8	37932686	37932686	weak	document-level; virus absent from the evidence sentence	
206	PVDB-D00256	East Asian Passiflora virus	literature_pvtext	10.3390/v16081231	39205205	39205205	true	explicit: EAPV causes passionfruit woodiness disease	
207	PVDB-D00256	Passiflora mottle virus	literature_pvtext	10.1094/PHYTO-10-20-0481-R	33487021	33487021	true	title: potyviruses causing passionfruit woodiness disease	candidate promoted
208	PVDB-D00258	Pea enation mosaic virus 2	literature_pvtext	10.1016/j.jviromet.2016.11.013	27915037	27915037	true	explicit: PEMV1 and PEMV2 cause pea enation mosaic disease	
209	PVDB-D00261	Pea seed-borne mosaic virus	literature_pvtext	10.1371/journal.ppat.1003833	24415934	24415934	wrong	disease name only inside 'Pea seedborne mosaic virus'	name-in-virus
210	PVDB-D00265	Peach latent mosaic viroid	DPV			dpv:Peach_latent_mosaic_viroid_d362f04	true	DPV PLMVd figure: peach latent mosaic disease	
211	PVDB-D00272	Tomato spotted wilt virus	literature_pvtext	10.1186/s12864-025-11366-7	40050730	40050730	true	peanut spotted wilt resistance locus to TSWV	
212	PVDB-D00273	Dendrobium mosaic virus	literature_pvtext	10.1007/s11033-022-07883-3	36028731	36028731	wrong	strain name only; Dendrobium mosaic virus unrelated	
213	PVDB-D00279	Tomato yellow leaf curl Thailand virus	literature_pvtext	10.1094/PDIS-94-5-0637B	30754457	30754457	true	title: TYLCTHV associated with pepper leaf curl disease	candidate promoted
214	PVDB-D00284	Pepper vein yellows virus	literature_pvtext	10.1007/s00705-023-05943-y	38180533	38180533	wrong	disease name only inside 'pepper vein yellows viruses'	name-in-virus
215	PVDB-D00294	High Plains virus	literature_pvtext	10.1094/PHYTO.2003.93.1.71	18944159	18944159	wrong	High Plains virus unrelated; agent is a novel emaravirus	
216	PVDB-D00298	Bean common mosaic virus	literature_pvtext	10.3389/fpls.2023.1163232	37396641	37396641	true	explicit: poplar mosaic disease caused by BCMV	
217	PVDB-D00298	Dendrobium mosaic virus	literature_pvtext	10.3389/fpls.2023.1163232	37396641	37396641	wrong	sentence names BCMV; Dendrobium mosaic virus unrelated	
218	PVDB-D00299	Potato leafroll virus	literature_pvtext	10.1094/PDIS.1997.81.11.1311	30861740	30861740	weak	document-level; virus absent from the evidence sentence	
219	PVDB-D00300	Potato leafroll virus	DPV			Potato_leafroll_virus.md	true	DPV PLRV page: infectious nature of potato leafroll disease	
220	PVDB-D00301	Potato virus Y	literature_pvtext	10.1094/PDIS-10-12-0919-PDN	30722403	30722403	true	PVY recombinant strains credited with PTNRD spread	
221	PVDB-D00301	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	list mention; unrelated 'sweet potato virus'	
222	PVDB-D00302	Potato virus Y tuber necrosis strain	EPPO_gallery			eppo_gallery:17751	true	EPPO gallery for PVY tuber necrosis strain; tuber ringspot	
223	PVDB-D00302	Potato virus Y tuber necrosis strain	EPPO_gallery			eppo_gallery:17752	true	EPPO gallery for PVY tuber necrosis strain; tuber ringspot	
224	PVDB-D00302	Potato virus Y tuber necrosis strain	EPPO_gallery			eppo_gallery:17753	true	EPPO gallery for PVY tuber necrosis strain; tuber ringspot	
225	PVDB-D00304	Privet ringspot virus	literature_pvtext	10.1094/PHYTO-12-14-0387-R	26390186	26390186	true	title: ilarvirus associated with privet necrotic ringspot disease	
226	PVDB-D00306	of croton yellow vein mosaic virus	literature_pvtext	10.1186/1743-422X-9-43	22339942	22339942	weak	malformed entity fragment; sentence supports CYVMV isolate	malformed virus name
227	PVDB-D00311	Black raspberry necrosis virus	DPV			Black_raspberry_necrosis_virus.md	true	DPV BRNV page: causes raspberry veinbanding mosaic	
228	PVDB-D00311	Rubus yellow net virus	DPV			Rubus_yellow_net_virus.md	true	DPV RYNV page: causes raspberry veinbanding mosaic	
229	PVDB-D00311	Rubus yellow net virus	DPV			dpv:Rubus_yellow_net_virus_d188f03	true	DPV figure: raspberry veinbanding mosaic symptoms	
230	PVDB-D00312	Grapevine red blotch virus	literature_pvtext	10.3389/fpls.2018.01735	30555495	30555495	true	explicit: GRBV causal agent of red blotch disease	
231	PVDB-D00312	Grapevine red blotch virus	literature_pvtext	10.3390/v17091274	41012701	41012701	true	explicit: GRBV causal agent of red blotch disease	
232	PVDB-D00315	Beet necrotic yellow vein virus	DPV			Beet_necrotic_yellow_vein_virus.md	true	DPV BNYVV page: associated with rhizomania disease	
233	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1016/j.virol.2008.03.008	18423510	18423510	true	explicit: BNYVV causal agent of rhizomania	
234	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1111/mpp.12008	23279057	23279057	weak	vector mention only; virus absent from the sentence	
235	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1094/PD-90-0112B	30786497	30786497	true	explicit: BNYVV causal agent of rhizomania	
236	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1094/PDIS.2003.87.2.201C	30812933	30812933	true	title: rhizomania caused by BNYVV	
237	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1099/jgv.0.001777	35947097	35947097	true	explicit: BNYVV causing rhizomania disease	
238	PVDB-D00315	Beet necrotic yellow vein virus	literature_pvtext	10.1371/journal.ppat.1013840	41481767	41481767	true	explicit: BNYVV causing rhizomania disease	
239	PVDB-D00315	Beet necrotic yellow vein virus B	literature_pvtext	10.1016/j.virol.2008.03.008	18423510	18423510	true	explicit: BNYVV causal agent of rhizomania (B-type entity)	variant entity, species-level statement
240	PVDB-D00315	Beet necrotic yellow vein virus B	literature_pvtext	10.1094/PD-90-0112B	30786497	30786497	true	explicit: BNYVV causal agent of rhizomania (B-type entity)	variant entity, species-level statement
241	PVDB-D00315	Beet necrotic yellow vein virus B	literature_pvtext	10.1099/jgv.0.001777	35947097	35947097	true	BNYVV types causing rhizomania (B-type entity)	variant entity, species-level statement
242	PVDB-D00315	Beet necrotic yellow vein virus B	literature_pvtext	10.1371/journal.ppat.1013840	41481767	41481767	true	explicit: BNYVV causing rhizomania (B-type entity)	variant entity, species-level statement
243	PVDB-D00315	Benyvirus necrobetae	literature_pvtext	10.1371/journal.ppat.1013840	41481767	41481767	true	explicit: Benyvirus necrobetae causing rhizomania	
244	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1186/1743-422X-10-325	24176102	24176102	wrong	disease name only inside 'Rice black-streaked dwarf virus'	name-in-virus
245	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext		26955715	26955715	wrong	disease name only inside virus name; sentence is about MRDD	name-in-virus
246	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1007/s11248-016-9999-4	27900537	27900537	wrong	disease name only inside 'rice black-streaked dwarf virus'	name-in-virus
247	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1038/s41598-018-31919-z	30201997	30201997	wrong	disease name only inside 'rice black-streaked dwarf virus'	name-in-virus
248	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1094/PDIS-09-18-1532-RE	30856075	30856075	wrong	disease name only inside 'Rice Black-Streaked Dwarf Virus'	name-in-virus
249	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1111/mpp.12946	32510844	32510844	wrong	disease name only inside 'rice black-streaked dwarf virus'	name-in-virus
250	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.3389/fmicb.2020.588009	33117326	33117326	wrong	disease name only inside 'Rice Black-Streaked Dwarf Virus'	name-in-virus
251	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1002/ps.6410	33840148	33840148	wrong	disease name only inside 'rice black-streaked dwarf virus'	name-in-virus
252	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1016/j.jprot.2021.104314	34216810	34216810	wrong	disease name only inside 'Rice black-streaked dwarf virus'	name-in-virus
253	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.3390/v13102100	34696530	34696530	true	explicit: rice black-streaked dwarf disease caused by RBSDV	
254	PVDB-D00316	Rice black streaked dwarf virus	literature_pvtext	10.1002/ps.7917	38050810	38050810	wrong	disease name only inside 'rice black-streaked dwarf virus'	name-in-virus
255	PVDB-D00316	Rice stripe virus	literature_pvtext	10.1094/PHYTO-01-22-0040-R	35297646	35297646	wrong	sentence names RBSDV only; Rice stripe virus unrelated	
256	PVDB-D00317	Rice dwarf virus	literature_pvtext	10.1104/pp.105.072306	16299167	16299167	true	RDV P2 protein leads to rice dwarf symptoms	
257	PVDB-D00317	Rice dwarf virus	literature_pvtext	10.1128/JVI.02147-10	21191024	21191024	wrong	disease name only inside 'Rice dwarf viruses'	name-in-virus
258	PVDB-D00319	Rice ragged stunt virus	DPV			Rice_ragged_stunt_virus.md	wrong	DPV cross-reference; RGSV, not RRSV, causes rice grassy stunt	DPV page-level cross-reference
259	PVDB-D00321	Rice stripe virus	literature_pvtext	10.1270/jsbbs.15157	27436950	27436950	true	explicit: rice stripe disease caused by RSV	
260	PVDB-D00321	Rice stripe virus	literature_pvtext	10.1146/annurev-phyto-020620-113020	34077238	34077238	true	explicit: rice stripe disease caused by RSV	
261	PVDB-D00321	Rice stripe virus	literature_pvtext	10.3390/v16010073	38257773	38257773	true	explicit: rice stripe disease caused by RSV	
262	PVDB-D00321	Rice stripe virus	literature_pvtext	10.21769/BioProtoc.5383	40741407	40741407	true	explicit: rice stripe disease caused by RSV	
263	PVDB-D00324	Rice tungro bacilliform virus	literature_pvtext	10.1016/j.virol.2018.07.022	30081310	30081310	true	explicit: rice tungro disease caused by RTBV and RTSV	
264	PVDB-D00324	Rice tungro virus	literature_pvtext	10.1016/S0065-3527(06)66001-6	16877058	16877058	weak	document-level; virus absent from the evidence sentence	
265	PVDB-D00325	Rice yellow mottle virus	literature_pvtext	10.1093/ve/vead049	37649958	37649958	weak	document-level; virus absent from the evidence sentence	
266	PVDB-D00326	rice transitory yellowing virus	literature_pvtext	10.1007/s11427-020-1846-8	33452997	33452997	wrong	disease name only inside 'Rice yellow stunt virus'	name-in-virus
267	PVDB-D00327	Tomato leaf curl New Delhi virus	literature_pvtext	10.3390/plants12030490	36771575	36771575	true	title: ToLCNDV causing ridge gourd yellow mosaic disease	
268	PVDB-D00328	Grapevine Roditis leaf discoloration-associated virus	literature_pvtext	10.1016/j.virusres.2015.03.003	25791736	25791736	true	title: badnavirus associated with Roditis leaf discoloration	
269	PVDB-D00331	Emaravirus rosae	literature_pvtext	10.3390/v17060829	40573420	40573420	true	explicit: RRD caused by Emaravirus rosae	
270	PVDB-D00331	Rose rosette virus	literature_pvtext	10.1094/PDIS-05-14-0501-PDN	30703988	30703988	true	explicit: RRV associated with rose rosette disease	
271	PVDB-D00332	Rose spring dwarf-associated virus	literature_pvtext	10.1094/PDIS-92-4-0508	30769651	30769651	true	title: luteovirus associated with rose spring dwarf disease	
272	PVDB-D00337	Plum pox virus	literature	10.3389/fpls.2021.726881	34712254	Rnai-mediated process	true	explicit: sharka disease caused by plum pox virus	
273	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.1186/1472-6750-3-7	12823862	12823862	true	explicit: PPV etiological agent of sharka disease	
274	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.1111/j.1364-3703.2009.00535.x	19400838	19400838	true	explicit: PPV responsible for sharka disease	
275	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3390/v4112853	23202508	23202508	true	explicit: PPV causative agent of sharka disease	
276	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.1111/mpp.12169	24989162	24989162	true	PPV (sharka disease) infection apposition	
277	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3389/fpls.2015.00379	26106397	26106397	weak	document-level; virus absent from the evidence sentence	
278	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.1094/PDIS.1998.82.12.1405C	30845493	30845493	true	title: sharka disease caused by PPV	
279	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3389/fpls.2019.00286	30915093	30915093	true	explicit: sharka disease caused by PPV	
280	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3390/v12030308	32178365	32178365	true	explicit: PPV causes sharka disease	
281	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3390/ijms22073585	33808287	33808287	true	PPV, sharka disease apposition; no negation of causation	
282	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3389/fpls.2021.726881	34712254	34712254	true	explicit: sharka disease caused by plum pox virus	
283	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.1094/PHYTO-01-22-0032-R	35302895	35302895	true	explicit: PPV causes sharka disease	
284	PVDB-D00337	Plum Pox Virus	literature_pvtext	10.3390/ijms24010360	36613806	36613806	weak	document-level; virus absent from the evidence sentence	
285	PVDB-D00346	Soybean mosaic virus 4469-4/CHN/2004	literature_pvtext	10.1186/s12864-024-10523-8	38898399	38898399	true	explicit: soybean mosaic disease caused by SMV	
286	PVDB-D00347	Soybean vein necrosis-associated virus	literature_pvtext	10.1094/PDIS-11-12-1096-PDN	30722207	30722207	true	title: soybean vein necrosis disease caused by SVNaV	candidate promoted
287	PVDB-D00350	Squash leaf curl virus	DPV			Squash_leaf_curl_virus.md	true	DPV SqLCV page: squash leaf curl disease occurs	
288	PVDB-D00351	Squash mosaic virus	literature_pvtext	10.3390/microorganisms9071349	34206387	34206387	wrong	disease name only inside 'Squash Mosaic Viruses'	name-in-virus
289	PVDB-D00354	Prunus necrotic ringspot virus	DPV			Prunus_necrotic_ringspot_virus.md	true	DPV PNRSV page: Stecklenberg disease	
290	PVDB-D00356	High Plains virus	literature_pvtext	10.1094/PHYTO.2003.93.1.71	18944159	18944159	wrong	High Plains virus unrelated; agent is PPSMV	
291	PVDB-D00358	Strawberry mottle virus	literature_pvtext	10.3389/fmicb.2017.00745	28496438	28496438	true	SMoV found in association with strawberry decline disease	
292	PVDB-D00363	Subterranean clover stunt virus	DPV			Subterranean_clover_stunt_virus.md	true	DPV SCSV page: subterranean clover stunt disease	
293	PVDB-D00364	Beet necrotic yellow vein virus B	literature_pvtext	10.3390/v12060626	32531939	32531939	weak	document context; no causal clause for BNYVV-B	
294	PVDB-D00366	Sorghum mosaic virus	literature_pvtext	10.1186/s12870-022-03641-6	35585486	35585486	weak	document-level; virus absent from the evidence sentence	
295	PVDB-D00366	Sugarcane mosaic virus	literature_pvtext	10.3389/fpls.2017.00104	28228765	28228765	true	explicit: sugarcane mosaic disease mainly caused by SCMV	
296	PVDB-D00366	Sugarcane mosaic virus AOP	literature_pvtext	10.3389/fpls.2017.00104	28228765	28228765	true	explicit: SMD mainly caused by SCMV (AOP entity)	variant entity, species-level statement
297	PVDB-D00366	Sugarcane streak mosaic virus	literature_pvtext	10.4149/av_2017_404	29186959	29186959	true	explicit: SCSMV causal agent of sugarcane mosaic disease	candidate promoted: clause-break gate only
298	PVDB-D00366	Sugarcane streak mosaic virus	literature_pvtext	10.3390/plants12152805	37570959	37570959	true	explicit: SMD mainly caused by SCSMV	
299	PVDB-D00366	Sugarcane streak mosaic virus	literature_pvtext	10.1016/j.talanta.2025.127888	40049000	40049000	true	SCSMV-triggered sugarcane mosaic disease	
300	PVDB-D00366	Sugarcane streak mosaic virus	literature_pvtext	10.1126/sciadv.adr9432	41861008	41861008	true	explicit: SCSMV major cause of sugarcane mosaic disease	
301	PVDB-D00372	Sugarcane yellow leaf virus	literature_pvtext	10.3390/plants12173079	37687326	37687326	true	explicit: YLD caused by ScYLV	
302	PVDB-D00384	Potato leafroll virus	literature_pvtext	10.1007/s00705-014-2202-4	25119677	25119677	true	PLRV is a component cause of tobacco bushy top disease	
303	PVDB-D00385	Tobacco mosaic virus	literature_pvtext	10.1046/j.1364-3703.2001.00064.x	20572999	20572999	wrong	comparison of TEV/TMV host ranges; both are virus names	name-in-virus
304	PVDB-D00386	Ageratum yellow vein virus	literature_pvtext	10.1094/PDIS-92-1-0177B	30786379	30786379	true	title: AYVV causing tobacco leaf curl disease	
305	PVDB-D00386	Tomato yellow leaf curl China virus	literature_pvtext	10.1094/PDIS-92-1-0177B	30786379	30786379	true	listed as associated with tobacco leaf curl disease	candidate promoted: list but association stated
306	PVDB-D00388	TMV-GFP	literature	10.1016/j.pestbp.2023.105373	36963942	Zhinengcong	weak	virus absent; only a control statement	
307	PVDB-D00388	Colombian datura virus	literature_pvtext	10.1094/PDIS-93-2-0196B	30764129	30764129	wrong	negative ELISA for TMV among tested viruses	negative detection
308	PVDB-D00388	Tobacco mosaic virus	literature_pvtext	10.1016/j.pestbp.2023.105373	36963942	36963942	weak	document-level; virus absent from the evidence sentence	
309	PVDB-D00388	Tobacco mosaic virus	literature_pvtext	10.1016/j.ijbiomac.2023.126168	37553033	37553033	true	explicit: tobacco mosaic disease caused by TMV	
310	PVDB-D00389	Potato virus Y	literature_pvtext	10.1371/journal.pone.0302692	38722893	38722893	wrong	PVY necrosis trait is not the Tobacco necrosis disease (TNV)	homonym confusion
311	PVDB-D00390	Blueberry shock virus	literature_pvtext	10.1094/PDIS.1998.82.1.129C	30857058	30857058	wrong	'tobacco ringspot' here is a nepovirus name in serology	name-in-virus
312	PVDB-D00394	Potato virus Y	literature_pvtext	10.1371/journal.pone.0302692	38722893	38722893	true	PVY HC-Pro mutation involved in tobacco vein necrosis	
313	PVDB-D00394	Potato virus Y	literature_pvtext	10.1111/mpp.70304	42348179	42348179	true	explicit: PVY elicitation of tobacco vein necrosis	
314	PVDB-D00395	Potato virus Y	DPV			Potato_virus_Y.md	true	DPV PVY page: tobacco veinal necrosis caused by YN strains	
315	PVDB-D00395	Potato virus Y	literature_pvtext	10.1094/PDIS-07-13-0745-PDN	30708762	30708762	weak	strain-name designation only; no causal statement	strain-name designation
316	PVDB-D00395	Potato virus Y	literature_pvtext	10.1094/PDIS-03-12-0249-PDN	30727233	30727233	weak	strain-name designation only; no causal statement	strain-name designation
317	PVDB-D00395	Potato virus Y	literature_pvtext	10.1094/PDIS.2002.86.10.1177C	30818522	30818522	true	explicit: PVY strains that cause tobacco veinal necrosis	
318	PVDB-D00399	Bean yellow dwarf virus	literature_pvtext	10.1002/bit.22299	19309755	19309755	wrong	'tomato bush stunt virus' is a virus name; BYDV unrelated	name-in-virus
319	PVDB-D00400	Tomato bushy stunt virus	literature_pvtext	10.1128/JVI.75.5.2411-2420.2001	11160744	11160744	wrong	tombusvirus chimera study; name used as virus shorthand	mirror of Cymbidium case
320	PVDB-D00405	Tomato leaf curl virus	literature_pvtext	10.1007/s00299-020-02584-2	32860518	32860518	true	explicit: tomato curl leaf disease caused by ToLCV	
321	PVDB-D00409	Tomato leaf curl Gujarat virus	literature_pvtext	10.1007/s11033-025-10499-y	40232328	40232328	weak	disease-only statement; virus absent	
322	PVDB-D00409	Tomato leaf curl New Delhi virus	literature_pvtext	10.1007/s00122-021-03783-5	33554270	33554270	weak	document-level; virus absent from the evidence sentence	
323	PVDB-D00409	Tomato yellow leaf curl virus	literature_pvtext	10.1186/s12985-024-02540-6	39605076	39605076	true	explicit: TYLCV causing tomato leaf curl disease	
324	PVDB-D00416	Blueberry shock virus	literature_pvtext	10.1094/PDIS.1998.82.1.129C	30857058	30857058	wrong	serological comparison list; BSV unrelated	
325	PVDB-D00418	Colombian datura virus	literature_pvtext	10.1094/PDIS-93-2-0196B	30764129	30764129	wrong	negative ELISA for TSWV among tested viruses	negative detection
326	PVDB-D00418	Tomato spotted wilt virus	literature_pvtext		26080477	26080477	true	explicit: tomato spotted wilt disease caused by TSWV	
327	PVDB-D00418	Tomato spotted wilt virus	literature_pvtext	10.1016/j.coviro.2015.08.003	26340723	26340723	weak	historical statement; virus absent from the sentence	
328	PVDB-D00418	Tomato spotted wilt virus	literature_pvtext	10.1094/PDIS-02-26-0339-RE	42410685	42410685	weak	document-level; virus absent from the evidence sentence	
329	PVDB-D00418	Tomato spotted wilt virus	literature_pvtext	10.1073/pnas.94.15.8261	9223349	9223349	wrong	disease name only inside 'tomato spotted wilt (TSWV) tospovirus'	name-in-virus
330	PVDB-D00419	by Tomato yellow leaf curl virus	literature_pvtext	10.3390/microorganisms9040740	33916319	33916319	weak	malformed entity fragment; sentence supports TYLCV cause	malformed virus name
331	PVDB-D00419	by Tomato yellow leaf curl virus	literature_pvtext	10.1016/j.plantsci.2023.111955	38097048	38097048	weak	malformed entity fragment; sentence supports TYLCV cause	malformed virus name
332	PVDB-D00419	Datura leaf curl virus	literature_pvtext	10.1007/s00705-017-3574-z	28980080	28980080	wrong	DLCuV only related to TYLCD-causing begomoviruses	comparative misread
333	PVDB-D00419	of Tomato Yellow Leaf Curl Virus	literature_pvtext	10.1094/PDIS-06-14-0651-PDN	30699825	30699825	weak	malformed entity fragment; title supports TYLCV cause	malformed virus name
334	PVDB-D00419	of Tomato Yellow Leaf Curl Virus	literature_pvtext	10.1094/PDIS-91-8-1056A	30780456	30780456	weak	malformed entity fragment; title supports TYLCV association	malformed virus name
335	PVDB-D00419	Tomato yellow leaf curl Sardinia virus	literature_pvtext		18396845	18396845	true	explicit: TYLCD epidemic caused by TYLCSV and TYLCV	
336	PVDB-D00419	Tomato yellow leaf curl Thailand virus	literature_pvtext	10.3390/v13081434	34452299	34452299	weak	document-level; TYLCTHV absent from the sentence	
337	PVDB-D00419	Tomato yellow leaf curl Thailand virus	literature_pvtext	10.3390/plants13223198	39599406	39599406	weak	document-level; TYLCTHV absent from the sentence	
338	PVDB-D00419	Tomato yellow leaf curl Thailand virus	literature_pvtext	10.3390/insects16070721	40725351	40725351	weak	document-level; TYLCTHV absent from the sentence	
339	PVDB-D00419	Tomato yellow leaf curl virus	literature_pvtext	10.1094/PDIS-06-14-0651-PDN	30699825	30699825	true	title: mild TYLCV strain cause of TYLCD	gate false negative on virus-in-evidence
340	PVDB-D00419	Tomato yellow leaf curl virus	literature_pvtext	10.1094/PDIS-91-8-1056A	30780456	30780456	true	title: TYLCV associated with TYLCD	gate false negative on virus-in-evidence
341	PVDB-D00419	Tomato yellow leaf curl virus	literature_pvtext	10.3390/plants14091353	40364383	40364383	weak	document-level; virus absent from the evidence sentence	
342	PVDB-D00419	Tomato yellow leaf curl virus	literature_pvtext	10.1111/mpp.70230	41731338	41731338	true	explicit: TYLCV responsible for TYLCD	
343	PVDB-D00419	Watermelon chlorotic stunt virus	literature_pvtext	10.1094/PDIS-08-12-0712-PDN	30722382	30722382	true	title: WCSV associated with tomato yellow leaf curl disease	
344	PVDB-D00422	Potato leafroll virus	DPV			Potato_leafroll_virus.md	true	DPV PLRV page: tomato yellow top diseases	
345	PVDB-D00424	Tomato chlorosis virus	literature_pvtext	10.1094/PDIS-08-20-1642-RE	33107791	33107791	true	ToCV management to prevent tomato yellowing disease	
346	PVDB-D00425	Tomato chlorosis virus	literature_pvtext	10.1094/PDIS-01-16-0054-RE	30682999	30682999	true	explicit: ToCV implicated in tomato yellows disease	
347	PVDB-D00426	Tomato torrado virus	literature_pvtext	10.1007/s00705-006-0917-6	17226066	17226066	true	ToTV isolated from torrado-symptomatic tomato plants	
348	PVDB-D00426	Tomato torrado virus	literature_pvtext	10.1007/s00705-016-2774-2	26887971	26887971	true	explicit: torrado disease caused by ToTV	
349	PVDB-D00427	Citrus tristeza virus	literature_pvtext	10.1186/s12864-017-4174-8	29089035	29089035	true	explicit: tristeza disease caused by CTV	
350	PVDB-D00429	Tomato leaf curl virus	literature_pvtext	10.1094/PDIS.1998.82.1.127A	30857049	30857049	weak	agent described only as 'a geminivirus'	
351	PVDB-D00433	Rice tungro bacilliform virus	DPV			Rice_tungro_bacilliform_virus.md	true	DPV RTBV page: RTBV induces tungro disease	
352	PVDB-D00433	Rice tungro virus	literature_pvtext	10.1016/S0065-3527(06)66001-6	16877058	16877058	weak	document-level; virus absent from the evidence sentence	
353	PVDB-D00441	Beet yellow stunt virus	DPV			Beet_yellow_stunt_virus.md	true	DPV BYSV page: causes yellow twisting stunt disease	
354	PVDB-D00443	Alfalfa mosaic virus	literature_pvtext	10.3390/plants10030459	33670990	33670990	wrong	'vein enation' is a symptom in a list; AMV unrelated	symptom-term false positive
355	PVDB-D00443	Citrus vein enation virus	literature_pvtext	10.1094/PHYTO-03-13-0068-R	23718835	23718835	true	CVEV detected in plants affected by vein enation disease	
356	PVDB-D00443	Papaya leaf curl virus	literature_pvtext	10.1094/PDIS.2003.87.2.204A	30812941	30812941	wrong	symptom term in papaya; PaLCuV unrelated	symptom-term false positive
357	PVDB-D00444	Rice tungro spherical virus	DPV			Rice_tungro_spherical_virus.md	true	DPV RTSV page: cause of waika disease of rice	
358	PVDB-D00447	Tomato leaf curl virus	literature_pvtext	10.1094/PDIS.2000.84.1.102A	30841206	30841206	true	title: watermelon leaf curl associated with ToLCV-India	
359	PVDB-D00449	Wheat streak mosaic virus	literature_pvtext	10.1094/PDIS.2001.85.4.443B	30831984	30831984	wrong	WSMV here is watermelon silver mottle virus; WSMV entity unrelated	abbreviation collision
360	PVDB-D00450	Squash vein yellowing virus	literature_pvtext	10.1094/PDIS-03-13-0322-PDN	30708495	30708495	weak	document-level; SqVYV absent from the evidence sentence	
361	PVDB-D00451	Wheat dwarf virus	literature_pvtext	10.1094/PDIS-10-24-2062-RE	40911025	40911025	weak	document-level; virus absent from the evidence sentence	
362	PVDB-D00453	Wheat stripe mosaic virus	literature_pvtext	10.1038/s41598-026-37557-0	41593318	41593318	true	explicit: soil-borne wheat mosaic disease caused by WhSMV	
363	PVDB-D00455	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	list mention; unrelated 'sweet potato virus'	
364	PVDB-D00457	sweet potato virus	literature_pvtext	10.3390/plants10020233	33504044	33504044	wrong	list mention; unrelated 'sweet potato virus'	"""


# ---------------------------------------------------------------------------
# review table
# ---------------------------------------------------------------------------
def parse_review(text: str) -> list[dict]:
    rows: list[dict] = []
    for lineno, line in enumerate(text.strip("\n").split("\n"), 1):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != len(REVIEW_COLUMNS):
            raise ValueError(
                f"review line {lineno}: expected {len(REVIEW_COLUMNS)} fields, "
                f"got {len(parts)}"
            )
        rec = dict(zip(REVIEW_COLUMNS, parts))
        seq = int(rec["seq"])
        if seq != len(rows) + 1:
            raise ValueError(
                f"review line {lineno}: seq {seq} out of order "
                f"(expected {len(rows) + 1})"
            )
        if rec["verdict"] not in VERDICTS:
            raise ValueError(f"review line {lineno}: bad verdict {rec['verdict']!r}")
        if not rec["reason"]:
            raise ValueError(f"review line {lineno}: empty reason")
        if len(rec["reason"]) > MAX_REASON:
            raise ValueError(
                f"review line {lineno}: reason longer than {MAX_REASON} chars"
            )
        if not rec["disease_id"] or not rec["virus"] or not rec["source"]:
            raise ValueError(f"review line {lineno}: missing identity field")
        rows.append(rec)
    return rows


def link_key(disease_id: str, link: dict) -> tuple:
    return (
        disease_id,
        link["virus"],
        link["source"],
        link.get("doi") or "",
        link.get("pmid") or "",
        link.get("ref") or "",
    )


def review_key(rec: dict) -> tuple:
    return (
        rec["disease_id"],
        rec["virus"],
        rec["source"],
        rec["doi"],
        rec["pmid"],
        rec["ref"],
    )


# ---------------------------------------------------------------------------
# error-pattern classifier (audit only; verdicts come from the review table)
# ---------------------------------------------------------------------------
PATTERN_RULES = (
    ("name_only_inside_virus_name", (
        "disease name only inside",
        "disease name only in '",
        "name used as virus shorthand",
        "'tobacco ringspot' here",
        "'tomato bush stunt virus'",
    )),
    ("negative_or_absent_detection", ("negative",)),
    ("unrelated_virus_or_alias_collision", (
        "unrelated", "alias", "malformed", "truncated entity", "collision",
        "generic",
    )),
    ("wrong_pathosystem_or_symptom_term", (
        "homonym", "symptom term", "is a symptom", "cross-reference",
        "biocontrol", "no part in causing", "differentiat",
        "not cassava mosaic", "not maize lethal necrosis", "not papaya",
        "is not the",
    )),
    ("comparison_or_relatedness_only", (
        "compar", "relative", "related to", "shorthand",
    )),
    ("document_level_cooccurrence", ("document-level", "document context")),
    ("strain_isolate_or_unnamed_agent", (
        "strain-name", "strain name", "isolate name", "isolate only",
        "strain name only", "only as", "not named",
    )),
    ("list_or_ambiguous_attribution", (
        "list", "ambiguous", "fragment", "apposition",
    )),
    ("no_causal_assertion", (
        "no causal", "association only", "co-occurrence", "detection",
        "resistance-programme", "control statement", "historical",
        "resistance model", "vector mention", "isolated from",
        "mixed infection", "absent", "no virus attribution",
    )),
)


def classify(reason: str) -> str:
    low = reason.lower()
    for name, needles in PATTERN_RULES:
        if any(n in low for n in needles):
            return name
    return "other"


# ---------------------------------------------------------------------------
# reported boundary / systematic cases (1-based review seq)
# ---------------------------------------------------------------------------
BOUNDARY_CASES = (
    (
        "Beet yellows -> Beet yellows virus (comparative sentence)",
        [25, 26],
        "25 is a DPV main-virus page disease statement and is kept; 26 is a "
        "phylogeny sentence where 'beet yellows (BYV)' is virus shorthand and "
        "is rejected.",
    ),
    (
        "Celery mosaic -> Carrot virus Y (short-name ambiguity)",
        [72],
        "'Celery mosaic' is the virus name (CeMV) in a list of recent virus "
        "migrants; no disease attribution to Carrot virus Y.",
    ),
    (
        "Cymbidium ringspot -> TBSV (short name)",
        [113, 319],
        "Both sentences use 'cymbidium ringspot' / 'tomato bushy stunt' as "
        "tombusvirus short names in a chimera study; no disease claim.",
    ),
    (
        "DPV page-level cross-reference: Apple stem pitting -> ASGV",
        [9],
        "The sentence explicitly differentiates apple stem pitting from ASGV; "
        "the agent is Apple stem pitting virus.",
    ),
    (
        "DPV page-level cross-reference: Fiji -> Oat sterile dwarf virus",
        [119],
        "Fiji disease is caused by Sugarcane Fiji disease virus (seq 120); the "
        "OSDV page only cross-references it.",
    ),
    (
        "DPV page-level cross-reference: Rice grassy stunt -> Rice ragged stunt virus",
        [258],
        "Rice grassy stunt is caused by Rice grassy stunt virus; the RRSV page "
        "differentiates the two diseases.",
    ),
    (
        "Tobacco mosaic links",
        [303, 306, 307, 308, 309],
        "Only 309 states the causal relation; 303 is a TEV/TMV host-range "
        "comparison, 306 has no virus in the sentence, 307 is a negative ELISA "
        "panel, 308 is document-level.",
    ),
    (
        "Cucumber mosaic links",
        [106, 107, 108, 109, 110],
        "106/108 are negative ELISA/serology, 109 a generic alias entity, 110 "
        "uses ZYMV as a biocontrol agent, 107 is document-level only.",
    ),
    (
        "Systematic: rice black-streaked dwarf inside the virus name",
        [244, 245, 246, 247, 248, 249, 250, 251, 252, 254],
        "The disease name occurs only inside 'rice black-streaked dwarf virus'; "
        "only seq 253 has an independent disease phrase and is kept.",
    ),
)


# ---------------------------------------------------------------------------
# output helpers
# ---------------------------------------------------------------------------
def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, payload) -> None:
    atomic_write_text(
        path, json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    )


def tsv_clean(value) -> str:
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def build(review_rows: list[dict], validated: dict) -> tuple[dict, dict, str]:
    by_key: dict[tuple, dict] = {}
    for rec in review_rows:
        k = review_key(rec)
        if k in by_key:
            raise ValueError(f"duplicate review row for {k}")
        by_key[k] = rec

    verdict_for: dict[tuple, str] = {}
    log_rows: list[dict] = []
    missing: list[tuple] = []
    seq = 0

    for disease in validated["diseases"]:
        did = disease["disease_id"]
        for link in disease["viruses"]:
            if link["evidence_status"] not in TIERS:
                continue
            k = link_key(did, link)
            rec = by_key.get(k)
            if rec is None:
                missing.append((did, disease["name"], link["virus"],
                                link["source"], link.get("doi"),
                                link.get("pmid"), link.get("ref")))
                continue
            seq += 1
            if int(rec["seq"]) != seq:
                raise ValueError(
                    "review table order does not match the validated link order "
                    f"at seq {rec['seq']} (expected {seq}): "
                    f"{did} / {link['virus']}"
                )
            verdict_for[k] = rec["verdict"]
            log_rows.append({
                "seq": seq,
                "disease_id": did,
                "name": disease["name"],
                "virus": link["virus"],
                "source": link["source"],
                "evidence_status": link["evidence_status"],
                "verdict": rec["verdict"],
                "reason": rec["reason"],
                "reviewer_note": rec["reviewer_note"],
            })

    if missing:
        sample = "\n".join("  " + " | ".join(map(str, m)) for m in missing[:10])
        raise RuntimeError(
            f"{len(missing)} supported/candidate links have no verdict:\n{sample}"
        )
    unused = set(by_key) - set(verdict_for)
    if unused:
        sample = "\n".join("  " + " | ".join(map(str, k)) for k in list(unused)[:10])
        raise RuntimeError(
            f"{len(unused)} review rows match no validated link:\n{sample}"
        )

    # ---------------- curated layer ----------------
    curated_diseases = []
    for disease in validated["diseases"]:
        did = disease["disease_id"]
        kept = [
            link for link in disease["viruses"]
            if link["evidence_status"] in TIERS
            and verdict_for.get(link_key(did, link)) == "true"
        ]
        if not kept:
            continue
        entry = dict(disease)
        entry["viruses"] = kept
        # keep the validated disease schema, but every embedded link list and
        # every aggregate now describes the curated layer only
        entry["viruses_supported"] = [
            link for link in kept if link["evidence_status"] == "supported"
        ]
        entry["viruses_candidate"] = [
            link for link in kept if link["evidence_status"] == "candidate"
        ]
        entry["n_supported"] = len(entry["viruses_supported"])
        entry["n_candidate"] = len(entry["viruses_candidate"])
        entry["n_rejected"] = 0
        entry["n_plant"] = sum(1 for link in kept if link.get("virus_scope") == "plant")
        entry["n_nonplant"] = sum(1 for link in kept if link.get("virus_scope") == "nonplant")
        entry["n_unknown"] = sum(
            1 for link in kept if link.get("virus_scope") not in ("plant", "nonplant")
        )
        entry["all_nonplant"] = bool(kept) and entry["n_nonplant"] == len(kept)
        names = []
        for link in kept:
            if link["virus"] not in names:
                names.append(link["virus"])
        entry["viruses_curated"] = names
        entry["n_curated"] = len(kept)
        curated_diseases.append(entry)

    curated_links = [l for d in curated_diseases for l in d["viruses"]]
    by_source = Counter(l["source"] for l in curated_links)
    stats = {
        "diseases_with_curated": len(curated_diseases),
        "curated_links": len(curated_links),
        "from_supported": sum(
            1 for l in curated_links if l["evidence_status"] == "supported"
        ),
        "from_candidate": sum(
            1 for l in curated_links if l["evidence_status"] == "candidate"
        ),
        "viruses": len({l["virus"] for l in curated_links}),
        "by_source": dict(sorted(by_source.items())),
    }

    verification = Counter(
        (r["evidence_status"], r["verdict"]) for r in log_rows
    )
    tier_counts = {
        tier: {
            "true": verification[(tier, "true")],
            "weak": verification[(tier, "weak")],
            "wrong": verification[(tier, "wrong")],
            "reviewed": sum(verification[(tier, v)] for v in VERDICTS),
        }
        for tier in TIERS
    }
    for tier, counts in tier_counts.items():
        counts["precision"] = round(counts["true"] / counts["reviewed"], 4)

    curated_payload = {
        "generated": now_utc(),
        "sources": validated.get("sources", []),
        "provenance": {
            **validated.get("provenance", {}),
            "curation": {
                "build": "src/knowledge/disease_entities/curate_disease_links.py",
                "input": "data/site/disease_index_validated.json",
                "review": "link-by-link manual review of all supported+candidate links",
                "published_verdicts": ["true"],
                "excluded_verdicts": ["weak", "wrong"],
                "precision_supported": tier_counts["supported"]["precision"],
                "precision_candidate": tier_counts["candidate"]["precision"],
                "field_semantics": {
                    "viruses": "curated (verdict=true) links only",
                    "viruses_supported": "curated links whose original tier was supported",
                    "viruses_candidate": "curated links whose original tier was candidate",
                    "n_supported": "count of curated links from the supported tier",
                    "n_candidate": "count of curated links from the candidate tier",
                    "n_rejected": "always 0: rejected links are not carried into this layer",
                    "n_plant / n_nonplant / n_unknown / all_nonplant":
                        "recomputed over the curated links",
                    "n_curated": "number of curated links (a virus may appear in several links)",
                    "viruses_curated": "unique virus names among the curated links",
                },
            },
        },
        "stats": stats,
        "diseases": curated_diseases,
    }

    # ---------------- audit ----------------
    wrong = [r for r in log_rows if r["verdict"] == "wrong"]
    weak = [r for r in log_rows if r["verdict"] == "weak"]
    non_true = wrong + weak

    pattern_counts: dict[str, Counter] = {}
    pattern_examples: dict[str, list[dict]] = {}
    for row in non_true:
        name = classify(row["reason"])
        pattern_counts.setdefault(name, Counter())[row["verdict"]] += 1
        pattern_examples.setdefault(name, [])
        if len(pattern_examples[name]) < 3:
            pattern_examples[name].append({
                "disease_id": row["disease_id"],
                "disease": row["name"],
                "virus": row["virus"],
                "source": row["source"],
                "verdict": row["verdict"],
                "reason": row["reason"],
            })

    error_patterns = []
    for name, counts in sorted(
        pattern_counts.items(), key=lambda kv: -sum(kv[1].values())
    ):
        error_patterns.append({
            "pattern": name,
            "count": sum(counts.values()),
            "verdicts": {
                "wrong": counts.get("wrong", 0),
                "weak": counts.get("weak", 0),
            },
            "examples": pattern_examples[name],
        })
    uncovered = pattern_counts.get("other", Counter())
    if uncovered:
        raise RuntimeError(
            f"{sum(uncovered.values())} non-true rows have no error pattern"
        )

    log_by_seq = {r["seq"]: r for r in log_rows}
    boundary_cases = []
    for title, seqs, conclusion in BOUNDARY_CASES:
        links = []
        for s in seqs:
            row = log_by_seq[s]
            links.append({
                "seq": s,
                "disease_id": row["disease_id"],
                "disease": row["name"],
                "virus": row["virus"],
                "source": row["source"],
                "evidence_status": row["evidence_status"],
                "verdict": row["verdict"],
                "reason": row["reason"],
            })
        boundary_cases.append({
            "case": title,
            "link_count": len(links),
            "verdicts": dict(Counter(l["verdict"] for l in links)),
            "links": links,
            "conclusion": conclusion,
        })

    dpv_eppo_true = sum(
        1 for r in log_rows
        if r["evidence_status"] == "supported"
        and r["verdict"] == "true"
        and r["source"] in ("DPV", "EPPO_gallery")
    )
    sup_true = tier_counts["supported"]["true"]
    sup_reviewed = tier_counts["supported"]["reviewed"]
    sensitivity = {
        "document_policy": (
            "DPV main-virus pages and EPPO gallery captions are counted as true "
            "document-level attribution; DPV cross-reference pages are not"
        ),
        "supported_true_from_dpv_eppo": dpv_eppo_true,
        "curated_links_from_dpv_eppo": (
            by_source.get("DPV", 0) + by_source.get("EPPO_gallery", 0)
        ),
        "supported_precision_if_dpv_eppo_counted_weak": round(
            (sup_true - dpv_eppo_true) / sup_reviewed, 4
        ),
        "supported_precision_excluding_dpv_eppo": round(
            (sup_true - dpv_eppo_true) / (sup_reviewed - dpv_eppo_true), 4
        ),
    }

    audit_payload = {
        "generated": now_utc(),
        "reviewed": {
            "supported": tier_counts["supported"]["reviewed"],
            "candidate": tier_counts["candidate"]["reviewed"],
        },
        "verdicts": tier_counts,
        "precision_supported": tier_counts["supported"]["precision"],
        "precision_candidate": tier_counts["candidate"]["precision"],
        "error_patterns": error_patterns,
        "boundary_cases": boundary_cases,
        "sensitivity": sensitivity,
        "method": {
            "review": "manual, every supported and candidate link",
            "input": "data/site/disease_index_validated.json",
            "evidence": "evidence_sentence (full source sentence), doi/ref as context only",
            "network": False,
            "true_requires": "sentence-level causal/association statement, real disease name, no negation/comparison misread",
            "weak_requires": "real disease name but document-level, list, aside, strain-name or vague attribution",
            "wrong_requires": "no known pathogenic relation, fake/fragment name, negative detection, or disease name only inside a virus name",
            "document_policy": "DPV main-virus page and EPPO gallery captions accepted as document-level attribution; DPV cross-reference pages are not",
        },
        "notes": [
            "candidate is a rule-based evidence tier and is not published as confirmed; "
            "55 candidate links survive manual review and are promoted to curated.",
            "supported precision counts manual verdicts, not rule-gate status.",
            "Most DPV/EPPO links are caption/page disease statements without a virus "
            "mention in the sentence; see sensitivity for the strict alternative.",
        ],
    }

    header = "\t".join([
        "disease_id", "name", "virus", "source", "evidence_status",
        "verdict", "reason", "reviewer_note",
    ])
    lines = [header]
    for row in log_rows:
        lines.append("\t".join(tsv_clean(row[c]) for c in (
            "disease_id", "name", "virus", "source", "evidence_status",
            "verdict", "reason", "reviewer_note",
        )))
    log_text = "\n".join(lines) + "\n"

    return curated_payload, audit_payload, log_text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="build in memory and print the summary, write nothing")
    args = ap.parse_args()

    review_rows = parse_review(REVIEW_TABLE)
    validated = json.loads(VALIDATED.read_text(encoding="utf-8"))
    curated, audit, log_text = build(review_rows, validated)

    stats = curated["stats"]
    print(f"reviewed        : {audit['reviewed']['supported']} supported + "
          f"{audit['reviewed']['candidate']} candidate = "
          f"{audit['reviewed']['supported'] + audit['reviewed']['candidate']}")
    for tier in TIERS:
        v = audit["verdicts"][tier]
        print(f"{tier:<16}: true {v['true']:3d}  weak {v['weak']:3d}  "
              f"wrong {v['wrong']:3d}  precision {v['precision']:.2%}")
    print(f"curated         : {stats['curated_links']} links / "
          f"{stats['diseases_with_curated']} diseases / {stats['viruses']} viruses")
    print(f"from supported  : {stats['from_supported']}")
    print(f"from candidate  : {stats['from_candidate']}")
    print(f"by source       : {stats['by_source']}")

    if args.check:
        print("--check: nothing written")
        return 0

    atomic_write_json(CURATED, curated)
    atomic_write_json(AUDIT, audit)
    atomic_write_text(LOG, log_text)
    print(f"wrote {CURATED.relative_to(ROOT)}")
    print(f"wrote {AUDIT.relative_to(ROOT)}")
    print(f"wrote {LOG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
