#!/usr/bin/env python3
"""Homology modeling subprocess: template cif -> single-chain template.pdb -> MODELLER -> model.pdb.

Called by docking-api:
    /opt/miniconda3/envs/modeller/bin/python homology_model.py <workdir> <entity_no>
Working dir must already contain template.cif + seq.fa. gemmi ships in the modeller env.
Experiences inherited from src/tools/homology_modeling:
    - FASTA needs explicit alignment_format="FASTA" (default PIR parse fails with read_al_373E)
    - use short codes seq/template only
"""
import os
import sys

WD = sys.argv[1]
ENTITY = sys.argv[2] if len(sys.argv) > 2 else None
os.chdir(WD)

# ---- 1. template cif -> single-chain template.pdb (gemmi) ----
STD = {'ALA', 'ARG', 'ASN', 'ASP', 'CYS', 'GLN', 'GLU', 'GLY', 'HIS', 'ILE',
       'LEU', 'LYS', 'MET', 'PHE', 'PRO', 'SER', 'THR', 'TRP', 'TYR', 'VAL'}

import gemmi

doc = gemmi.cif.read('template.cif')
block = doc.sole_block()

# map the search-hit entity number to an auth chain id via _pdbx_poly_seq_scheme
auth = None
tab = block.find('_pdbx_poly_seq_scheme.', ['entity_id', 'pdb_strand_id'])
for row in tab:
    if row.str(0) == ENTITY:
        auth = row.str(1)
        break
if not auth:
    tab = block.find('_pdbx_poly_seq_scheme.', ['entity_id', 'pdb_strand_id', 'mon_id'])
    for row in tab:
        if row.str(2) in STD:
            auth = row.str(1)
            break

st = gemmi.make_structure_from_block(block)
st.setup_entities()
st.remove_alternative_conformations()
st.remove_hydrogens()
st.remove_ligands_and_waters()
st.remove_empty_chains()

lines = []
for ln in st.make_pdb_string().splitlines(keepends=True):
    tag = ln[:6].strip()
    if tag == 'ATOM' and (auth is None or ln[21] == auth) and ln[17:20].strip().upper() in STD:
        lines.append(ln)
    elif tag in ('TER', 'END'):
        lines.append(ln)
if not any(ln.startswith('ATOM') for ln in lines):
    raise SystemExit('template prep failed: no protein atoms for chain %s' % (auth or '?'))

open('template.pdb', 'w').write(''.join(ln if ln.endswith('\n') else ln + '\n' for ln in lines))
open('template.info', 'w').write('%s\n' % (auth or 'A'))

# ---- 2. MODELLER align2d + automodel ----
from modeller import *
from modeller.automodel import *

log.verbose()
env = environ()
env.io.atom_files_directory = ["."]
aln = alignment(env)
mdl = model(env, file="template")
aln.append_model(mdl, align_codes="template")
aln.append(file="seq.fa", align_codes="seq", alignment_format="FASTA")
aln.align2d(max_gap_length=60)
aln.write("seq.ali", alignment_format="PIR")

a = automodel(env, alnfile="seq.ali", knowns="template", sequence="seq",
              assess_methods=(assess.DOPE,))
a.starting_model = a.ending_model = 1
a.make()

out = a.outputs[0]["name"]
os.replace(out, "model.pdb")
dope = float(a.outputs[0]["DOPE score"])
open("dope.txt", "w").write("%.1f\n" % dope)
print("OK dope=%.1f" % dope)


