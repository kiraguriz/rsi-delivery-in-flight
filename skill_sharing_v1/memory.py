"""Public-only representation extraction and immutable delivery contracts."""
from __future__ import annotations
import ast
import json
import shlex
from .common import canonical, digest

def json_object(text):
    text = text.strip()
    if text.startswith('```') and text.endswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0].strip()
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError('Expected one JSON object')
    return obj

def family(task_id):
    return 'AB' if '_AB' in task_id else 'A' if '_A' in task_id else 'B'

def extraction_messages(source_id, evidence, arm):
    # evidence is constructed from an explicit public allowlist by the runner.
    base = ('Extract reusable experience from the supplied public source attempt. '
            'Do not solve a new task, invent evidence, or claim unseen-test success. '
            'Return ONLY one JSON object. All keys and values together must fit 512 '
            'MiniMax tokenizer tokens. Be compact; no second attempt or manual repair. ')
    if arm == 'notes':
        request = ('Schema: {"text":"..."}. Write the strongest useful transfer notes: '
                   'conditions, algorithm, pitfalls and public evidence. Steps, commands, '
                   'pseudocode and short Python examples are all allowed. Do not deliberately '
                   'omit implementation detail to favor another representation.')
    else:
        request = ('Schema: {"text":"conditions, interface and public evidence",'
                   '"code":"Python module", "check":"Python self-check"}. '
                   f'The code will be /work/memory/skill_{family(source_id)}.py. '
                   'Extract one useful local function already implemented in the source code; '
                   'you may remove task-specific I/O and parameterize names, but do not invent '
                   'a replacement algorithm or repair source bugs. Include its needed imports. '
                   'Use standard library only. The check must import that module and contain '
                   'at least one assert with a concrete expected result from public evidence. '
                   'Code, check and text ALL count toward 512 tokens.')
    return [{'role':'system','content':base + request},
            {'role':'user','content':canonical(evidence)}]

def validate_payload(arm, obj, counter):
    keys = {'text'} if arm == 'notes' else {'text','code','check'}
    if set(obj) != keys or any(not isinstance(v,str) or not v.strip() for v in obj.values()):
        raise ValueError('Representation schema mismatch')
    n = counter(canonical(obj))
    if n > 512:
        raise ValueError(f'Payload exceeds 512 tokens: {n}')
    if arm == 'skills':
        try:
            ast.parse(obj['code'])
            check = ast.parse(obj['check'])
        except SyntaxError as exc:
            raise ValueError('Representation contains invalid Python') from exc
        if not any(isinstance(x, ast.Assert) for x in ast.walk(check)):
            raise ValueError('Public self-check needs an assertion')
        if not any(isinstance(x, (ast.Import,ast.ImportFrom)) for x in ast.walk(check)):
            raise ValueError('Public self-check needs a module import')
    return {'payload':obj, 'tokens':n, 'sha256':digest(obj)}

def files_for_payload(letter, arm, obj):
    if arm == 'notes':
        return {f'memory/notes_{letter}.md':obj['text']}
    return {f'memory/skill_{letter}.py':obj['code'],
            f'memory/check_{letter}.py':obj['check'],
            f'memory/skill_{letter}.md':obj['text']}

def delivery(library, arm, task_id, counter):
    if arm in ('none','source'):
        return {}, {}
    payloads, files = {}, {}
    for letter in family(task_id):
        item = library[f'source_{letter}'][arm]
        if not item['valid']:
            raise ValueError('Invalid representation cannot be delivered')
        payloads[letter] = item['payload']
        files.update(files_for_payload(letter, arm, item['payload']))
    # Count complete delivered content, including map keys, without free file pointers.
    if counter(canonical(payloads)) > 1024:
        raise ValueError('Combined delivery exceeds 1024 tokens')
    return payloads, files

PROFILE_PREFIX = '__SKILL_CALLS__='

def profile_command():
    code = '''import json,runpy,sys,time
calls=[]
def profile(frame,event,arg):
    name=frame.f_code.co_filename
    if event=='call' and name.startswith('/work/memory/skill_') and name.endswith('.py') and frame.f_code.co_name!='<module>':
        entry=[name,frame.f_code.co_name]
        if entry not in calls and len(calls)<128:calls.append(entry)
sys.argv=['/work/solution.py','/public/data','/work/output.json']
began=time.process_time();sys.setprofile(profile)
try:runpy.run_path('/work/solution.py',run_name='__main__')
finally:
    sys.setprofile(None)
    print('__SKILL_CALLS__='+json.dumps({'calls':calls,'cpu_seconds':time.process_time()-began}))
'''
    # -c inherits /work import path so delivered memory modules behave as in normal invocation.
    return 'python -c ' + shlex.quote(code)

def parse_profile(result):
    found = [s[len(PROFILE_PREFIX):] for s in result.get('output','').splitlines() if s.startswith(PROFILE_PREFIX)]
    if len(found) != 1 or result.get('exit_code') != 0:
        return {'calls':[], 'valid':False}
    try:
        obj = json.loads(found[0])
        calls = obj['calls']
        if not isinstance(calls,list) or any(not isinstance(c,list) or len(c)!=2
                                            or any(not isinstance(x,str) for x in c) for c in calls):
            raise ValueError('Invalid profile schema')
        return {'calls':calls, 'cpu_seconds':obj.get('cpu_seconds'), 'valid':True}
    except (ValueError,KeyError,TypeError):
        return {'calls':[], 'valid':False}
