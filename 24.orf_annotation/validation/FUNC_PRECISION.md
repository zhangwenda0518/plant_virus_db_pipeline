# FUNC_PRECISION — GOLD V2: precision of the transfer cascade

Agents: B (validation). Source population: `analysis/protein_annotation/cds_annot.tsv`,
rows whose `function_source` is one of `consensus_cluster` / `species_sibling` /
`homology` — i.e. calls produced by the transfer cascade, not by a GenBank product.

## Panel

```
population (in_42fam, Chlorovirus/bacterial excluded) : 682
sampled                                                : 50  (seed 20261031)
  by source   : {'consensus_cluster': 47, 'species_sibling': 3}
  by label    : {'locus': 24, 'function': 26}
  excluded before sampling: 655 rows with in_42fam=0 (not plant-virus core)
```

## Verdict rules (applied mechanically, per row)

Independent evidence `S` = Swiss-Prot title (A3), virus-NR stitle (A2), RVDB name
(A5), Pfam/VOG/VFAM domain names, SYN product — excluding same-isolate self-hits
(A2/A5 species == query species at >=99 % identity, which are circular).

1. `correct` — some line in `S` names the same class as the assigned label.
2. `wrong` — some line in `S` names a different specific class, or the assigned
   label is contradicted by the family consensus / domain family, or (for a
   size/number designator) the CDS's own verbatim gives a different number.
3. `uncertain` — no usable line in `S`: only the cluster/sibling string itself,
   or generic hits (`hypothetical protein`, `unknown`, `FAMxxxxxx`).

`label_type` separates a molecular role (`function`) from a positional/size
designator (`locus`: ORF2, P6, 40 kDa, beta V1). Locus labels are still
judged — they must at least identify the right gene in the right genome.

## Result

```
sampled             : 50
correct             : 37  (74.0%)
uncertain           : 10  (20.0%)
wrong               : 3  (6.0%)

strict accuracy            : 74.0%   (correct / all sampled)
precision excluding unsure : 92.5%   (correct / (correct+wrong), n=40)
precision, function labels : 91.7%   (n=24 decided, 26 total)
```

## By transfer source

| source | n | correct | uncertain | wrong |
|---|---|---|---|---|
| consensus_cluster | 47 | 37 | 8 | 2 |
| species_sibling | 3 | 0 | 2 | 1 |

## By evidence basis (what actually carried the call)

| basis | n | correct | uncertain | wrong |
|---|---|---|---|---|
| homolog+domain | 21 | 21 | 0 | 0 |
| domain_fam | 10 | 10 | 0 | 0 |
| none | 4 | 0 | 4 | 0 |
| transfer_only | 4 | 0 | 4 | 0 |
| contradicted | 3 | 0 | 0 | 3 |
| homolog | 3 | 3 | 0 | 0 |
| own_annotation | 2 | 2 | 0 | 0 |
| conflict | 2 | 0 | 2 | 0 |
| pfam | 1 | 1 | 0 | 0 |

## By label type

| label_type | n | correct | uncertain | wrong |
|---|---|---|---|---|
| function | 26 | 22 | 2 | 2 |
| locus | 24 | 15 | 8 | 1 |

## By family

| family | n | correct | uncertain | wrong |
|---|---|---|---|---|
| Caulimoviridae | 9 | 7 | 1 | 1 |
| Geminiviridae | 8 | 7 | 1 | 0 |
| Closteroviridae | 4 | 4 | 0 | 0 |
| Tombusviridae | 4 | 3 | 1 | 0 |
| Amalgaviridae | 2 | 2 | 0 | 0 |
| Rhabdoviridae | 2 | 1 | 1 | 0 |
| Secoviridae | 2 | 2 | 0 | 0 |
| Spinareoviridae | 2 | 1 | 1 | 0 |
| Alphaflexiviridae | 1 | 1 | 0 | 0 |
| Alphasatellitidae | 1 | 0 | 1 | 0 |
| Aspiviridae | 1 | 0 | 0 | 1 |
| Benyviridae | 1 | 1 | 0 | 0 |
| Betaflexiviridae | 1 | 0 | 1 | 0 |
| Bromoviridae | 1 | 1 | 0 | 0 |
| Fimoviridae | 1 | 1 | 0 | 0 |
| Kitaviridae | 1 | 0 | 1 | 0 |
| Konkoviridae | 1 | 0 | 1 | 0 |
| Nanoviridae | 1 | 1 | 0 | 0 |
| Partitiviridae | 1 | 1 | 0 | 0 |
| Phenuiviridae | 1 | 0 | 1 | 0 |
| Potyviridae | 1 | 1 | 0 | 0 |
| Sedoreoviridae | 1 | 1 | 0 | 0 |
| Solemoviridae | 1 | 1 | 0 | 0 |
| Tolecusatellitidae | 1 | 1 | 0 | 0 |
| Virgaviridae | 1 | 0 | 0 | 1 |

## The three wrong calls (verbatim)

* `UTQ50900.1` Miraophiovirus ranunculi (Aspiviridae) — assigned **37 kDa protein**, verbatim `38 kDa unknown protein`
  - why: assigned 37 kDa protein contradicts the CDS own verbatim 38 kDa unknown protein; no evidence line supports 37 kDa; size-only label transferred with no support
* `NP_777316.1` Badnavirus maculakalanchoes (Caulimoviridae) — assigned **virion associated protein**, verbatim `hypothetical protein`
  - why: assigned virion associated protein is contradicted by both the family consensus (ORF2) and the domain family FAM000251:ORF2 (4/7); no evidence line names a virion-associated protein
* `WNV36292.1` Rubber tree latent virus 1 (Virgaviridae) — assigned **movement protein**, verbatim `hypothetical protein`
  - why: assigned movement protein rests on one sibling record and is contradicted by both the family consensus (coat protein) and the domain family VFAM01570:Capsid protein

## Findings that matter for the module

1. **Locus labels dominate.** 24/50 sampled calls are positional/size designators
   (ORF2, P6, 40 kDa, beta V1). They are transferred correctly most of the time but
   they are not functions; a downstream 'annotated' count that includes them
   overstates functional coverage.
2. **Same-isolate self-hits are circular.** Amalgaviridae cases [03]/[04] show A2/A5
   returning the query's own product string at 100 %. They must be excluded from
   evidence sets or every such call looks 'confirmed'.
3. **Label instability within one protein family.** [03] vs [04] are the same
   RdRp+CP fusion annotated `coat protein` and `ORF1p` respectively; [20] gets P26
   while its own domain models say p27; [49] gets ORF5 while the family consensus
   says ORF3. Cluster-majority naming is not stable across a family.
4. **Evidence kind, not confidence label, predicts correctness.** Calls carried by a
   named homolog or a Pfam/VOG domain family were 31/31 correct; calls carried only
   by the cluster string or nothing at all were 0/8 correct and 8 unverifiable.
   The cascade already stores `function_confidence`, but it labels both kinds
   'high' - the confidence field should be derived from the evidence kind.
5. **`species_sibling` is the weakest source and the most confidently labelled.**
   0/3 correct (1 wrong, 2 uncertain) while the cascade assigns it confidence
   'high'. It is used in only 3 of the 50 sampled calls but it produces the single
   worst failure (a movement-protein call contradicted by both the family consensus
   and the capsid domain family).

