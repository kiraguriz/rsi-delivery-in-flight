import io
import json
import sqlite3
from pathlib import Path
import pytest
from claude_platform_v1.client import ClaudeClient,ClaudeError
from verifier_stream_diagnostics_20261102.observer import ObserverOpener,ObservedResponse

PRIVATE='PRIVATE_THINKING_OR_BODY_MUST_NOT_BE_SAVED'

class Response(io.BytesIO):
    status=200
    headers={'request-id':'req_TEST_ONLY'}

def stream(kind):
    events=[dict(type='message_start',message=dict(id='msg_TEST_ONLY',model='claude-haiku-5-5',
                usage={'input_tokens':10,'cache_read_input_tokens':0,'cache_creation_input_tokens':0})),
            dict(type='content_block_start',index=0,content_block=dict(type='text',text='')),
            dict(type='content_block_delta',index=0,delta=dict(type='text_delta',text=PRIVATE))]
    if kind=='unsupported':
        events.append(dict(type='content_block_delta',index=0,delta=dict(type='new_private_delta',text=PRIVATE)))
    events.extend([dict(type='content_block_stop',index=0),
                   dict(type='message_delta',delta={'stop_reason':'end_turn'},usage={'output_tokens':5})])
    if kind!='truncated':events.append(dict(type='message_stop'))
    return ''.join('data: '+json.dumps(e)+'\n\n' for e in events).encode()

class Opener:
    def __init__(self,kind):self.kind=kind;self.calls=0
    def open(self,request,**kwargs):
        self.calls+=1
        return Response(b'{"input_tokens":10}' if request.full_url.endswith('count_tokens') else stream(self.kind))

@pytest.mark.parametrize('kind',['complete','unsupported','truncated'])
def test_observer_preserves_original_accounting_and_never_saves_body(monkeypatch,tmp_path,kind):
    monkeypatch.setenv('ANTHROPIC_API_KEY','FAKE_KEY_NOT_A_REAL_SECRET')
    fixture=Opener(kind)
    client=ClaudeClient(run_id='offline-observer',line='codex',budget_usd=6,max_requests=4,
        max_tokens=4000000,max_seconds=100,config=Path(__file__).resolve().parents[1]/'verifier_pair_20261102/haiku.toml',ledger_path=tmp_path/'ledger.sqlite',
        opener=ObserverOpener(fixture,tmp_path/'observations'))
    if kind=='complete':
        result=client.generate(messages=[dict(role='user',content='Synthetic test')])
        assert result.message['stop_reason']=='end_turn' and result.text==PRIVATE
    else:
        with pytest.raises(ClaudeError) as err:client.generate(messages=[dict(role='user',content='Synthetic test')])
        assert err.value.outcome=='unknown'
    assert fixture.calls==2  # exactly one count and one generation; no replay
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        rows=db.execute('SELECT state,actual_tokens,reserved_tokens,reserved_usd FROM calls ORDER BY created').fetchall()
    assert rows[0][0]=='known'
    if kind=='complete':assert rows[1][:2]==('known',15)
    else:assert rows[1]==('unknown',None,1128000,1.32)
    paths=list((tmp_path/'observations').glob('*.json'));assert len(paths)==1
    text=paths[0].read_text();assert PRIVATE not in text and 'FAKE_KEY' not in text
    data=json.loads(text)
    assert data['exception_type']==(None if kind=='complete' else 'ValueError')
    assert data['message_stop_seen'] is (kind=='complete')
    if kind=='unsupported':assert data['last_delta_type']=='other'

def test_metadata_failure_does_not_modify_received_bytes(tmp_path):
    raw=b'data: not-json\n\n'
    response=ObservedResponse(Response(raw),tmp_path/'meta.json')
    with response:
        assert b''.join(response)==raw
    d=json.loads((tmp_path/'meta.json').read_text())
    assert d['observer_decode_errors']==1 and d['exception_type'] is None
