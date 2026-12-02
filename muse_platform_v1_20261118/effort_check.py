"""Does the effort sent in the Messages format change how much the model thinks? The same two puzzles at four efforts,
through the client and its ledger. Writes EFFORT_CHECK.json once.

Cap, set before the first request: one run of at most 10 requests, $1.00 including reservations, 15 minutes; each
request asks for at most 8,000 output tokens. Expected use: 8 requests, under $0.02.

    python -m muse_platform_v1_20261118.effort_check        (from the directory above)
"""
import json
import time
from pathlib import Path

from claude_platform_v1.client import ClaudeError
from .client import MuseClient, load_config

HERE = Path(__file__).resolve().parent
EFFORTS = ('low', 'medium', 'high', 'max')
PUZZLES = {
    'residues': ('For how many integers n with 1 <= n <= 300 is n*n + 3*n + 5 divisible by 7 or by 11? '
                 'Reply with the number only.', '27'),
    'schedule': ('Five jobs take 7, 3, 9, 4 and 6 minutes. Two identical machines run them, each job on one machine '
                 'without interruption. What is the smallest possible time at which all jobs are finished? '
                 'Reply with the number only.', '15'),
}


def main():
    out_path = HERE / 'EFFORT_CHECK.json'
    if out_path.exists():
        raise SystemExit('EFFORT_CHECK.json exists; the check is written once')
    cfg = load_config()
    run = f'muse-effort-check-{time.strftime("%Y%m%d-%H%M%S")}'
    client = MuseClient(run_id=run, line='opus', budget_usd=1.0, max_requests=10, max_tokens=3_000_000,
                        max_seconds=900)
    rows = []
    for name, (question, answer) in PUZZLES.items():
        for effort in EFFORTS:
            body = dict(client._body([dict(role='user', content=question)], '', None), max_tokens=8000, stream=True,
                        service_tier=cfg['service_tier'])
            body['output_config'] = dict(effort=effort)
            row = dict(puzzle=name, effort=effort)
            try:
                reply = client._request('/messages', body, stream=True)
                usage = reply.receipt['usage']
                row.update(stop_reason=reply.message['stop_reason'], right=reply.text.strip() == answer,
                           output_tokens=usage['output_tokens'],
                           thinking_tokens=(usage.get('output_tokens_details') or {}).get('thinking_tokens'),
                           seconds=reply.receipt['elapsed_seconds'], booked_usd=reply.receipt['cost']['estimated_usd'])
            except ClaudeError as exc:
                row.update(error=exc.outcome, status=exc.status)
            rows.append(row)
    by_effort = {e: [r.get('thinking_tokens') for r in rows if r['effort'] == e] for e in EFFORTS}
    out = dict(schema='muse-effort-check/1', run_id=run, model=cfg['model'], profile_sha256=cfg['sha256'],
               cap=dict(usd=1.0, requests=10, seconds=900), rows=rows, thinking_tokens_by_effort=by_effort,
               booked_usd=round(sum(r.get('booked_usd') or 0 for r in rows), 6),
               utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    with open(out_path, 'x') as handle:
        json.dump(out, handle, ensure_ascii=False, indent=1)
        handle.write('\n')
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
