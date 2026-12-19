"""Preflight existing research forms without distributing, modifying or scoring them."""
from pathlib import Path
import csv,hashlib,io,json,sys,zipfile
HERE=Path(__file__).resolve().parent
STUDY=HERE.parent/'webserver-study'
EVAL=HERE.parent/'webserver-evaluation'
sys.path.insert(0,str(STUDY))
from study import save,analyse

def verify(folder):
    key=json.loads((folder/'private/key.json').read_bytes())
    assigned=set(key['codes'])
    pages={p.stem for p in (folder/'participants').glob('*.html')}
    if pages!=assigned or len(assigned)!=28:raise ValueError('Allocation and saved forms differ')
    for token in pages:
        s=(folder/'participants'/f'{token}.html').read_text(encoding='utf8')
        if key['study'] not in s or token not in s:raise ValueError('Wrong participant packet')
    reviews=key['reviews']
    if set(reviews)!={'R1','R2'}:raise ValueError('Two independent primary reviewers required')
    pairs=[]
    for r,cases in reviews.items():
        text=(folder/f'Expert-{r}.html').read_text(encoding='utf8')
        if key['study'] not in text or len(cases)!=150 or sum(side for _,side in cases.values())!=75:
            raise ValueError('Review packet or allocation error')
        pairs.append({k for k,_ in cases.values()})
    if pairs[0]!=pairs[1] or len(pairs[0])!=150:raise ValueError('Question mismatch')
    return analyse(folder,monitor=True)

def main():
    result={f:verify(STUDY/f) for f in ('private-pilot','private-pilot-v2')}
    files={f:(EVAL/f).read_bytes() for f in ('Reader_tasks.md','Reader_blank.tsv')}
    out=HERE/'A1-reader-only.zip'
    if not out.exists():
        with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED) as z:
            for f,data in files.items():z.writestr(f,data)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or sorted(z.namelist())!=sorted(files) or any(z.read(f)!=data for f,data in files.items()):
            raise ValueError('Frozen packet changed; issue a new reader edition')
    private=HERE/'private-study';private.mkdir(exist_ok=True)
    for name,columns in [('distribution',['study_version','role','coded_slot','issued_date','returned_date','state','deviation_category']),
                         ('reader_sessions',['block','role','date','task_sha256','independent','model_and_version','access_conditions','status'])]:
        path=private/(name+'.tsv')
        if not path.exists():
            with path.open('x',encoding='utf8',newline='') as f:csv.writer(f,delimiter='\t',lineterminator='\n').writerow(columns)
    (EVAL/'private-reader-returns').mkdir(exist_ok=True)
    save(HERE/'study_status.json',json.dumps(dict(pilot_preflight=result,
        reader_task_sha256=hashlib.sha256(files['Reader_tasks.md']).hexdigest(),
        packet_files=sorted(files)),indent=2))
    print('Verified both original batches and the reader-only archive. No invitations sent.')
if __name__=='__main__':main()
