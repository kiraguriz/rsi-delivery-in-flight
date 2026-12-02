"""Two tiny Luna requests at xhigh through CPA: does the provider accept and echo the effort? Booked on the ledger.
Already run once as rsi-ladder-xhigh-probe2 on 2026-11-12 (its PROBE.json is in the run directory); kept as a record."""
import json, os, sys, time
from pathlib import Path
RESEARCH = Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
sys.path.insert(0, str(RESEARCH))
os.chdir(RESEARCH)
from opus_transfer_hybrid_20261102.environment import ENV
os.environ.update(ENV)
from model_providers_v2 import responses
from rsi_share_v33.client import ROUTE
from rsi_ours_v1_20261109 import sending
from opus_live_round_v1_20261109 import protocol as live

out = Path('/Volumes/Apple/ResearchRuntime/effort-ladder-v1/rsi-ladder-xhigh-probe2')
out.mkdir(parents=True, exist_ok=False)
luna = sending.Luna(effort='xhigh', limit_seconds=1800, profile=live.HERE / 'luna-cpa.toml', output=out / 'luna',
                    guard=lambda: None, refusals=out / 'CPA_REFUSALS.jsonl', streams=out / 'LUNA_STREAMS.jsonl',
                    recoveries=out / 'LUNA_RECOVERIES.jsonl', stops=out / 'ACTOR_STOPS.jsonl',
                    trims=out / 'OBSERVATION_TRIMS.jsonl', stop_refusals=out / 'STOP_REFUSALS.jsonl',
                    run_id='rsi-ladder-xhigh-probe2', line='opus', budget_usd=1.0, max_requests=2,
                    max_tokens=2_500_000, max_seconds=900, clock=time.time)
rows = []
for position, prompt in (('probe-ready', 'Reply now.'),
                         ('probe-think', 'How many positive integers below 1000 are divisible by 7 or 11 but not both? Reply with the number only.')):
    token = ROUTE.set(dict(lane=position, phase='technical', position=position, framework_role='technical'))
    t0 = time.time()
    try:
        r = luna.generate(system='Reply with exactly what is asked.', items=[responses.message('user', prompt)])
    finally:
        ROUTE.reset(token)
    usage = r.receipt.get('normalized_usage') or {}
    rows.append(dict(position=position, asked='xhigh', echoed=(r.response.get('reasoning') or {}).get('effort'),
                     status=r.response.get('status'), seconds=round(time.time() - t0, 1),
                     reasoning_tokens=usage.get('reasoning'), output_tokens=usage.get('output'),
                     input_tokens=usage.get('input'), request_id=r.request_id))
(out / 'PROBE.json').write_text(json.dumps(dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), rows=rows,
    limits=dict(requests=2, usd=1.0, tokens=2500000, seconds=900),
    reading='Claude set these limits and sent the probe under the standing delegation of 2026-11-10; the user asked on 2026-11-12: 直接上xhigh做一次看看吧'), ensure_ascii=False, indent=1))
print(json.dumps(rows, ensure_ascii=False, indent=1))
