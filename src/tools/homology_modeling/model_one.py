#!/usr/bin/env python3
"""在任务目录内运行: 需 seq.fa(>m{idx}) + template.pdb。输出 model.pdb / dope.txt"""
import sys, os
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
dope = f"{a.outputs[0]['DOPE score']:.1f}"
open("dope.txt", "w").write(dope + "\n")
print("OK dope=" + dope)
