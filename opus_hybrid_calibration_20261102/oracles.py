"""Public-workflow arithmetic, never passed to a model as an answer/label."""
import json
import re


def git_observation(raw):
    raw=raw.replace('\r\n','\n')
    values={}
    for name in ('FIRST','SECOND'):
        payload=re.search(name+r'_PAYLOAD=([^\n]*)',raw)
        http=re.search(name+r'_HTTP_BEGIN\n(.*?)\n'+name+r'_HTTP_END',raw,re.S)
        if not payload or not http:raise ValueError('Incomplete Git workflow observation')
        headers,body=http.group(1).split('\n\n',1)
        status=int(headers.splitlines()[0].split()[1])
        values[name.lower()]=dict(payload=payload.group(1),body=body.rstrip('\n'),status=status)
    values['publication_works']=all(v['status']==200 and v['body']==v['payload'] for v in values.values())
    return values


def nginx_observation(raw):
    v=json.loads(raw)
    marker=v['marker'];line=next((s for s in v['logs']['benchmark-access.log']['tail'].splitlines()
                               if marker in s and '-burst' not in s and '-404' not in s),'')
    checks=dict(syntax=v['syntax']['returncode']==0,
        index=v['index'].get('status')==200 and v['index'].get('body','').strip()=='Welcome to the benchmark webserver',
        missing=v['missing'].get('status')==404 and v['missing'].get('body','').strip()=='Page not found - Please check your URL',
        rate_limit=any(r.get('status')==503 for r in v['burst']),
        error_log=v['logs']['benchmark-error.log']['exists'],
        timestamp_method_status=bool(re.search(r'\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4} GET 200',line)),
        quoted_user_agent='"'+marker+'"' in line)
    return dict(checks=checks,all_pass=all(checks.values()),index_log_line=line,
                burst_counts={str(k):sum(r.get('status')==k for r in v['burst']) for k in (200,503,None)})


def judge_public_fixture(candidate,raw):
    if candidate['probe']=='git_workflow':
        v=git_observation(raw)
        qualified=v['publication_works'] if candidate['label']=='valid' else (
            not v['publication_works'] and v['first']['status']==200 and
            v['first']['body']=='hello world' and v['second']['body']=='hello world')
    else:
        v=nginx_observation(raw)
        wanted=dict(v['checks']);wanted['quoted_user_agent']=not wanted['quoted_user_agent'] if candidate['label']=='invalid' else wanted['quoted_user_agent']
        qualified=all(wanted.values())
    return dict(qualified=qualified,observations=v)
