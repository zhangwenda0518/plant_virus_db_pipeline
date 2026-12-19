from pathlib import Path
import csv,io,json,re,zipfile,hashlib,tempfile
from review import D,WEB,PUB,save,study_status
from collect import report
receipt=json.loads((D/'inventory.json').read_bytes())
assert not receipt['mismatches'] and receipt['published_manifest_matches']
md=(PUB/'webserver-study/Release_gate.md').read_text(encoding='utf8')
assert receipt['edition'] in md
rows={}
for name in ['Full','Ref','Ref.nr','Ref.species_rep']:
    values=[list(map(str.strip,s.strip('|').split('|'))) for s in md.splitlines() if s.startswith('| '+name+' |')]
    assert len(values)==2 and len(values[0])==4 and len(values[1])==7
    a,b=values
    rows[name]=[receipt['edition'],name,int(a[1].replace(',','')),int(a[2].replace(',','')),a[3],*b[1:]]
f=io.StringIO();w=csv.writer(f,lineterminator='\n');w.writerow(['candidate','layer','headers','metadata_rows','ordered_id_check','excess_headers','excess_rows','repeated_headers','repeated_rows','blank_ids','interpretation']);w.writerows(rows.values());save(D/'Table1-inventory.csv',f.getvalue())
status=study_status();status['A2']=report();save(D/'study-status.json',status)
files={name:(D/name).read_bytes() for name in ['Proposal.md','Proposal.pdf','Proposal.zh.md','Proposal.zh.pdf','Method-review.zh.md','Figure-legends.md','Table1-inventory.csv','inventory.json','study-status.json','verify_pair.py']}
for f in ['Fig1-evidence','Fig2-paired']:
    for ext in ['.svg','.pdf','.png']:files[f+ext]=(D/(f+ext)).read_bytes()
for ext in ['.csv','.json']:
    n='qa-study-20261218'+ext;files[n]=(WEB/'help'/n).read_bytes()
files['Release_gate.md']=md.encode();files['SHA256SUMS.txt']=''.join(hashlib.sha256(b).hexdigest()+'  '+n+'\n' for n,b in sorted(files.items())).encode()
with tempfile.TemporaryDirectory(dir=D) as work:
    p=Path(work)/'PVDP-NAR-internal-review.zip'
    with zipfile.ZipFile(p,'x',compression=zipfile.ZIP_DEFLATED) as zipout:
        for n,data in files.items():zipout.writestr(n,data)
    with zipfile.ZipFile(p) as check:
        assert check.testzip() is None and len(check.namelist())==20
        assert not any('private' in s.lower() or '/' in s for s in check.namelist())
    p.replace(D/p.name)
print('20 files; paired results',status['A2']['complete_pairs'])
