#!/usr/bin/env python
"""Build the compound chemical-class layer for /genes/chem/.

Input
-----
data/site/antivirals.json       1,670 literature-mined compound names
data/site/compound_index.json   PubChem SMILES for the mapped subset (385)

Output
------
data/site/compound_classes.json
    {"generated": ..., "method": ...,
     "coverage": {...}, "stats": {...},
     "compounds": {name: {kind, kind_zh, chem_class, subclass,
                          basis, rule}}}

Why rules and not a database
----------------------------
The curated antivirals layer carries no chemical taxonomy.  PubChem's
classification trees (ChEBI / KEGG phytochemicals) only exist for the 385
structure-mapped compounds, and a large share of the remaining names are not
single compounds at all (microbes, proteins, RNAi constructs, extracts,
laboratory codes).  This builder therefore applies:

  1. RDKit substructure rules for the 385 SMILES (flavonoid / coumarin /
     quinone / alkaloid core / phenolic acid / phenol / long-chain acid);
  2. a curated name lexicon for well-known natural-product classes
     (flavonoids, alkaloids, phenolics, terpenoids, saccharides ...);
  3. functional-type rules (microbe / protein / nucleic acid / extract /
     nanomaterial / non-compound phrase / lab code).

Every row records ``basis`` (structure | name | structure+name | none) and
the matched rule, so coverage is explicit rather than silently guessed.
This is a browsing aid, not an authoritative taxonomy.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
ANTIVIRALS = ROOT / "data" / "site" / "antivirals.json"
INDEX = ROOT / "data" / "site" / "compound_index.json"
OUT = ROOT / "data" / "site" / "compound_classes.json"

# ---------------------------------------------------------------- name lexicons
# (regex, class_zh, subclass_zh, rule)
NAME_RULES_RAW: list[tuple[str, str, str, str]] = [
    # flavonoids
    (r"flavon|flavone|flavonol|flavanone|flavanol|isoflav|neoflav|chalcon|aurone|"
     r"quercetin|kaempferol|myricetin|fisetin|morin\b|rutin|hesperidin|naringenin|"
     r"apigenin|luteolin|baicalein|wogonin|genistein|daidzein|biochanin|puerarin|"
     r"catechin|epicatechin|epigallocatechin|theaflavin|anthocyan|proanthocyan|"
     r"silybin|silymarin|glyceollin|medicarpin|formononetin|icariin",
     "黄酮类", "", "name:flavonoid"),
    # alkaloids
    (r"alkaloid|berberine|palmatine|jatrorrhizine|sanguinarine|chelerythrine|"
     r"matrine|oxymatrine|sophoridine|sophocarpine|cytisine|aloperine|"
     r"harmine|harmaline|harmane|tryptanthrin|evodiamine|rutaecarpine|"
     r"dictamnine|skimmianine|fagarine|magnoflorine|protopine|allocryptopine|"
     r"corydaline|tetrahydropalmatine|laudanosine|coptisine|epiberberine|"
     r"strychnine|brucine|reserpine|ajmaline|vincristine|vinblastine|catharanthine|"
     r"quinine|quinidine|cinchonine|cinchonidine|colchicine|colchiceine|"
     r"nicotine|nornicotine|anabasine|anatabine|myosmine|tomatine|solanine|"
     r"tomatidine|solanidine|atropine|scopolamine|hyoscyamine|"
     r"caffeine|theobromine|theophylline|capsaicin|piperine|piperlongumine|"
     r"sinomenine|dauricine|cepharanthine|tetrandrine|fangchinoline|leonurine|"
     r"huperzine|galantamine|lycorine|emetine|morphine|codeine|papaverine|"
     r"noscapine|tryptamine|gramine|hordenine|vicine|convicine|"
     r"echinopsine|dicentrine|glaucine|boldine|isoboldine|reticuline|quinolizidine|"
     r"indole|indolizidine|indolizidinone|quinoline|isoquinoline|"
     r"tylophorine|antofine|cryptopleurine|pulmonarin|hamacanthin|camalexin|"
     r"hyrtinadine|arecoline|deoxyvasicinone|barettin|chloroquine|aldisine|"
     r"cryptolepine|naamine|polycarpine|vasicinone|phenanthridine|carboline|"
     r"acridine",
     "生物碱", "", "name:alkaloid"),
    # phenolics (checked after flavonoids/alkaloids)
    (r"phenol|phenolic|polyphenol|pyrogallol|phloroglucinol|resorcinol|"
     r"hydroquinone|catechol|guaiacol|eugenol|isoeugenol|thymol|carvacrol|"
     r"salicylate|salicylic|acetylsalicylic|acetylsalicylate|gallic acid|ellagic|tannic|tannin|lignin|"
     r"caffeic|ferulic|coumaric|cinnamic|sinapic|chlorogenic|rosmarinic|"
     r"protocatechuic|vanillic|syringic|gentisic|gallate|"
     r"resveratrol|piceatannol|oxyresveratrol|gossypol|curcumin|"
     r"honokiol|magnolol|isomagnolol|bakuchiol",
     "酚类", "", "name:phenolic"),
    # terpenoids / steroids / saponins
    (r"terpen|terpenoid|monoterp|sesquiterp|diterp|triterp|tetraterp|"
     r"limonene|menthol|menthone|camphor|pinene|borneol|cineole|eucalyptol|"
     r"linalool|geraniol|nerol|citral|citronellol|carvone|thujone|"
     r"artemisinin|artesunate|artemether|dihydroartemisinin|"
     r"triptolide|celastrol|azadirachtin|toosendanin|"
     r"oleanolic|ursolic|betulinic|maslinic|corosolic|glycyrrhizin|glycyrrhizic|"
     r"glycyrrhetinic|saponin|ginsenoside|notoginsenoside|astragaloside|"
     r"paeoniflorin|andrographolide|parthenolide|costunolide|dehydrocostuslactone|"
     r"brassinolide|brassinosteroid|castasterone|withanolide|"
     r"lupeol|betulin|sitosterol|stigmasterol|ergosterol|cholesterol|squalene|"
     r"farnesol|patchoulol|santalol|bisabolol|zingiberene|curcumol|curdione|"
     r"germacrone|tanshinone|cryptotanshinone|salannin|nimbin|"
     r"lanosterol|cucurbitacin|mogroside|stevioside|rebaudioside",
     "萜类", "", "name:terpenoid"),
    # quinones
    (r"quinone|juglone|plumbagin|lawsone|emodin|rhein\b|aloe-emodin|"
     r"shikonin|alkannin|hypericin|anthraquinone|naphthoquinone|"
     r"benzoquinone|oryzalin|dithianon|thymoquinone|lapachol",
     "醌类", "", "name:quinone"),
    # coumarins
    (r"coumarin|psoralen|imperatorin|bergapten|osthole|xanthotoxin|"
     r"scopoletin|umbelliferone|esculin|fraxin|aesculin|daphnetin|"
     r"warfarin|dicoumarol|scoparone|isoscopoletin|calycosin",
     "香豆素类", "", "name:coumarin"),
    # lignans
    (r"lignan|podophyllotoxin|deoxypodophyllotoxin|etoposide|teniposide|"
     r"schisandrin|arctigenin|matairesinol|secoisolariciresinol|pinoresinol|"
     r"lariciresinol|syringaresinol|trachelogenin|enterolactone|furofuran",
     "木脂素类", "", "name:lignan"),
    # saccharides / polysaccharides
    (r"chitosan|chitin|lignin|carrageenan|alginate|alginic|laminarin|glucan|"
     r"mannan|oligosaccharide|polysaccharide|saccharide|sucrose|glucose|"
     r"fructose|xylose|dextran|pectin|starch|cellulose|galactomannan|"
     r"glucomannan|fucoidan|ulvan|rhamnan|trehalose|mannitol|sorbitol|"
     r"inulin|cyclodextrin|lentinan|schizophyllan|pullulan|xanthan|gum\b|"
     r"glycoside|glucoside|rhamnoside|galactoside|arabinoside|poly-ga|polygalacturonic|"
     r"mannose|galactose|rhamnose|arabinose|xylan",
     "糖类·多糖", "", "name:saccharide"),
    # lipids / fatty acids
    (r"fatty acid|linoleic|linolenic|oleic|palmitic|stearic|lauric|myristic|"
     r"arachidonic|eicosapentaenoic|docosahexaenoic|octanoic|decanoic|capric|"
     r"caprylic|undecanoic|tridecanoic|pentadecanoic|heptadecanoic|"
     r"nonadecanoic|behenic|lignoceric|cerotic|phospholipid|phosphatidyl|"
     r"lecithin|lipopeptide|surfactin|iturin|fengycin|mycolic|"
     r"phytosterol|omega-3|omega-6",
     "脂肪酸·脂类", "", "name:lipid"),
    # amino acids / small peptides
    (r"amino acid|\bpeptide\b|dipeptide|tripeptide|glutathione|"
     r"phenylalanine|tyrosine|tryptophan|proline|glycine|alanine|valine|"
     r"leucine|isoleucine|serine|threonine|cysteine|methionine|lysine|"
     r"arginine|histidine|aspartic acid|glutamic acid|asparagine|glutamine",
     "氨基酸·肽", "", "name:aminoacid"),
    # nucleoside / nucleotide analogues
    (r"nucleosid|nucleosin|ribavirin|acyclovir|valacyclovir|ganciclovir|"
     r"favipiravir|remdesivir|tenofovir|zidovudine|lamivudine|"
     r"cytosine|cytidine|adenosine|guanosine|uridine|thymidine|inosine|"
     r"purine nucleoside|pyrimidine nucleoside",
     "核苷/核酸类似物", "", "name:nucleoside"),
    # antibiotic / microbial secondary metabolites
    (r"\b\w*mycin\b|\b\w*micin\b|validamycin|jinggangmycin|polyoxin|"
     r"kasugamycin|streptomycin|blasticidin|hygromycin|"
     r"antibiotic|bacteriocin|bacitracin|gramicidin|polymyxin|"
     r"penicillin|cephalosporin|\w*cillin\b|abamectin|avermectin|"
     r"ivermectin|milbemycin",
     "抗生素/微生物代谢产物", "", "name:antibiotic"),
]

NAME_RULES = [(re.compile(p, re.I), c, s, r) for p, c, s, r in NAME_RULES_RAW]

# ------------------------------------------------------------ functional kinds
KIND_RULES_RAW: list[tuple[str, str, str, str]] = [
    # literature gene names: species prefix + family + number (NbWRKY40, AtUBP1b ...)
    (r"^(?:At|Nb|Zm|Sl|Gh|St|Os|Ta|Gm|Vv|Pv|Bn|Fv|Cs|Nt|Mt|Lj|Hv|Sb|Bd|Pt|"
     r"Cm|Cl|Ca|Eg|Vr|Va|Si|Sot|Sly|Nben|Nta|Atr|Bje|Scl|Pvy|Tmv|Cgmmv|Rm|"
     r"Amir|Suvh)[A-Za-z][A-Za-z0-9]*\d[A-Za-z0-9]*$|^amir",
     "nucleic", "核酸/基因操作", "kind:gene-prefix"),
    (r"\b(wrky|myb\d*|zfp\d*|bzip|nac\d*|mapk\d*|mpk\d*|bag\d*|hir\d*|atg\d+|"
     r"ubp\d+|rop\d*|tgl\d*|phb\d*|suvr\d*|kyp|ago\d+|dcl\d*|rdr\d*|snf7|"
     r"vps\d+|escrt|eif\d\w*|hsp\d+|sgs3|remorin|co-chaperone|rnase|"
     r"protease|cas12a|cas9|tpr-domain)\b",
     "protein", "蛋白/肽/抗体", "kind:gene-family"),
    (r"\b(bacillus|b\. subtilis|pseudomonas|trichoderma|streptomyces|"
     r"paenibacillus|serratia|lactobacillus|azospirillum|rhizobiu?m|"
     r"mycorrhiz\w*|glomus|burkholderia|pantoea|clonostachys|gliocladium|"
     r"coniothyrium|ampelomyces|pythium oligandrum|saccharomyces|candida|"
     r"beauveria|metarhizium|purpureocillium|fusarium oxysporum|penicillium|"
     r"aspergillus|actinomycet\w*|wolbachia|bacteria|bacterium|fungus|fungi|"
     r"alga|algae|klebsiella|phoma|dyella|ganoderma|amaranthus|alpinia|"
     r"parabacteroides|tichocarpus|eisenia|recilia|phytophthora|botrytis|"
     r"colletotrichum|magnaporthe|sclerotinia|alternaria|bipolaris|"
     r"xanthomonas|erwinia|agrobacterium|clavibacter|ralstonia|spiroplasma|"
     r"phytoplasma|cuscuta|orobanche|striga|bemisia|myzus|aphis)\b"
     r"|\b(sp\.|spp\.|subsp\.|strain|isolate)\b",
     "microbe", "微生物/生防菌", "kind:microbe"),
    (r"\b(protein|peptide|elicitor|antibody|nanobody|enzyme|protease|rnase|"
     r"kinase|phosphatase|synthase|oxidase|reductase|ligase|polymerase|"
     r"chaperone|calmodulin|actin|tubulin|ferredoxin|thioredoxin|peroxidase|"
     r"amylase|cellulase|xylanase|chitinase|glucanase|gtpase|proteasome|"
     r"suppressor|glycoprotein|variable fragment|cathepsin|receptor|"
     r"transcription factor|harpin|flagellin|casein|albumin|lysozyme|lectin|"
     r"antibod\w*|fkbp|concanavalin|hemagglutinin|globulin|melittin|"
     r"lactoferricin|lactoferrampin)\b|(hsp|hsc)\d+",
     "protein", "蛋白/肽/抗体", "kind:protein"),
    (r"\b(rna|dsrna|sirna|mirna|amirna|shrna|gene|genes|cdna|mrna|"
     r"plasmid|oligonucleotide|aptamer|knockdown|silencing|mutant|mutants|"
     r"transgenic|crispr|cas9|construct|knockout|deletion|depletion|variant|"
     r"variants|eif\d\w*|transgene|inhibition|homolog)\b",
     "nucleic", "核酸/基因操作", "kind:nucleic"),
    (r"\b(extract|extracts|essential oil|oils?|supernatant|filtrate|broth|"
     r"biostimulant|nanocomposite|nanoparticle|nano\w*|formulation|emulsion|"
     r"soap|detergent|surfactant|fertilizer|compost|rhizomes?|leaves|roots|"
     r"seeds|fruits?|tissue|plants?|flowers?|stems?|bark|virocid|ppm|"
     r"tween|pvp|hypochlorous)\b|algnp|@",
     "formulation", "提取物/制剂/纳米材料", "kind:formulation"),
    (r"\b(heat stress|cold stress|drought|salt stress|osmotic stress|"
     r"wounding|treatment|inhibitors?|antagonist|agonist|inducer|"
     r"resistance genes|plant resistance|induced resistance|"
     r"systemic resistance|pathway|signaling|infection|feeding|cavitation|"
     r"biochar|carbon dots?|fullerene\w*|nanotube\w*|graphene|gas|"
     r"amendment|polymer|ligand librar\w*|ion pumps?|protection|exogenous|"
     r"bleach|sulphonated|pathogen-derived|hypochlorous|chromium|"
     r"condensates?)\b",
     "noncompound", "非化合物条目", "kind:noncompound"),
]

KIND_RULES = [(re.compile(p, re.I), k, z, r) for p, k, z, r in KIND_RULES_RAW]

# --------------------------------------------------------- structure patterns
FLAVONOID_SUBCLASSES: list[tuple[str, str]] = [
    ("黄酮醇 flavonol", "O=c1c(O)c(-c2ccccc2)oc2ccccc12"),
    ("黄烷醇 flavan-3-ol", "OC1Cc2ccccc2OC1c1ccccc1"),
    ("黄烷酮 flavanone", "O=C1CC(-c2ccccc2)Oc2ccccc12"),
    ("异黄酮 isoflavone", "O=c1c(-c2ccccc2)coc2ccccc12"),
    ("花青素 anthocyanidin", "[o+]1c(-c2ccccc2)cc2ccccc12"),
    ("查尔酮 chalcone", "O=C(/C=C/c1ccccc1)c1ccccc1"),
    ("黄酮 flavone", "O=c1cc(-c2ccccc2)oc2ccccc12"),
]

OTHER_STRUCT_RULES: list[tuple[str, str, str, str]] = [
    ("O=c1ccc2ccccc2o1", "香豆素类", "coumarin", "struct:coumarin"),
    ("O=C1C=CC(=O)c2ccccc12", "醌类", "naphthoquinone", "struct:naphthoquinone"),
    ("O=C1c2ccccc2C(=O)c2ccccc12", "醌类", "anthraquinone", "struct:anthraquinone"),
    ("O=C1C=CC(=O)C=C1", "醌类", "benzoquinone", "struct:benzoquinone"),
    ("c1ccc2cnccc2c1", "生物碱", "isoquinoline", "struct:isoquinoline"),
    ("c1ccc2[nH]ccc2c1", "生物碱", "indole", "struct:indole"),
    ("c1ncnc2[nH]cnc12", "生物碱", "purine", "struct:purine"),
    ("C1CC2CCC(C1)N2", "生物碱", "tropane", "struct:tropane"),
    ("C1CC2CCCN2C2CCCC12", "生物碱", "quinolizidine", "struct:quinolizidine"),
    ("O=C([OX2H])c1ccccc1", "酚类", "酚酸 phenolic acid", "struct:benzoic"),
    ("O=C([OX2H])/C=C/c1ccccc1", "酚类", "羟基肉桂酸 hydroxycinnamic", "struct:cinnamic"),
]

AROM_OH = "[OX2H][c]"
AMINO_ACID = "[NX3][CX4][CX3](=[OX1])[OX2H1]"
LONG_CHAIN_ACID = "[CX3](=[OX1])[OX2H1]"

CLASS_ORDER = [
    "黄酮类", "生物碱", "酚类", "萜类", "醌类", "香豆素类", "木脂素类",
    "糖类·多糖", "脂肪酸·脂类", "氨基酸·肽", "核苷/核酸类似物",
    "抗生素/微生物代谢产物", "其他小分子", "未分类",
]
KIND_ZH = {
    "small_molecule": "化学小分子", "microbe": "微生物/生防菌",
    "protein": "蛋白/肽/抗体", "nucleic": "核酸/基因操作",
    "formulation": "提取物/制剂/纳米材料", "noncompound": "非化合物条目",
    "code": "文献代号", "unclassified": "未分类",
}
# Literature shorthand: "18d", "(r)-9f", "compound 12d", "L11", "CA-P" ...
# Applied only after BOTH name and structure classification failed, so a code
# that actually resolved to a PubChem structure is never demoted.
CODE_RE = re.compile(
    r"^(?:compound|cmpd|compounds?)\b[\w,\s\-]*$"
    r"|^\(?[rRsS]{0,3}(?:,[rRsS]){0,3}\)?-?\d+[a-z]?$"
    r"|^[A-Za-z]{1,4}[-_ ]?\d+[a-z]?$"
    r"|^[A-Za-z]{1,6}\d[A-Za-z0-9]*$"
    r"|^[A-Za-z0-9]{2,12}[-_][A-Za-z0-9]{1,12}$"
    r"|^\d+[-_][A-Za-z]{1,3}$"
    r"|^\d+[A-Za-z]?$",
    re.I,
)
# Common plant-science abbreviations that are real compounds but rarely carry
# a PubChem mapping in this layer.
ABBREV_CHEM = {
    "sa": ("酚类", "水杨酸 salicylic acid"),
    "ja": ("脂肪酸·脂类", "茉莉酸 jasmonic acid"),
    "meja": ("脂肪酸·脂类", "茉莉酸甲酯 methyl jasmonate"),
    "aba": ("萜类", "脱落酸 abscisic acid"),
    "ga3": ("萜类", "赤霉素 GA3"),
    "baba": ("氨基酸·肽", "β-氨基丁酸"),
    "iaa": ("其他小分子", "吲哚乙酸"),
    "bth": ("其他小分子", "苯并噻二唑"),
    "dmso": ("其他小分子", "二甲基亚砜"),
    "2,4-d": ("其他小分子", "2,4-滴"),
    "6-ba": ("其他小分子", "6-苄氨基嘌呤"),
    "eth": ("其他小分子", "乙烯利"),
}


def norm(name: str) -> str:
    return re.sub(r"\s+", " ", name or "").strip()


def kind_of(name: str) -> tuple[str, str, str]:
    for rx, kind, kind_zh, rule in KIND_RULES:
        if rx.search(name):
            return kind, kind_zh, rule
    return "small_molecule", "化学小分子", "kind:default"


def chem_by_name(name: str) -> tuple[str, str, str] | None:
    ab = ABBREV_CHEM.get(name.lower())
    if ab:
        return ab[0], ab[1], "name:abbrev"
    for rx, cls, sub, rule in NAME_RULES:
        if rx.search(name):
            return cls, sub, rule
    return None


def compile_rdkit():
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")

    flav = [(Chem.MolFromSmarts(s), "黄酮类", sub, f"struct:flavonoid/{sub}")
            for sub, s in FLAVONOID_SUBCLASSES]
    other = [(Chem.MolFromSmarts(s), cls, sub, rule)
             for s, cls, sub, rule in OTHER_STRUCT_RULES]
    return Chem, flav + other, Chem.MolFromSmarts(AROM_OH), \
        Chem.MolFromSmarts(AMINO_ACID), Chem.MolFromSmarts(LONG_CHAIN_ACID)


def build() -> dict:
    try:
        Chem, struct_rules, arom_oh, amino, acid = compile_rdkit()
    except Exception as exc:  # pragma: no cover - optional dependency
        print(f"[warn] RDKit unavailable ({exc}); name rules only", file=sys.stderr)
        Chem = struct_rules = arom_oh = amino = acid = None

    comp = json.loads(ANTIVIRALS.read_text(encoding="utf-8"))["compounds"]
    index = json.loads(INDEX.read_text(encoding="utf-8"))["compounds"]
    smiles = {c["name"]: c.get("smiles") for c in index if c.get("smiles")}

    # Structures recovered for existing names (PVDCDB / PubChem overlay).
    overlay_path = ROOT / "data" / "site" / "structure_overlay.json"
    overlay = {}
    if overlay_path.exists():
        overlay = json.loads(overlay_path.read_text(encoding="utf-8")).get("compounds", {})
        for n, rec in overlay.items():
            if rec.get("smiles") and not smiles.get(n):
                smiles[n] = rec["smiles"]

    # PVDCDB plant antiviral compounds imported into the page.
    pvd_path = ROOT / "data" / "site" / "pvdcdb_compounds.json"
    pvd: list[dict] = []
    if pvd_path.exists():
        pvd = json.loads(pvd_path.read_text(encoding="utf-8")).get("compounds", [])
        for rec in pvd:
            n, smi = norm(rec.get("name", "")), rec.get("smiles")
            if n and smi and not smiles.get(n):
                smiles[n] = smi

    # Literature-code resolution (DOI-driven pass; see resolve_litcodes.py).
    lit_path = ROOT / "data" / "site" / "litcode_resolution.json"
    lit_codes: dict[str, dict] = {}
    if lit_path.exists():
        lit_codes = json.loads(lit_path.read_text(encoding="utf-8")).get("codes", {})
        # SI/full-text parsing may resolve additional codes.
        si_path = ROOT / "data" / "site" / "litcode_si_resolution.json"
        if si_path.exists():
            si = json.loads(si_path.read_text(encoding="utf-8")).get("codes", {})
            for code, rec in si.items():
                if rec.get("resolved"):
                    base = lit_codes.setdefault(code, {})
                    base["status"] = "resolved_structure"
                    base["resolved"] = rec["resolved"]
        for code, rec in lit_codes.items():
            if rec.get("status") != "resolved_structure":
                continue
            resolved = rec.get("resolved") or {}
            if resolved.get("smiles") and not smiles.get(code):
                smiles[code] = resolved["smiles"]

    def chem_by_struct(smi: str):
        if Chem is None or not smi:
            return None
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            return None
        for patt, cls, sub, rule in struct_rules:
            if patt is not None and mol.HasSubstructMatch(patt):
                return cls, sub, rule
        if amino is not None and mol.HasSubstructMatch(amino):
            return "氨基酸·肽", "amino acid", "struct:aminoacid"
        if acid is not None and mol.HasSubstructMatch(acid):
            carbons = sum(1 for a in mol.GetAtoms() if a.GetSymbol() == "C")
            if carbons >= 10 and mol.GetRingInfo().NumRings() == 0:
                return "脂肪酸·脂类", "长链脂肪酸", "struct:fattyacid"
        if arom_oh is not None:
            n_oh = len(mol.GetSubstructMatches(arom_oh))
            if n_oh >= 3:
                return "酚类", "多羟基酚 polyphenol", "struct:polyphenol"
            if n_oh >= 1:
                return "酚类", "芳香羟基 phenol", "struct:phenol"
        return "其他小分子", "", "struct:other"

    compounds: dict[str, dict] = {}
    kind_counter: Counter = Counter()
    chem_counter: Counter = Counter()
    basis_counter: Counter = Counter()

    def classify(name: str, force_small: bool = False):
        kind, kind_zh, kind_rule = kind_of(name)
        if force_small and smiles.get(name):
            # Imported records with a structure are chemical entities; never
            # demote them to gene/protein/microbe types on a name keyword.
            kind, kind_zh, kind_rule = "small_molecule", "化学小分子", "import:structure"
        chem_cls = chem_sub = chem_rule = None
        basis = "none"
        if kind == "small_molecule":
            by_struct = chem_by_struct(smiles.get(name, ""))
            by_name = chem_by_name(name)
            # Name evidence wins for classes the substructure rules cannot see
            # (terpenoids / saccharides / lipids / amino acids); otherwise the
            # structure rule decides.
            if by_name and by_name[0] not in ("其他小分子",):
                chem_cls, chem_sub, chem_rule = by_name
                basis = "structure+name" if by_struct and by_struct[0] == chem_cls else "name"
            elif by_struct:
                chem_cls, chem_sub, chem_rule = by_struct
                basis = "structure"
            else:
                chem_cls, chem_sub, chem_rule, basis = "未分类", "", "none", "none"
                if CODE_RE.match(name):
                    kind, kind_zh, kind_rule = "code", "文献代号", "kind:code"
                    chem_cls = chem_sub = chem_rule = None
                    sc = (lit_codes.get(name) or {}).get("scaffold") or {}
                    if sc.get("chem_class"):
                        # Parent-scaffold evidence only: the derivative itself
                        # still has no resolved structure.
                        chem_cls = sc["chem_class"]
                        chem_sub = sc.get("name") or ""
                        chem_rule = "parent:" + (sc.get("name") or "")
                        basis = "parent-scaffold"
        return kind, kind_zh, kind_rule, chem_cls, chem_sub, chem_rule, basis

    def register(name: str, imported: str | None = None) -> bool:
        if not name or name in compounds:
            return False
        kind, kind_zh, kind_rule, chem_cls, chem_sub, chem_rule, basis = classify(name, bool(imported))
        rec = {
            "kind": kind,
            "kind_zh": kind_zh,
            "kind_rule": kind_rule,
            "chem_class": chem_cls,
            "subclass": chem_sub or "",
            "basis": basis,
            "rule": chem_rule or kind_rule,
        }
        if imported:
            rec["imported"] = imported
        lit = lit_codes.get(name) or {}
        if lit.get("status") == "resolved_structure" and smiles.get(name):
            rec["resolved_code"] = True
            rec["resolved_name"] = (lit.get("resolved") or {}).get("name")
        if rec.get("basis") == "parent-scaffold":
            sc = lit.get("scaffold") or {}
            rec["parent_scaffold"] = sc.get("name")
            rec["scaffold_doi"] = sc.get("doi")
        compounds[name] = rec
        kind_counter[kind] += 1
        basis_counter[basis] += 1
        if chem_cls:
            chem_counter[chem_cls] += 1
        return True

    for row in comp:
        register(norm(row.get("name", "")))
    curated_total = len(compounds)

    imported_total = 0
    for rec in pvd:
        if register(norm(rec.get("name", "")), "pvdcdb"):
            imported_total += 1

    total = len(compounds)
    coverage = {
        "total": total,
        "curated_total": curated_total,
        "pvdcdb_imported": imported_total,
        "overlay_structures": sum(1 for n in overlay if smiles.get(n)),
        "with_structure": sum(1 for n in compounds if smiles.get(n)),
        "kind_classified": sum(1 for v in compounds.values() if v["kind"] != "unclassified"),
        "chem_classified": sum(1 for v in compounds.values()
                                if v["kind"] == "small_molecule" and v["chem_class"] != "未分类"),
        "chem_unclassified": sum(1 for v in compounds.values()
                                 if v["kind"] == "small_molecule" and v["chem_class"] == "未分类"),
        "codes_resolved": sum(1 for v in compounds.values() if v.get("resolved_code")),
        "codes_scaffold": sum(1 for v in compounds.values() if v.get("basis") == "parent-scaffold"),
    }
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("RDKit substructure rules (literature-mined SMILES + PVDCDB imports) "
                   "+ curated natural-product name lexicon + functional-type rules; "
                   "browsing aid, not an authoritative taxonomy"),
        "coverage": coverage,
        "stats": {
            "kind": {KIND_ZH.get(k, k): v for k, v in kind_counter.items()},
            "chem_class": {k: chem_counter.get(k, 0) for k in CLASS_ORDER},
            "basis": dict(basis_counter),
        },
        "compounds": compounds,
    }


if __name__ == "__main__":
    doc = build()
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT} · {doc['coverage']}")
