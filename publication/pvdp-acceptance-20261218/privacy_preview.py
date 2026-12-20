"""Read-only privacy change rehearsal. Python 3.10+. No service import or file writes.

Only for the previously inventoried files of the reviewed project. The operator
prepares a private in-memory plan using a local baseline; it contains proposed
text, so it is neither a report nor a distribution artifact. inspect_plan() emits
only checks and digests. It never writes or loads the proposed modules.
"""
from pathlib import Path
from datetime import datetime, timezone
import ast
import difflib
import hashlib
import json

NEW='src/web/tools/vgv_jobs/job_privacy.py'
PY=(NEW,'src/web/tools/vgv_jobs/store.py','src/web/tools/vgv_jobs/app.py','src/web/tools/vgv_jobs/account.py',
    'src/web/tools/vgv_jobs/admin.py','src/web/tools/vgv_jobs/task_center.py','src/web/tools/pvdb_sso.py',
    'src/web/tools/pvdb_jobs.py','src/web/tools/analyze_jobs/app.py','src/web/tools/evolution_example_archive.py')
# Changed lines of the reviewed HTML only. Exclude concurrent nav, SEO and workbench edits.
COPY={'src/web/site/analyze/index.html':{49},'src/web/site/tools/evolution/index.html':{185,306},
      'src/web/site/tools/evolution/app/index.html':{949,985},'src/web/site/terms.html':{67},
      'src/web/site/privacy.html':{47,49,55,68,71,75,78}}
FILES=(*PY,*COPY)
CHECKS={'src/web/tools/vgv_jobs/app.py':['submit'],'src/web/tools/vgv_jobs/store.py':['insert_job'],
        'src/web/tools/analyze_jobs/app.py':['_register_job'],'src/web/tools/vgv_jobs/task_center.py':['_can_view_job'],
        'src/web/tools/pvdb_sso.py':['set_guest_cookie','set_sso_cookie','matches_private_task']}


def digest(b):return hashlib.sha256(b).hexdigest()

def split(blob):
    return blob.decode('utf-8').replace('\r\n','\n').splitlines(keepends=True)

def ids(strings):return [digest(line.encode('utf-8')) for line in strings]

def delta(base,proposal,allowed=None):
    a,b=split(base),split(proposal)
    ops=[];omit=0
    for tag,left,right,i,j in difflib.SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if tag=='equal':continue
        if allowed is not None and i+1 not in allowed:
            omit+=1;continue
        ops.append([left,right,b[i:j]])
    if allowed is not None and len(ops)!=len(allowed):raise ValueError('Re-review copy edit ranges')
    return {'base':ids(a),'ops':ops,'outside_scope':omit}


def defs(path,blob):
    tree=ast.parse(blob.decode('utf-8-sig'))
    compile(tree,'<syntax check>','exec',dont_inherit=True)
    out={}
    for key in CHECKS.get(path,()):
        fn,=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==key]
        out[key]=digest('\n'.join(blob.decode('utf-8-sig').splitlines()[fn.lineno-1:fn.end_lineno]).encode())
    return out


def prepare(baseline,workspace,inventory):
    entries={r['path']:r for r in inventory['rows']}
    plan={}
    for path in FILES:
        row=entries[path];raw=(workspace/path).read_bytes()
        if digest(raw)!=row['local']['sha256']:raise ValueError('Local input moved: '+path)
        if not row['deployed']['exists'] and path!=NEW:raise ValueError('Unexpected missing file')
        old=b'' if path==NEW else (baseline/path).read_bytes()
        plan[path]={**delta(old,raw,COPY.get(path)), 'initial':row['deployed'].get('sha256'),
            'reference':digest(old) if path!=NEW else None,'local':digest(raw),
            'reviewed':defs(path,raw) if path in PY else {}}
    return plan


def overlap(a,b):
    i,j,_=a;x,y,_=b
    if i==j or x==y:return i<=y and x<=j
    return max(i,x)<min(j,y)


def reduced_identity_plan(initial, baseline, workspace):
    """Keep the repository's older function set in this rehearsal only.

    The production repository lacks two unrelated definitions relative to our
    edit base. Do not restore them. Require the reduced pre-edit file to match
    that exact file before locating the new, independent top-level predicate.
    The shared deployment copy must be checked separately without this reduction.
    """
    path='src/web/tools/pvdb_sso.py'
    def reduced(blob):
        units=split(blob);nodes={n.name:n for n in ast.parse(blob).body if isinstance(n,ast.FunctionDef)}
        # Each removed definition is preceded by two empty lines. Preserve the
        # blank lines of the adjacent definitions and the trailing line ending.
        for name in ('owner_dir_name','can_access_job'):
            fn=nodes[name];i=fn.lineno-3
            if fn.decorator_list or i<0 or any(s.strip() for s in units[i:i+2]):raise ValueError('Unexpected adjacent text')
            del units[i:fn.end_lineno]
        return ''.join(units).encode()
    original=(baseline/path).read_bytes();updated=(workspace/path).read_bytes()
    a,b=reduced(original),reduced(updated)
    if digest(a)!=initial['initial']:a=a.replace(b'\n',b'\r\n')
    if digest(a)!=initial['initial']:raise ValueError('Different identity baseline')
    if defs(path,b)!=initial['reviewed'] or digest(updated)!=initial['local']:raise ValueError('Changed identity policy')
    return {**initial,**delta(a,b),'reference':digest(a)}


def shared_preview(plan,inventory,project):
    """Check the two additional documented deployed files; do not resolve imports."""
    rows=[]
    for name in ('pvdb_sso.py','pvdb_jobs.py'):
        record,=[r for r in inventory['rows'] if r['scope']=='deployment' and r['name']==name]
        f=project.resolve().parent/name
        if f.is_symlink() or not f.is_file():raise ValueError('Unverified shared copy')
        raw=f.read_bytes();before=digest(raw);entry=plan['src/web/tools/'+name]
        row={'name':name,'source_sha256':before};rows.append(row)
        if before!=record['sha256']:
            row['state']='SOURCE_MOVED';continue
        after,info=rehearse(entry,raw);row.update(info)
        if after is not None:
            results=defs('src/web/tools/'+name,after)
            row.update(syntax_ok=True,verified_functions=len(results),functions_match=results==entry['reviewed'])
            if not row['functions_match']:row['state']='REVIEW_FUNCTION'
        if digest(f.read_bytes())!=before:row['state']='SOURCE_MOVED'
    return rows


def rehearse(plan,raw):
    # Line identity only: no deployed text is returned by the caller. Adjacent
    # insertions fail closed rather than guess a merge order.
    a=plan['base'];current=split(raw);c=ids(current)
    remote=[[i,j,c[k:l]] for tag,i,j,k,l in difflib.SequenceMatcher(None,a,c,autojunk=False).get_opcodes() if tag!='equal']
    changes=[];collisions=already=0
    for i,j,lines in plan['ops']:
        key=[i,j,ids(lines)]
        if key in remote:
            already+=1;continue
        if any(overlap(key,other) for other in remote):
            collisions+=1;continue
        shift=sum(len(addition)-(right-left) for left,right,addition in remote if right<=i)
        x,y=i+shift,j+shift
        if x<0 or y>len(c) or c[x:y]!=a[i:j]:
            collisions+=1;continue
        changes.append((x,y,lines))
    info=dict(local_hunks=len(plan['ops']),parallel_hunks=len(remote),identical_hunks=already,
              ambiguous_hunks=collisions,excluded_hunks=plan['outside_scope'])
    if collisions:return None,dict(info,state='REVIEW')
    eol='\r\n' if b'\r\n' in raw else '\n'
    def encode(lines):return ''.join(lines).replace('\n',eol).encode()
    if encode(current)!=raw:return None,dict(info,state='MIXED_EOL')
    after=list(current);inverse=[]
    for x,y,lines in reversed(changes):
        inverse.append((x,x+len(lines),after[x:y]));after[x:y]=lines
    result=encode(after)
    for x,y,saved in reversed(inverse):after[x:y]=saved
    if encode(after)!=raw:raise ValueError('In-memory reversal failed')
    return result,dict(info,state='NO_CHANGE' if result==raw else 'PREVIEW_ONLY',
                       rollback_bytes_verified=True,preview_sha256=digest(result))


def inspect_plan(plan,folder):
    if set(plan)!=set(FILES):raise ValueError('Wrong scope')
    rows=[];folder=folder.resolve()
    for path in FILES:
        f=folder/path;change=plan[path]
        if f.is_symlink() or not f.resolve().is_relative_to(folder):raise ValueError('Unexpected path')
        present=f.is_file();raw=f.read_bytes() if present else b''
        before=digest(raw) if present else None
        row=dict(path=path,source_sha256=before,base_sha256=change['reference'],local_sha256=change['local'])
        rows.append(row)
        if before!=change['initial'] or (not present and (path!=NEW or f.exists())):
            row['state']='SOURCE_MOVED';continue
        result,info=rehearse(change,raw);row.update(info)
        if result is not None and path in PY:
            try:observed=defs(path,result)
            except (SyntaxError,ValueError,TypeError):row['state']='REVIEW_SYNTAX';continue
            row.update(syntax_ok=True,verified_functions=len(observed),functions_match=(observed==change['reviewed']))
            if observed!=change['reviewed']:row['state']='REVIEW_FUNCTION'
        if path==NEW and not present and result is not None:
            row['reverse_to']='absent'
            if digest(result)!=change['local']:row['state']='REVIEW_NEW_FILE'
    # Re-read all starting identities so that concurrent edits are not a stable result.
    for r in rows:
        p=folder/r['path']
        if (digest(p.read_bytes()) if p.is_file() else None)!=r['source_sha256']:r['state']='SOURCE_MOVED'
    passed=sum(r['state'] in ('NO_CHANGE','PREVIEW_ONLY') for r in rows)
    return {'utc':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'scope':'Read-only source rehearsal. No deployed writes, import, database, service restart, live job, compressed asset, server configuration or persistent backup. Reversal is in memory only.',
            'total':len(rows),'passed_text_previews':passed,'state':'TEXT_ONLY' if passed==len(rows) else 'REVIEW',
            'production_acceptance':'NOT ESTABLISHED','rows':rows}
