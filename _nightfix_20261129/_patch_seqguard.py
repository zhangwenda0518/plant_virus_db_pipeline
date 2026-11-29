# -*- coding: utf-8 -*-
import ast, io
P = '40.virus_profiles/build_omics.py'
src = io.open(P, encoding='utf-8').read()

# 1) module-level helper after log()
OLD1 = 'def log(msg):\n    print(msg, flush=True)\n'
NEW1 = OLD1 + '''

def _seq_ok(s):
    """Reject qualifier-text junk that upstream *_cds.fasta files sometimes contain.

    A real nucleotide/protein sequence is >=90% [ACGTUN-] / [ACDEFGHIKLMNPQRSTVWYX*].
    Lines such as /LOCUS_TAG="TMVGP1" fail this test and must not be published
    as sequence (virology review: TMV CDS table carried qualifier text as nt).
    """
    if not s:
        return True
    probe = s[:400].upper()
    nt = sum(1 for c in probe if c in "ACGTUN-")
    if nt / float(len(probe)) >= 0.90:
        return True
    aa = sum(1 for c in probe if c in "ACDEFGHIKLMNPQRSTVWYX*-")
    return aa / float(len(probe)) >= 0.90
'''
assert OLD1 in src
src = src.replace(OLD1, NEW1, 1)

# 2) apply guard in attach_cds_sequences row loop
OLD2 = ('        row["nt"] = row.get("nt") or nt_by_pid.get(pid) or (from_fasta[i].get("nt") if i < len(from_fasta) else "")\n'
        '        row["aa"] = row.get("aa") or aa_by_pid.get(pid) or (from_fasta[i].get("aa") if i < len(from_fasta) else "")')
NEW2 = ('        row["nt"] = row.get("nt") or nt_by_pid.get(pid) or (from_fasta[i].get("nt") if i < len(from_fasta) else "")\n'
        '        row["aa"] = row.get("aa") or aa_by_pid.get(pid) or (from_fasta[i].get("aa") if i < len(from_fasta) else "")\n'
        '        if not _seq_ok(row.get("nt")):\n'
        '            row["nt"] = ""\n'
        '            row["nt_rejected"] = 1\n'
        '        if not _seq_ok(row.get("aa")):\n'
        '            row["aa"] = ""\n'
        '            row["aa_rejected"] = 1')
assert OLD2 in src
src = src.replace(OLD2, NEW2, 1)

# 3) apply guard to gb-derived rows as well (defensive)
OLD3 = '            "nt": nt,\n            "aa": re.sub(r"\s+", "", qual.get("translation") or ""),'
NEW3 = ('            "nt": nt if _seq_ok(nt) else "",\n'
        '            "aa": re.sub(r"\s+", "", qual.get("translation") or "") if _seq_ok(re.sub(r"\s+", "", qual.get("translation") or "")) else "",')
if OLD3 in src:
    src = src.replace(OLD3, NEW3, 1)

for bad in ('????', 'local(', '_seq_ok(None))'):
    assert bad not in src
io.open(P, 'w', encoding='utf-8', newline='\n').write(src)
ast.parse(io.open(P, encoding='utf-8').read())
print('seq guard patch OK, ast clean')
