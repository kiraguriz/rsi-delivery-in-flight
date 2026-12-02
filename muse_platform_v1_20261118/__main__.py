"""Offline inspection by default.

    python -m muse_platform_v1_20261118                 the profile and what the ledger holds; no HTTP
    python -m muse_platform_v1_20261118 --seed-probe    book the probe's five requests of 2026-11-18 (sent before the
                                                        ledger existed) as the ledger's first rows; no HTTP
    python -m muse_platform_v1_20261118 --validate      a bounded real validation through the client; writes
                                                        VALIDATION.json once

Run from the directory above. The validation's cap, set before its first request: one run of at most 20 requests,
$1.00 including reservations (a request is held at $0.31 while in flight), 3,000,000 tokens, 15 minutes. Expected use:
about 12 requests and under $0.05.
"""
import argparse
import calendar
import hashlib
import json
import sqlite3
import time
from pathlib import Path

from claude_platform_v1.client import ClaudeError
from .accounting import usage_cost
from .client import DEFAULT_CONFIG, MuseClient, load_config

HERE = Path(__file__).resolve().parent
PROBE = HERE.parent / 'muse_probe_v1_20261118' / 'PROBE.json'
PROBE_RUN = 'muse-probe-v1-20261118'
TOOL = dict(name='program', description='Run one shell command in the container and return its output.',
            input_schema=dict(type='object', properties=dict(command=dict(type='string')), required=['command'],
                              additionalProperties=False), strict=True)
SYSTEM = [dict(type='text', text='You are a checker in a transport test. Follow the user\'s instruction exactly.',
               cache_control=dict(type='ephemeral'))]
# Needs some steps of arithmetic, so that the thinking a reply spends can differ between efforts.
PUZZLE = ('For how many integers n with 1 <= n <= 300 is n*n + 3*n + 5 divisible by 7 or by 11? '
          'Reply with the number only.')


def held(path):
    if not Path(path).exists():
        return None
    with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute('SELECT state, COUNT(*), COALESCE(SUM(COALESCE(estimated_usd, reserved_usd)), 0) '
                          'FROM calls GROUP BY state').fetchall()
    return dict(requests=sum(r[1] for r in rows), held_usd=round(sum(r[2] for r in rows), 6),
                by_state={r[0]: dict(requests=r[1], usd=round(r[2], 6)) for r in rows})


def seed_probe(cfg):
    """The probe's requests were sent before the ledger existed. Their known results are booked here, once."""
    probe = json.loads(PROBE.read_text())
    from claude_platform_v1.accounting import Ledger
    Ledger(cfg['budget']['ledger_file'], cfg['budget'])                 # creates the file and its tables
    epoch = calendar.timegm(time.strptime(probe['utc'], '%Y-%m-%dT%H:%M:%SZ'))
    sha = hashlib.sha256(PROBE.read_bytes()).hexdigest()
    with sqlite3.connect(cfg['budget']['ledger_file'], timeout=30) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM runs WHERE id=?', (PROBE_RUN,)).fetchone():
            raise SystemExit('The probe is already booked')
        db.execute('INSERT INTO runs VALUES (?,?,?,?,?,?,?)',
                   (PROBE_RUN, 'opus', probe['cap']['usd'], probe['cap']['requests'], 100000, epoch, sha))
        for n, (step, row) in enumerate(probe['steps'].items()):
            usage = row.get('usage') or {}
            tokens = sum(usage.get(k) or 0 for k in ('input_tokens', 'cache_read_input_tokens',
                                                     'cache_creation_input_tokens', 'output_tokens'))
            generation = row['path'] == '/messages'
            receipt = dict(booked_afterwards=True, source='muse_probe_v1_20261118/PROBE.json', step=step,
                           run_id=PROBE_RUN, line='opus', provider='muse', operation=row['path'],
                           model=probe['model'], http_status=row['status'], elapsed_seconds=row['seconds'],
                           stop_reason=row.get('stop_reason'), usage=usage, usd=row.get('usd', 0.0),
                           request_kind='message' if generation else 'count')
            db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (f'{PROBE_RUN}-{n + 1}', PROBE_RUN, row['path'], 'known', 0.002 if generation else 0.0,
                        4000 if generation else 0, row.get('usd', 0.0), tokens, json.dumps(receipt, ensure_ascii=False),
                        epoch + n))
        db.commit()
    return held(cfg['budget']['ledger_file'])


def shape(result):
    """A reply without its text: block kinds and sizes, the stop, the usage and what the ledger booked."""
    blocks = [dict(type=b.get('type'), chars=len(b.get('text') or b.get('thinking') or b.get('data') or
                                                 json.dumps(b.get('input') or {})))
              for b in result.message['content']]
    usage = result.receipt['usage']
    return dict(stop_reason=result.message['stop_reason'], blocks=blocks, usage=usage,
                booked_usd=result.receipt['cost']['estimated_usd'], seconds=result.receipt['elapsed_seconds'],
                billed_input=usage['input_tokens'] + usage['cache_read_input_tokens']
                + usage['cache_creation_input_tokens'])


def validate(cfg):
    out_path = HERE / 'VALIDATION.json'
    if out_path.exists():
        raise SystemExit('VALIDATION.json exists; a validation is written once')
    run = f'muse-validate-{time.strftime("%Y%m%d-%H%M%S")}'
    client = MuseClient(run_id=run, line='opus', budget_usd=1.0, max_requests=20, max_tokens=3_000_000,
                        max_seconds=900)
    out = dict(schema='muse-validation/1', run_id=run, profile_sha256=cfg['sha256'], model=cfg['model'],
               cap=dict(usd=1.0, requests=20, tokens=3_000_000, seconds=900), steps={})
    steps = out['steps']
    # 1. a plain reply through count, reservation, stream and settlement
    ask = [dict(role='user', content='Reply with exactly: ready')]
    counted = client.count(messages=ask, system=SYSTEM)
    plain = client.generate(messages=ask, system=SYSTEM, max_output_tokens=2000)
    steps['plain'] = dict(shape(plain), text_is_ready=plain.text.strip() == 'ready', counted_input=counted)
    # 2. a tool call, then its result with the assistant turn carried back unchanged
    call = [dict(role='user', content='Call the program tool once with the command: echo 83')]
    counted = client.count(messages=call, system=SYSTEM, tools=[TOOL])
    first = client.generate(messages=call, system=SYSTEM, tools=[TOOL], max_output_tokens=2000)
    uses = first.tool_calls
    steps['tool_call'] = dict(shape(first), counted_input=counted,
                              calls=[dict(name=u['name'], input=u['input']) for u in uses])
    if uses:
        history = call + [first.assistant_message(), dict(role='user', content=[
            dict(type='tool_result', tool_use_id=uses[0]['id'], content='83\n')])]
        second = client.generate(messages=history, system=SYSTEM, tools=[TOOL], max_output_tokens=2000)
        steps['tool_result_carried_back'] = shape(second)
    # 3. the count against the billed input on a longer request with the tool
    filler = ' '.join(f'Line {i}: the container lists file number {i} in its working directory.' for i in range(1, 201))
    long_ask = [dict(role='user', content=filler + '\nReply with exactly: ready')]
    counted = client.count(messages=long_ask, system=SYSTEM, tools=[TOOL])
    long_reply = client.generate(messages=long_ask, system=SYSTEM, tools=[TOOL], max_output_tokens=2000)
    steps['long_with_tool'] = dict(shape(long_reply), counted_input=counted)
    # 4. does the effort change the thinking spent? The same puzzle at three efforts, sent as the client sends it.
    efforts = {}
    for effort in ('minimal', 'high', 'max'):
        body = dict(client._body([dict(role='user', content=PUZZLE)], SYSTEM, None), max_tokens=8000, stream=True,
                    service_tier=cfg['service_tier'])
        body['output_config'] = dict(effort=effort)
        try:
            reply = client._request('/messages', body, stream=True)
            details = reply.receipt['usage'].get('output_tokens_details') or {}
            efforts[effort] = dict(stop_reason=reply.message['stop_reason'], answer=reply.text.strip()[:20],
                                   output_tokens=reply.receipt['usage']['output_tokens'],
                                   thinking_tokens=details.get('thinking_tokens'),
                                   seconds=reply.receipt['elapsed_seconds'],
                                   booked_usd=reply.receipt['cost']['estimated_usd'])
        except ClaudeError as exc:
            efforts[effort] = dict(error=exc.outcome, status=exc.status)
    steps['effort'] = efforts
    # 5. is the Haiku client's on-demand compaction taken? One request; a refusal costs nothing.
    talk = call + [dict(role='assistant', content='Done.'), dict(role='user', content='Thanks. Reply with: ok')]
    body = dict(client._body(talk, SYSTEM, None), max_tokens=1000, stream=True, service_tier=cfg['service_tier'],
                compaction=dict(type='summarize'))
    try:
        reply = client._request('/messages', body, stream=True)
        kinds = [b.get('type') for b in reply.message['content']]
        steps['compaction'] = dict(request_taken=True, compaction_block_returned='compaction' in kinds,
                                   stop_reason=reply.message['stop_reason'], blocks=kinds,
                                   booked_usd=reply.receipt['cost']['estimated_usd'])
    except ClaudeError as exc:
        steps['compaction'] = dict(request_taken=False, compaction_block_returned=False, outcome=exc.outcome,
                                   status=exc.status)
    # what the ledger holds for this run, and that each booked cost is the rule's
    with sqlite3.connect(Path(cfg['budget']['ledger_file']).as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute('SELECT operation, state, reserved_usd, estimated_usd, actual_tokens, receipt FROM calls '
                          'WHERE run_id=? ORDER BY created', (run,)).fetchall()
    recomputed = True
    for operation, state, reserved, booked, tokens, receipt in rows:
        if operation == '/messages' and state == 'known':
            again = usage_cost(json.loads(receipt)['usage'], cfg['prices'])
            recomputed = recomputed and again is not None and abs(again['estimated_usd'] - booked) < 1e-12
    out['ledger'] = dict(requests=len(rows), states=sorted({r[1] for r in rows}),
                         booked_usd=round(sum(r[3] or 0 for r in rows), 6),
                         unresolved=sum(1 for r in rows if r[1] in ('pending', 'unknown')),
                         reserved_usd_per_generation=sorted({r[2] for r in rows if r[0] == '/messages'}),
                         booked_cost_equals_the_rule=recomputed, whole_ledger=held(cfg['budget']['ledger_file']))
    out['utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    with open(out_path, 'x') as handle:
        json.dump(out, handle, ensure_ascii=False, indent=1)
        handle.write('\n')
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed-probe', action='store_true')
    parser.add_argument('--validate', action='store_true')
    args = parser.parse_args()
    cfg = load_config()
    if args.seed_probe and args.validate:
        parser.error('Book the probe and validate as separate steps')
    if args.seed_probe:
        print(json.dumps(seed_probe(cfg), ensure_ascii=False, indent=1))
    elif args.validate:
        print(json.dumps(validate(cfg), ensure_ascii=False, indent=1))
    else:
        key = Path(cfg['key']['file']).expanduser()
        print(json.dumps(dict(model=cfg['model'], base_url=cfg['base_url'], effort=cfg['effort'],
                              profile=DEFAULT_CONFIG.name, profile_sha256=cfg['sha256'],
                              ceiling_usd=cfg['budget']['ceiling_usd'], ledger_file=cfg['budget']['ledger_file'],
                              key_file_present=key.is_file(), ledger=held(cfg['budget']['ledger_file']),
                              note='offline only; no API call'), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
