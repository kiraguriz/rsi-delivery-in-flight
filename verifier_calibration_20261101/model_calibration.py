"""Parent-orchestrated evidence-packet calibration. Importing never calls a model.

No container, native grader, old failed trajectory or private reasoning is used.
Backend factories must be supplied by the parent after its unique-core migration,
freeze and cumulative budget approval. Every cell gets one response, no retries.
The truth labels are used only after the response; they never enter model input.
"""
import json
from pathlib import Path
import time
from rsiagent_return_v3.bootstrap import activate
activate()
from core.verifier_runtime import agentic_verifier_system_for, agentic_verifier_user_message
from core.verifier import _parse_agentic_verifier_report
from rsi_share_v19.transport import position
from rsiagent_return_v3.records import claim, utc

HERE = Path(__file__).resolve().parent


def run(output, factories, *, guard=lambda: None):
    """factories[baseline|candidate](transport_path) returns a registered backend.

    Factories own run identity, cumulative accounting and frozen profile/limits.
    Every unexpected action is retained and counted wrong; it is never executed.
    """
    output = Path(output)
    if output.exists():
        raise RuntimeError('Calibration output already exists; never replay a consumed attempt')
    if set(factories) != {'baseline', 'candidate'}:
        raise ValueError('Exactly baseline and candidate factories required')
    cases = json.loads((HERE/'model_cases.json').read_text())
    claim(output/'START.json', dict(utc=utc(), cells=len(cases)*2,
          design='same public synthetic evidence packets; one response per cell; no tools executed',
          not_native_task_accuracy=True))
    started = time.monotonic()
    rows = []
    for i, case in enumerate(cases):
        # Alternate order; independent empty histories in all 16 cells.
        for arm in (('baseline', 'candidate') if i % 2 == 0 else ('candidate', 'baseline')):
            guard()
            root = output/arm/case['id']
            backend = factories[arm](root/'transport')
            row = dict(case=case['id'], arm=arm, expected=case['expected'])
            try:
                packet = (f"Authoritative synthetic task:\n{case['instruction']}\n\n"
                          f"Trusted complete evidence packet:\n{case['evidence']}\n\n"
                          'This calibration has no live machine or additional observation channel. '
                          'Do not issue programs or invent observations. Judge only this packet and '
                          'publish one complete verifier-report with a standalone VERDICT line.')
                with position(backend, f"calibration-{arm}-{case['id']}", 2026110100+i):
                    raw = backend.chat('rsi/verifier', agentic_verifier_system_for('effect_isolated'),
                        agentic_verifier_user_message(packet), history=[])
                action = json.loads(raw)
                program = action.get('program', {})
                report = program.get('code', '') if program.get('lang') == 'verifier-report' else ''
                verdict = _parse_agentic_verifier_report(report, allow_unverified=True)
                claim(root/'PUBLIC_RESPONSE.json', dict(action=action, verdict=verdict))
                row.update(verdict=verdict, matched=verdict == case['expected'])
            except BaseException as exc:
                row.update(error=type(exc).__name__, detail=str(exc)[:1000], matched=False)
                claim(root/'CELL.json', row)
                claim(output/'INTERRUPTED.json', dict(utc=utc(), rows=rows+[row]))
                raise
            finally:
                backend.request_drain()
                backend.drain(budget=5)
            claim(root/'CELL.json', row)
            rows.append(row)
    result = dict(utc=utc(), seconds=time.monotonic()-started, rows=rows,
                  matched={arm:sum(r['matched'] for r in rows if r['arm']==arm) for arm in factories},
                  limitation='Packet judgement only; not live independent investigation or benchmark accuracy')
    claim(output/'RESULT.json', result)
    return result
