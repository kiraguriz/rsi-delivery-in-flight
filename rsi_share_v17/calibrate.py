"""v16: the short CPA calibration before the CPA block (user, relayed by Codex 2026-11-01: "先离线适配和验证正式 CPA 入口，
再做 Opus CPA 短校准，校准最多 8 HTTP、1,000 万实际加风险 token、按官方 API 标价估算 $1.5、20 分钟").

Real requests through the local CPA proxy, by this package's own transport (the one the block uses), held in the
shared CPA ledger under protocol.CPA_LIMITS['calibration'], which refuses a ninth request, the cash or tokens past the
limits and anything after 20 minutes. No VM, container, task, memory or score. Each request is the transport's own
chat(): the rsi/* role, the framework's tool contract, the native tools, the chain. The script asks:
  C1  an Actor's first turn: one native program call;
  C2  its next turn: the call's result with a share-layer block after the framework text ([TEAM NOTES]); a call back;
  C3  its next turn: the earlier result goes back without that block (v15's chain rule), the new one with a
      [MEMORY UPDATE] block; the Actor is asked to finish with done;
  C4  a memory request continuing that Actor after its done (the done closed neutrally, then the message);
  C5  a Verifier's report through its own tool (lang verifier-report);
  C6  a fresh Actor asked for a careful computation, to see a longer foreground stream end normally.
At most 8 HTTP whatever happens; an unknown is never resent. Each request here may generate for at most
CALIBRATION_REQUEST_SECONDS (the block keeps the profile's 3,600 s), so the whole stays inside 20 minutes. The records stay under the output directory; RESULT.json
holds counts, timings, usage and checks only (no model text beyond the actions' names).

    <venv>/python -B -m rsi_share_v17.calibrate /Volumes/Apple/ResearchRuntime/terminal-bench-v1/opus-cpacal1
"""
import argparse
import dataclasses
import json
import re
import sys
import time
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate

activate()
from model_providers_v2 import load_key                                          # noqa: E402
from rsiagent_return_v3.records import claim, utc                               # noqa: E402
from rsiagent_return_v3.transport import InfrastructureFailure, request_scope   # noqa: E402

from . import protocol                                                           # noqa: E402
from .adapter import cpa_ledger, cpa_room                                        # noqa: E402
from .transport import Backend, estimator, framework_text                        # noqa: E402

RUN_ID = re.compile(r'opus-cpacal[0-9]{1,2}')     # the output directory's name; a repeat takes the next number
CALIBRATION_REQUEST_SECONDS = 480
SYSTEM_ACTOR = ('You are an engineer working in a Linux shell. Act only through the provided tools, one action per '
                'reply. Keep programs short.')
SYSTEM_MEMORY = 'You keep a short shared memory of lessons for later engineers. Act only through the provided tools.'
SYSTEM_VERIFIER = 'You independently check another engineer\'s work and report a verdict through your tool.'
NOTES = '\n\n[TEAM NOTES]\n- NEW (sibling ep002, fact): calibration note, not part of any task.'
UPDATE = '\n\n[MEMORY UPDATE] calibration/README.md changed; read it with cat if you need it.'


def turn(history, user, reply):
    return list(history) + [{'role': 'user', 'content': user}, {'role': 'assistant', 'content': reply}]


def ask(lane, role, system, user, history=(), framework=None, position='cal01'):
    with request_scope('calibration', position, 1):
        if framework is None:
            return lane.chat(model=protocol.ROLE_ALIAS + role, system=system, user=user, history=list(history))
        with framework_text(framework):
            return lane.chat(model=protocol.ROLE_ALIAS + role, system=system, user=user, history=list(history))


def bodies(output):
    rows = []
    for path in sorted(Path(output).glob('requests/*/REQUEST.json')):
        request = json.loads(path.read_text())
        outcome = path.with_name('OUTCOME.json')
        rows.append((request, json.loads(outcome.read_text()) if outcome.is_file() else {}))
    return sorted(rows, key=lambda r: r[0]['seq'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output
    run_id = output.name
    if output.exists() or not RUN_ID.fullmatch(run_id) or output.parent != protocol.BASE:
        raise SystemExit('A new output directory BASE/opus-cpacalN is required')
    limits = protocol.CPA_LIMITS['calibration']
    room = cpa_room()
    if room < limits['usd']:
        raise SystemExit(f'The shared CPA ledger has ${room:.4f} left, less than the calibration limit')
    output.mkdir(parents=True)
    started = time.monotonic()
    profile = dataclasses.replace(protocol.PROFILE, request_deadline_seconds=CALIBRATION_REQUEST_SECONDS,
                                  idle_seconds=CALIBRATION_REQUEST_SECONDS)
    claim(output / 'START.json', dict(utc=utc(), run_id=run_id, limits=limits, ledger_room_usd=round(room, 6),
                                      profile=protocol.PROFILE.name, profile_sha256=protocol.PROFILE.sha256,
                                      request_seconds=CALIBRATION_REQUEST_SECONDS))
    backend = Backend(profile, estimator(), output, key=load_key(protocol.PROFILE),
                      ledger=cpa_ledger(run_id, limits), ledger_run=run_id)
    steps, error = [], None
    try:
        actor = backend.view('calibration-actor')
        task = 'TASK (calibration): run the bash program `printf cpa-ok` once, then follow the next instructions.'
        r1 = ask(actor, 'actor', SYSTEM_ACTOR, task)
        steps.append(('C1', json.loads(r1)))
        h1 = turn([], task, r1)
        obs1 = 'cpa-ok\nNow run `printf second` once.'
        r2 = ask(actor, 'actor', SYSTEM_ACTOR, obs1 + NOTES, h1, framework=obs1)
        steps.append(('C2', json.loads(r2)))
        h2 = turn(h1, obs1, r2)
        obs2 = 'second\nThat is all: call done now (no checks needed).'
        r3 = ask(actor, 'actor', SYSTEM_ACTOR, obs2 + UPDATE, h2, framework=obs2)
        steps.append(('C3', json.loads(r3)))
        h3 = turn(h2, obs2, r3)
        memo = 'Write one short lesson from this session with a bash program that prints it (no files).'
        r4 = ask(actor, 'memory', SYSTEM_MEMORY, memo, h3)
        steps.append(('C4', json.loads(r4)))
        verifier = backend.view('calibration-verifier')
        check = ('Another engineer printed "cpa-ok" and "second" as asked. Report your verdict through the program '
                 'tool with lang verifier-report; the code ends with a line VERDICT: PASS or VERDICT: FAIL.')
        r5 = ask(verifier, 'verifier', SYSTEM_VERIFIER, check, position='cal02')
        steps.append(('C5', json.loads(r5)))
        fresh = backend.view('calibration-long')
        hard = ('TASK (calibration): without running anything, work out carefully how many integers n with '
                '1 <= n <= 10^6 have a decimal digit sum divisible by 7, then run one bash program that prints your '
                'answer, e.g. `printf 142857`.')
        r6 = ask(fresh, 'actor', SYSTEM_ACTOR, hard, position='cal03')
        steps.append(('C6', json.loads(r6)))
    except InfrastructureFailure as exc:
        error = f'{type(exc).__name__}: {exc}'
    finally:
        drain = backend.drain('calibration exit')
    rows = bodies(output)
    checks = {}
    if len(rows) >= 3:
        second, third = rows[1][0]['body']['input'], rows[2][0]['body']['input']
        results = [i for i in third if i.get('type') == 'function_call_output']
        checks['c2_carries_its_notes'] = any('[TEAM NOTES]' in str(i.get('output', '')) for i in second)
        checks['c3_earlier_result_without_notes'] = bool(results) and '[TEAM NOTES]' not in str(results[0])
        checks['c3_carries_its_update'] = '[MEMORY UPDATE]' in str(results[-1]) if results else False
    for request, _ in rows:
        body = request['body']
        for key in ('background', 'safety_identifier', 'context_management'):
            if key in body:
                checks.setdefault('forbidden_parameters', []).append(key)
    result = dict(utc=utc(), run_id=run_id, seconds=round(time.monotonic() - started, 1), error=error,
                  actions=[(name, sorted(action)) for name, action in steps], checks=checks, drain=drain,
                  requests=[dict(seq=request['seq'], role=request.get('role'), tool_kind=request.get('tool_kind'),
                                 state=outcome.get('state'), status=outcome.get('status'),
                                 model=outcome.get('model'), elapsed=outcome.get('elapsed'),
                                 usage=outcome.get('usage'), cash=(outcome.get('cash') or {}).get('amount'),
                                 tool_call=outcome.get('tool_call'), attempts=outcome.get('attempts'),
                                 rate_limited=outcome.get('rate_limited_attempts'))
                            for request, outcome in rows],
                  ledger_room_after_usd=round(cpa_room(), 6))
    claim(output / 'RESULT.json', result)
    json.dump(result, sys.stdout, indent=1, ensure_ascii=False)
    print()
    return 0 if error is None else 1


if __name__ == '__main__':
    raise SystemExit(main())
