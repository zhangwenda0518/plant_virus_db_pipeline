// Antiviral compound classification (shared by gene_browser.html #avc and index.html dashboard)
// keyword rules, first match wins; 2026-10-29
var AVC_CATS=[
  ['RNAi / genetic','#8e44ad',/\b(rnai|dsrna|sirna|ami?rna|mirna|hp[- ]?rna|hprna|hairpin|antisense|silenc|vigs|crispr|cas9|cas12|grna|rna interference|rna[- ]?mediated|double[- ]stranded rna|satellite rna|alsv|trv\b|vectors?\b|pathogen[- ]derived|tasir|mir\d)/i],
  ['Nanomaterial','#16a085',/(nanoparticle|nano[- ]|nanocomposite|nanoemulsion|nanoformulation|nanotube|carbon dots|quantum dots|graphene|fullerene|argovit|bioclay|nanogel|nanobionic|ag-nps|agnps|\bnps\b)/i],
  ['Biocontrol microbe','#27ae60',/(bacillus|trichoderma|pseudomonas|streptomyces|beauveria|metarhizium|purpureocillium|mycorrhiza|azospirillum|serratia|enterobacter|burkholderia|paenibacillus|micrococcus|pseudozyma|mycovirus|hypovirus|bacteriophag|\bphage\b|penicillium|endophyt|rhizobact|agrobacterium|chryseobacterium|achromobacter|acinetobacter|brucella|aspergillus\s+(niger|oryzae|flavus)|fungal\b|fungus\b|bacteria\b|bacterium\b|strain\b)/i],
  ['Polysaccharide elicitor','#d35400',/(chitosan|oligosacchar|polysaccharide|alginate|\bcos\b|glucan|pectin|cellulose|aminooligosaccharin|peptidoglycan|lipopolysaccharide|lentinan)/i],
  ['Hormone / signaling','#2980b9',/(salicylic|jasmonic|jasmonate|abscisic|\baba\b|\bacc\b|\bsa\b|auxin|brassinosteroid|brassinolide|ethylene|melatonin|gibberell|cytokinin|benzylaminopurine|nitric oxide|strigolactone|karrikin|prohexadione|polyamine|phosphatid)/i],
  ['Antiviral protein / peptide','#c0392b',/(protein|peptide|melittin|pokeweed|lectin|ribosome[- ]inactivating|\brip\b|trichosanthin|momorcharin|binase|bougainvillea|celosia|phytolacca|dianthin|saporin|defensin|elicitin|antibod|lipopeptide|lactoferrin|protease|\bpap\b|\birip\b|map30|rmap30|luffin|poly-l-lysine|\be-pl\b)/i],
  ['Plant extract / natural product','#6d4c41',/(extract|essential oil|\boil\b|eugenol|thymol|carvacrol|menthol|limonene|quercetin|flavon|apigenin|luteolin|kaempferol|baicalin|berberine|andrographolide|azadirachtin|camptothecin|celastrol|gossypol|tylophorine|cryptopleurine|antofine|asiatic|catechin|anthocyanin|arbutin|alkaloid|saponin|tannin|glycoside|steroid|terpen|cucurbitacin|capsidiol|camalexin|phytoalexin|ailanthone|atropine|curcumin|resveratrol|genistein|daidzein|chalcone|aurone|coumarin|xanthone|anthraquinone|quinone|plumbagin|artemisin|betulinic|agathisflavone|biorobin|betulin|rotenone|deguelin|lycorine|sanguinarine|chelerythrine|squalene|tagitinin|thiamine|glutathione|hydrosol|ramniphenol|agitinin|zerumbet|alpinia|kumatake|\bpacs\b)/i],
  ['Synthetic chemical / pesticide','#e67e22',/(ribavirin|pyrazofurin|dhpa|moroxydine|ningnanmycin|dufulin|acibenzolar|benzothiadiazole|\bbth\b|tiadinil|probenazole|imidacloprid|acetamiprid|thiamethoxam|abamectin|afidopyropen|flupyradifurone|spinosad|carbendazim|thiophanate|mancozeb|dichlorvos|omethoate|dimethoate|carboxin|metalaxyl|pyraclostrobin|difenoconazole|traniliprole|actinomycin|anisomycin|brefeldin|cycloheximide|puromycin|mg132|azd|3-methyladenine|3-ma\b|5-fluorouracil|acridine|ethidium|guanidine|hydroxyurea|bleach|virkon|virocid|clorox|ethanol|acetone|chloroform|formaldehyde|formalin|sodium azide|edta|cadmium|\bboron\b|\bsilicon\b|sulfur|sulfate|chloride|peroxide|scavenger|paraquat|atrazine|glyphosate|2,4-d\b|compounds?\s|derivative|synthe|chlorinated|brominated|acylhydrazone|schiff|quinazolinone|naphthalene|dithioacetal|sulfane|braco|antimycin|tunicamycin|rapamycin|molnupiravir)/i],
  ['Gene / protein target','#2c3e50',/(\bago\d|\bago\b|\bdcl\d|\brdr\b|\bhen1\b|\bsgs3\b|\bdrb\b|\beif\d|eif4|eukaryotic translation|initiation factor|actin|microfilament|tubulin|myosin|hsp70|heat shock|proteasome|\batg|autophagy|snrk1|\bsrk\b|kinase|ubiquitin|importin|exportin|endosom|vesicle|vacuol|exocyst|calreticulin|\bbip\b|catalase|peroxidase|superoxide dismutase|nadph oxidase|respiratory burst|elongation factor|ribosomal|adenosine kinase|guanylate|polymerase|helicase|cathepsin|caspase|histone|\bgene\b|knockdown|depletion|mutant|suppress|resistance|coat protein|movement protein|replicase|\bvpg\b|hcpro|xrn1|coilin|\bp19\b|\bcp\b|host factor|cellular ion|sod[- ]?1)/i],
  ['Inhibitor / antagonist','#5d6d7e',/\b(inhibitors?|antagonists?|blockers?|suppressants?)\b/i],
  ['Other chemical','#a04000',/(\bacid\b|esters?\b|ketone|norketone|\boxide\b|hydroxide|\bsalt\b|\bsodium\b|\bpotassium\b|\bmethyl\b|\bethyl\b|\bphenyl\b|amino\b|hydroxy\b|methoxy\b|\bdimer\b|\boligomer\b|\bpolymer\b|analogue|analog\b|\bisomer\b|\bhydrate\b|\bsolution\b|\bpowder\b|\bion\b|\bcomplex\b)/i]
];
function avcCatOf(name){
  var n=(name||'').toLowerCase();
  for(var i=0;i<AVC_CATS.length;i++){if(AVC_CATS[i][2].test(n))return AVC_CATS[i][0];}
  // gene-like identifiers: NbAGO5 / GmKR3 / OsXRN4 (camel species prefix), SRC7 / CAT1 / NBR1 (ALLCAPS+digits)
  if((/^(Nb|Gm|Os|At|Sl|St|Zm|Pv|Cm|Tu|Vp|Ha|Ca|Cs|Me|Si|Cl|Pi|Ad|Br|Cr|Fa|Ga|Ip|Le|Lu|Md|Nt|Pp|Ps|Pt|Rc|So|Ta|Th|Vi|Tm)[A-Za-z]/.test(name) || /^[A-Z]{2,5}-?\d/.test(name)) && name.length<=14)return 'Gene / protein target';
  // coded / unnamed compounds: short alphanumeric codes with a digit (C14, Y8, 4p, 5c-2, 6a-6c, F27, 501990 …)
  if(name.length<=12 && /\d/.test(name) && /^[a-z0-9-]+$/.test(n))return 'Code / unnamed';
  return 'Other';
}
function avcCatColor(cat){
  for(var i=0;i<AVC_CATS.length;i++)if(AVC_CATS[i][0]===cat)return AVC_CATS[i][1];
  if(cat==='Code / unnamed')return '#b2babb';
  return '#95a5a6';
}
// compat wrapper used by gene_browser.html (caches result on the object)
function avcCat(c){
  if(c._cat)return c._cat;
  c._cat=avcCatOf(c.name);
  return c._cat;
}
