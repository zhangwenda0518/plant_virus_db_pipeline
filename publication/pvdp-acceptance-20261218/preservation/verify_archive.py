"""Verify PVDP review ZIP fixity without extracting or executing its contents.

From the distribution folder run: python -B verify_archive.py
Checks the external manifest and the two BagIt-style bundles. A local digest
cannot authenticate the author, establish rights, mint a DOI or approve release.
"""
import hashlib,io,re,stat,zipfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
AUDIT='PVDP-acceptance-2026.12.18'
LIT='PVDP-bibliography-preservation-2026.12.18'
NAMES={AUDIT+'.zip',LIT+'.zip','verify_archive.py'}
LIMIT=15*1024*1024


def check(ok,message):
    if not ok:raise ValueError(message)


def digest(raw):return hashlib.sha256(raw).hexdigest()


def valid_path(s):
    return (re.fullmatch(r'[A-Za-z0-9_.\-/]+',s) is not None and
            all(part and part not in ('.','..') and not part.endswith('.') for part in s.split('/')))


def sums(raw):
    lines=raw.decode('utf-8').splitlines();out={}
    for line in lines:
        h,sep,path=line.partition('  ')
        check(sep and valid_path(path) and re.fullmatch('[a-f0-9]{64}',h),'Bad checksum row')
        check(path not in out,'Duplicate checksum row');out[path]=h
    check(out,'Empty checksum file');return out


def verify_zip(raw,stem,expected=None):
    check(stem in (AUDIT,LIT) and len(raw)<=LIMIT,'Unexpected bag')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist();names=[i.filename for i in members]
        check(0<len(names)<=100 and len(set(p.casefold() for p in names))==len(names),'Duplicate or oversized index')
        check(all(valid_path(p) and p.startswith(stem+'/') for p in names),'Unexpected file path')
        check(all(not stat.S_ISLNK(i.external_attr>>16) and not (i.flag_bits & 1) for i in members),'Links and encrypted entries are not supported')
        check(sum(i.file_size for i in members)<=LIMIT,'Exceeded unpacked limit')
        files={p[len(stem)+1:]:z.read(p) for p in names}
    check(files.get('bagit.txt')==b'BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n','Invalid declaration')
    check(files.keys()>={'manifest-sha256.txt','tagmanifest-sha256.txt','bag-info.txt'},'Missing bag metadata')
    payload=sums(files['manifest-sha256.txt']);tags=sums(files['tagmanifest-sha256.txt'])
    check(all(k.startswith('data/') for k in payload),'Invalid data roots')
    check(set(tags)=={'manifest-sha256.txt','bag-info.txt','bagit.txt'},'Wrong tag inventory')
    check(set(files)==set(payload)|set(tags)|{'tagmanifest-sha256.txt'},'Inventory is not exhaustive')
    for key,h in {**tags,**payload}.items():check(digest(files[key])==h,'Payload or tag mismatch')
    total=sum(len(files[p]) for p in payload);info=files['bag-info.txt'].decode('utf-8').splitlines()
    check([k for k in info if k.startswith('Payload-Oxum:')]==['Payload-Oxum: '+str(total)+'.'+str(len(payload))],'Payload size mismatch')
    check('External-Identifier: '+stem in info,'Bag identification mismatch')
    if expected is not None:check({k[5:]:files[k] for k in payload}==expected,'Content differs from frozen selection')
    return len(payload),total


def verify_files(base=HERE):
    expected=sums((base/'SHA256SUMS.txt').read_bytes());check(set(expected)==NAMES,'Unexpected distribution manifest')
    results={}
    for name in sorted(NAMES):
        file=base/name
        check(not file.is_symlink() and file.stat().st_size<=LIMIT,'Unexpected file')
        data=file.read_bytes();check(digest(data)==expected[name],'Distribution hash mismatch: '+name)
        if name.endswith('.zip'):results[name]=verify_zip(data,file.stem)
    return results


if __name__=='__main__':
    for name,(count,volume) in verify_files().items():print(name,':',count,'payload files;',volume,'bytes; checks passed')
    print('Fixity only. Not a research release, a DOI deposit, or an authorization to redistribute.')
