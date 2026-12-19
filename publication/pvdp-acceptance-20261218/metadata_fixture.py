"""Compare only the registration flags of reviewed local function bodies.

No live service, production DB, login, task input or network. Metadata goes to a
throwaway in-memory SQLite table and a mock registry. Do not infer public access
or non-access to a real result from a registry flag alone. Python 3.10+.
"""
from pathlib import Path
from types import SimpleNamespace
from typing import Any,Dict
import ast, json, sqlite3, datetime, argparse, sys
from inspect_defaults import FILES,identify

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def isolate(root,label,env):
    path,name=FILES[label];module=ast.parse((root/path).read_bytes())
    func,=[f for f in module.body if isinstance(f,ast.FunctionDef) and f.name==name]
    if func.decorator_list:raise ValueError('Expected a plain function')
    allowed={'conn','c.execute','time.time','json.dumps','bool','int','pvdb_jobs.register_job',
             'mod.register_job','_registry_enabled','_registry_module','state.get','row.get'}
    for x in ast.walk(func):
        if isinstance(x,ast.Call) and ast.unparse(x.func) not in allowed:raise ValueError('Different function body')
        if isinstance(x,(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal)) or (isinstance(x,ast.Attribute) and x.attr.startswith('_')):
            raise ValueError('Unexpected helper')
    namespace={'__builtins__':{'str':str,'dict':dict,'int':int,'bool':bool,'Exception':Exception},
               'Dict':Dict,'Any':Any,**env}
    exec(compile(ast.Module(body=[func],type_ignores=[]),'<isolated declaration>','exec'),namespace)
    return namespace[name]


def fixtures(record,roots):
    choices=[(root,identify(root)['files']) for root in roots]
    selected={}
    for k in ('evolution_write','analyze_write','history_read','evolution_declaration'):
        expected=record['files'][k]['definition_sha256']
        candidate=next((r for r,s in choices if s[k]['definition_sha256']==expected),None)
        if candidate is None:raise ValueError('Reviewed local function unavailable: '+k)
        if k=='evolution_declaration':
            for actor in ('guest_public_arg','account_public_arg'):
                if identify(candidate)['files'][k][actor]!=record['files'][k][actor]:raise ValueError('Flag does not match source')
        selected[k]=candidate
    rows=[]
    for role in ['guest','account']:
        seen=[];owner='isolated-browser';uid='isolated-person' if role=='account' else ''
        sink=SimpleNamespace(register_job=lambda service,jid,**kw:seen.append(dict(service=service,**kw)))
        db=sqlite3.connect(':memory:')
        try:
            db.execute('create table jobs(id,owner,ip,title,state,created,payload,user_id,published)')
            ev=isolate(selected['evolution_write'],'evolution_write',{'conn':lambda:db,'pvdb_jobs':sink,
                 'time':SimpleNamespace(time=lambda:0.0),'json':SimpleNamespace(dumps=json.dumps)})
            ana=isolate(selected['analyze_write'],'analyze_write',{'_registry_enabled':lambda:True,'_registry_module':lambda:sink})
            reader=isolate(selected['history_read'],'history_read',{})
            explicit=record['files']['evolution_declaration'][role+'_public_arg']
            args={} if explicit is None else {'published':int(explicit)}
            ev('dummy-metadata',owner,'','Synthetic record',{},user_id=uid or None,**args)
            stored,=db.execute('select published from jobs').fetchone()
            ana({'owner':owner,'user_uid':uid,'title':'Synthetic record','job_id':'dummy-metadata'})
            if len(seen)!=2 or {r['service'] for r in seen}!={'evolution','analyze'}:raise ValueError('Expected both metadata registrations')
            for r in seen:
                rows.append(dict(service=r['service'],role=role,registry_public=r['public'],
                       action_record_public=bool(stored) if r['service']=='evolution' else None,
                       owner_history=reader(r,[owner],uid),unrelated_history=reader(r,[],'')))
        finally:db.close()
    outcome=all(row['registry_public'] is False and row['action_record_public'] is not True and row['owner_history'] and not row['unrelated_history'] for row in rows)
    return {'source_checks':len(selected),'source_read_utc':record['utc'],'rows':rows,'private_registration':'PASS' if outcome else 'HOLD'}


def run(base):
    receipts={k:json.loads((HERE/('policy-'+k+'.json')).read_bytes()) for k in ('deployment','local')}
    return {'scope':'Only exact method matches to a source receipt, isolated metadata call and history display rule. No server or real result accessed. Process routes, proxies and storage lifetime require separate acceptance.',
            'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
            'checks':{name:fixtures(receipt,[ROOT,base]) for name,receipt in receipts.items()}}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--reviewed-base',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True);args=ap.parse_args()
    result=run(args.reviewed_base)
    with args.out.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
    for k,v in result['checks'].items():print(k,v['private_registration'],len(v['rows']),'isolated rows')
