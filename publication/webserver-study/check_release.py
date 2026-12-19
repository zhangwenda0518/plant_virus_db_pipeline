"""Compare the editorial copy, counts and software evaluation receipts. No source rewrites."""
import hashlib
import json
import subprocess
import sys
from study import ROOT, HERE, save
from reconciliation import exceptions
sys.path.insert(0,str(ROOT/'scripts'))
from publication_check import EDITION


def run():
    def check(script,*args):
        return subprocess.run([sys.executable,str(ROOT/script),*args],cwd=ROOT,encoding='utf8',capture_output=True)
    check_result=check('scripts/publication_check.py','--strict')
    issues=[x[6:] for x in check_result.stdout.splitlines() if x.startswith('HOLD: ')]
    errors=[x[7:] for x in check_result.stdout.splitlines() if x.startswith('ERROR: ')]
    if check_result.returncode and (check_result.stderr or not (issues or errors)):
        errors.append('Strict inventory process failed: '+check_result.stderr[-240:])
    case=ROOT/'publication/webserver-review'
    receipt=json.loads((case/'metrics.json').read_text(encoding='utf8'))
    qa=check('publication/webserver-review/recheck.py')
    try:matched=not qa.returncode and json.loads(qa.stdout)==receipt
    except ValueError:matched=False
    if not matched:errors.append('Historical QA/evidence receipt drift')
    m=json.loads((ROOT/'src/web/site/release'/EDITION/'manifest.json').read_text(encoding='utf8'))
    for name,item in m['files'].items():
        ref=ROOT/'data/site'/name
        if not ref.is_file():
            errors.append('Missing file: '+name);continue
        with ref.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=item['sha256']:errors.append('Hash mismatch: '+name)
    detail=''
    if not errors:
        try:detail=exceptions(m,ROOT/'data/site')
        except (ValueError,KeyError,IndexError,OSError,StopIteration) as exc:
            errors.append('Additional reconciliation failed: '+str(exc))
    text=f'# PVDB | {EDITION} publication gate\n\n'
    text+='**'+('HOLD' if errors or issues else 'File checks passed — separate editorial review required')+'** · local inventory only, not the production service.\n\n'
    text+='Edition: '+m['edition']+' · prior pipeline stamp: '+m['previous_pipeline_stamp']+'.\n\n'
    text+=('**Scope of this decision.** The reference collection is scheduled for monthly incremental updates '
           'and the literature index for weekly refreshes (src/web/site/about.html). This report checks the files present '
           'in the local candidate against each other and its saved manifest. It does not query the public website, '
           'API or MCP, or verify that scheduled jobs ran. Different publication dates across channels cannot '
           'by themselves trigger these holds. A mix of local build dates is possible but not established. '
           'A hold concerns the proposed publication scope, not the validity of the entire live service.\n\n')
    text+='| Layer | Headers | Metadata rows | Exact ID order |\n|---|---:|---:|---|\n'
    for key,t in m['tables'].items():
        text+=f"| {key} | {t['headers']:,} | {t['rows']:,} | {'Pass' if t['ordered_unique_id_match'] else 'Hold'} |\n"
    text+='\nThe table describes the saved receipt. Any drift below invalidates its use as a current inventory.\n\n'
    text+='## Release exceptions\n\n'+''.join('- '+s+'\n' for s in issues+errors)
    text+=detail
    text+='\n## Cross-checks\n\n'+''.join('- '+s+'\n' for s in check_result.stdout.splitlines() if s.startswith('Index:'))
    text+='- Historical question-answer and evidence aggregate receipt: '+('mismatch' if any('QA/' in e for e in errors) else 'matched')+'.\n'
    text+=f'- {EDITION} manifest covers {len(m["files"])} source digests.\n'
    text+='- Reference and archive exceptions are not resolved by changing a web-page count. No financial, institutional or licensing assurances are inferred.\n'
    save(HERE/'Release_gate.md',text)
    print('Release gate:',len(issues),'holds;',len(errors),'errors')
    return int(bool(errors or issues))

if __name__=='__main__':raise SystemExit(run())
