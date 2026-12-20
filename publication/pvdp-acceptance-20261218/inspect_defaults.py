"""Read named privacy declarations without importing services or opening any job store.

Run from the project root. Output contains only file/function digests, line numbers
and access flags. Neither credentials nor records are read.
"""
import ast, hashlib, json, datetime
from pathlib import Path

FILES={'evolution_write':('src/web/tools/vgv_jobs/store.py','insert_job'),
       'evolution_declaration':('src/web/tools/vgv_jobs/app.py','submit'),
       'analyze_write':('src/web/tools/analyze_jobs/app.py','_register_job'),
       'history_read':('src/web/tools/vgv_jobs/task_center.py','_can_view_job'),
       'session_cookie':('src/web/tools/pvdb_sso.py','set_guest_cookie')}


def sha(b):return hashlib.sha256(b).hexdigest()


def one(seq, name):
    if len(seq)!=1:raise ValueError('Expected one '+name)
    return seq[0]


def expression(node, is_account):
    if isinstance(node,ast.Constant) and type(node.value) in (bool,int) and node.value in (0,1):return bool(node.value)
    if isinstance(node,ast.IfExp) and isinstance(node.test,ast.Name) and node.test.id=='user':
        return expression(node.body if is_account else node.orelse,is_account)
    raise ValueError('Policy expression changed: review before checking')


def identify(directory):
    here=Path(directory).resolve();record={}
    for key,(relative,fn) in FILES.items():
        path=here/relative
        if not path.is_file() or not path.resolve().is_relative_to(here):raise ValueError(relative)
        raw=path.read_bytes();text=raw.decode('utf-8-sig');root=ast.parse(text)
        node=one([n for n in root.body if isinstance(n,ast.FunctionDef) and n.name==fn],fn)
        chunk=chr(10).join(text.splitlines()[node.lineno-1:node.end_lineno])
        data={'file':relative,'file_sha256':sha(raw),'definition_sha256':sha(chunk.encode()),'line':node.lineno}
        if key=='evolution_declaration':
            call=one([x for x in ast.walk(node) if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and x.func.attr=='insert_job'],'registration')
            flags=[kw.value for kw in call.keywords if kw.arg=='published']
            if any(kw.arg is None for kw in call.keywords):raise ValueError('Unresolved registration arguments')
            data['guest_public_arg']=expression(one(flags,'flag'),False) if flags else None
            data['account_public_arg']=expression(one(flags,'flag'),True) if flags else None
            data['call_line']=call.lineno
        if key=='analyze_write':
            flags=[kw.value for x in ast.walk(node) if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and x.func.attr=='register_job' for kw in x.keywords if kw.arg=='public']
            data['register_public']=expression(one(flags,'public'),False)
            data['private_request_policy_present']=any(isinstance(n,ast.FunctionDef) and n.name=='_private_tasks' for n in ast.walk(root))
        if key=='session_cookie':
            pairs=dict(zip([x.arg for x in reversed(node.args.args)],reversed(node.args.defaults)))
            flag=pairs.get('max_age');data['session_only_by_default']=isinstance(flag,ast.Constant) and flag.value is None
        if key=='evolution_write':
            data['explicit_approval_field']='publication_approved_at' in text
        record[key]=data
    return {'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
            'scope':'File identities and registration declarations only, not live process state or user records.',
            'files':record}


if __name__=='__main__':print(json.dumps(identify('.'),indent=2))
