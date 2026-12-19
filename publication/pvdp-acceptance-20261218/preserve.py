"""Create two independent local preservation bags. No public uploads or final release.

Only immutable, explicitly named metadata sources. Any newly added file in
the study workspace, especially private coordinator material, is ignored.
"""
import io,sys,zipfile,os,re,tempfile,subprocess,json,argparse
from pathlib import Path
from datetime import datetime,timezone
from verify_archive import AUDIT,LIT,valid_path,digest,verify_files,verify_zip,check,NAMES
from audit_digest import build,INPUTS

HERE=Path(__file__).resolve().parent
READY=HERE.parent/'pvdp-readiness-20261218'
EXTRA=('README.md','Release.zh.md','Operations.zh.md','Fieldwork.zh.md','PVDP-acceptance.zh.pdf',
       'decision.json','audit_digest.py','additional-tests.json','review-matrix.tsv',
       'test-receipt-followup.json','copy-live-followup.json','copy-local-followup.json')
BIBLIO=('Literature-protocol.md','literature.py','verify.py','Table1-bibliography.tsv','literature-check.html',
        'literature-evidence/literature-sample.tsv','literature-evidence/literature-results.tsv','literature-evidence/literature-receipt.json')


def checked(folder,key):
    p=folder/key
    check(valid_path(key) and not p.is_symlink() and p.resolve().is_relative_to(folder.resolve()),'Source path rejected')
    b=p.read_bytes();check(0<len(b)<5000000,'Source size rejected')
    check(not any(x.startswith('private-') for x in p.relative_to(folder).parts),'Private source')
    if p.suffix!='.pdf':
        s=b.decode('utf-8-sig')
        check(not re.search(r'(?i)([A-Z]:[\\/](Users|Windows|desktop)[\\/]|-----BEGIN [A-Z ]*PRIVATE KEY|pvdb_ak_[a-z0-9]{8,}|\b(?:pvdb_sso|pvdb_guest)=[^\s;,]+|/returns/[^\s]+\.json|(?:Bearer|Basic)\s+[a-zA-Z0-9_.=-]{12,}|https?://[^/\s]{1,120}@)',s),'Unapproved sensitive material')
    return b


def checksums(files):
    return ''.join(digest(files[k])+'  '+k+'\n' for k in sorted(files)).encode()


def serialize(stem,payload,day):
    check(stem in (AUDIT,LIT) and payload and all(valid_path(k) for k in payload),'Bad bag spec')
    docs={'data/'+k:blob for k,blob in payload.items()}
    info='Bagging-Date: '+day+'\nExternal-Identifier: '+stem+'\nBag-Software-Agent: PVDP local preservation review\nPayload-Oxum: '+str(sum(len(b) for b in docs.values()))+'.'+str(len(docs))+'\n'
    tags={'bagit.txt':b'BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n','bag-info.txt':info.encode(),
          'manifest-sha256.txt':checksums(docs)}
    tags['tagmanifest-sha256.txt']=checksums(tags)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9,strict_timestamps=True) as z:
        for name,raw in sorted({**docs,**tags}.items()):
            item=zipfile.ZipInfo(stem+'/'+name,date_time=(2026,12,18,0,0,0));item.create_system=3;item.external_attr=0o100644<<16
            z.writestr(item,raw,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    binary=buf.getvalue();verify_zip(binary,stem,payload);return binary


def capture():
    proof=build();check(proof==json.loads(checked(HERE,'decision.json')),'Decision not frozen or changed')
    audit={name:checked(HERE,name) for name in (*EXTRA,*(i+'.json' for i in INPUTS))}
    tests=json.loads(audit['additional-tests.json'])
    check(tests['regression_second_receipt_sha256']==digest(audit['test-receipt-followup.json']),'Test rerun drift')
    check(tests['selected_total']==tests['regression_total']+sum(r['passed'] for r in tests['cases']),'Regression count mismatch')
    check(all(line.split('\t')[4] in audit for line in audit['review-matrix.tsv'].decode('utf-8').splitlines()[1:]),'Missing matrix evidence')
    check(all(digest(audit[k])==v for k,v in proof['source_sha256'].items()),'Evidence changed while packaging')
    literature={name:checked(READY,name) for name in BIBLIO}
    check(digest(literature['literature-check.html'])==proof['reader']['sha256'],'Production HTML drift')
    check(digest(literature['literature-evidence/literature-results.tsv'])==proof['reader']['export_sha256'],'TSV drift')
    literature['README.zh.md']=checked(HERE,'Bibliography.zh.md')
    literature['transport.json']=audit['reader-transport.json']
    receipt=json.loads(audit['browser-public-and-display.json'])
    clean={'scope':'Public bibliographic reader only, user simulation. No user records.','start_utc':receipt['start_utc'],
           'end_utc':receipt['end_utc'],'observations':[{k:r[k] for k in ('browser','version','width','reader')} for r in receipt['results']]}
    literature['reader-controls.json']=(json.dumps(clean,indent=2)+'\n').encode()
    return {AUDIT:audit,LIT:literature}


def offline_replay(blob,stem,allow):
    # Read back only approved members into an isolated scratch folder. No download or service calls.
    verify_zip(blob,stem,allow)
    with tempfile.TemporaryDirectory(prefix='pvdp-fixity-') as tmp:
        root=Path(tmp)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for name in allow:
                p=root/name;p.parent.mkdir(exist_ok=True,parents=True)
                with p.open('xb') as out:out.write(z.read(stem+'/data/'+name))
        app='audit_digest.py' if stem==AUDIT else 'verify.py'
        run=subprocess.run([sys.executable,'-E','-s','-B',app],cwd=root,capture_output=True,timeout=30)
        check(not run.returncode,'Replay failed: '+stem)
        line=run.stdout.decode('utf-8').splitlines()[0]
        check(('18 records' if stem==AUDIT else '200 records') in line,'Wrong denominator')
        print(line)


def prepare(dest):
    check(dest.resolve().parent==HERE and not dest.exists() and not dest.is_symlink(),'Choose a new output directory inside this review')
    groups=capture();day=datetime.now(timezone.utc).date().isoformat();bundles={}
    for stem,files in groups.items():
        bundle=serialize(stem,files,day)
        check(bundle==serialize(stem,files,day),'Non-repeatable serialization')
        offline_replay(bundle,stem,files);bundles[stem+'.zip']=bundle
    bundles['verify_archive.py']=checked(HERE,'verify_archive.py')
    check(set(bundles)==NAMES,'Unexpected bundle set')
    bundles['SHA256SUMS.txt']=checksums(bundles)
    with tempfile.TemporaryDirectory(prefix='fixity-',dir=HERE) as tmp:
        stage=Path(tmp)/'ready';stage.mkdir()
        for name,raw in bundles.items():
            with (stage/name).open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        results=verify_files(stage)
        check(not dest.exists() and not dest.is_symlink(),'Concurrent write')
        stage.rename(dest)
    check(verify_files(dest)==results,'Post-write mismatch')
    print('Local preservation only:',results)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    prepare(p.parse_args().out)
