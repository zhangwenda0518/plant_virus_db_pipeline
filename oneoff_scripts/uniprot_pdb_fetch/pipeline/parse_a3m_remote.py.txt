# -*- coding: utf-8 -*-
entries = []
cur = None
with open('/root/pv/msa_out/msa_uniref90_db.a3m') as f:
    for line in f:
        line = line.rstrip('\n')
        if line.startswith('>'):
            if cur is not None:
                entries.append(cur)
            cur = (line[1:], 0)
        elif cur is not None:
            cur = (cur[0], cur[1] + len(line))
    if cur is not None:
        entries.append(cur)
print('total entries:', len(entries))
empties = [(i, h) for i, (h, s) in enumerate(entries) if s == 0]
print('empty entries:', len(empties))
print('first 6:', [(h[:50], s) for h, s in entries[:6]])
print('empty sample:', empties[:4])
