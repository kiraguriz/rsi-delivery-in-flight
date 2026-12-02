"""The locked rule's outcome from native scores, over every attempt of this run; the rest is descriptive.

Each attempt's public review must be locked first, so no public figure can depend on a score.
"""
import json
from pathlib import Path
import statistics
from opus_hybrid_calibration_20261102.financial_audit import audit
from opus_sparql_note_v1_20261105.analyze import jsonl
from rsiagent_return_v3.records import save, utc
from . import protocol as p
from .review import LOCK
MIB = 1024**2


def roots():
    return sorted((x for x in p.OUT_ROOT.glob('opus-effort-screen*') if x.is_dir() and not x.name.endswith('-admission')
                   and (x/'WORK_START.json').exists()), key=lambda x: int(x.name.rpartition('screen')[2]))


def scored_row(root, public):
    folder = root/'positions'/public['id']
    reward = p.read(folder/'RESULT.json')['reward'] if (folder/'RESULT.json').exists() else None
    own_end = [n for n in ('INTERRUPTED_UNKNOWN', 'INTERRUPTED_DOCKER', 'GRADE_FAILED') if (folder/(n+'.json')).exists()]
    return dict(public, reward=reward, ended_unscored=own_end,
                cut_off_by_run_stop=public['started'] and reward is None and not own_end,
                graded_as_is=(folder/'INTERRUPTED_KNOWN.json').exists())


def median(rows, key):
    values = [r[key] for r in rows if r.get(key) is not None]
    return round(statistics.median(values), 1) if values else None


def checker_passed(row):
    verdicts = row.get('checker_verdicts') or []
    return bool(verdicts) and verdicts[-1] == 'pass'


def cells_of(rows):
    out = {}
    for e in p.EFFORTS:
        out[e] = {}
        for t in p.TASKS:
            group = [r for r in rows if r['task'] == t and r['effort'] == e and r['started']]
            scored = [r for r in group if r['reward'] in (0, 1)]
            successes = sum(r['reward'] == 1 for r in scored)
            out[e][t] = dict(started=len(group), scored=len(scored), successes=successes, rewards=[r['reward'] for r in group],
                cls=p.cell_class(len(scored), successes), unscored=[r['id'] for r in group if r['reward'] is None],
                checker_passed=sum(checker_passed(r) for r in group),
                native_pass_checker_not=sum(r['reward'] == 1 and not checker_passed(r) for r in group),
                checker_pass_native_fail=sum(r['reward'] == 0 and checker_passed(r) for r in group),
                actor_status=[r.get('actor_status') for r in group],
                median_actor_seconds=median(scored, 'actor_seconds'), median_active_seconds=median(scored, 'active_seconds'),
                median_window_seconds=median(scored, 'experience_window_seconds'),
                median_first_check_seconds=median(scored, 'first_check_seconds'),
                stop_refusals=sum(r.get('stop_refusals') or 0 for r in group), flagged=[r['id'] for r in group if r.get('flags')])
    return out


def with_checker_fallback(rows):
    """What the outcome would be if a position with no native score counted by its checker verdict (never used by the rule)."""
    changed = [dict(r, reward=1 if checker_passed(r) else 0) if r['started'] and r['reward'] is None else r for r in rows]
    return p.decision({e: {t: (v['scored'], v['successes']) for t, v in c.items()} for e, c in cells_of(changed).items()})


def effort_echo(root):
    """Per effort asked for: how many responses echoed it, and how much of the output was reasoning. Luna requests only."""
    out = {}
    for folder in sorted((root/'transport/luna/requests').glob('*')):
        ask, got = folder/'HTTP_REQUEST.json', folder/'RECEIPT.json'
        if not ask.exists() or not got.exists():
            continue
        asked = (p.read(ask).get('reasoning') or {}).get('effort')
        reply = p.read(got)
        usage = reply.get('usage') or {}
        row = out.setdefault(asked, dict(responses=0, echoed=0, output_tokens=0, reasoning_tokens=0))
        row['responses'] += 1
        row['echoed'] += (reply.get('reasoning') or {}).get('effort') == asked
        row['output_tokens'] += usage.get('output_tokens') or 0
        row['reasoning_tokens'] += (usage.get('output_tokens_details') or {}).get('reasoning_tokens') or 0
    return out


def pressure(root):
    rows = jsonl(root/'PRESSURE_EVENTS.jsonl')
    rates = [x for x in (r['state'].get('swap_IO_MiB_per_s') for r in rows) if x is not None]
    available = [r['frame']['guest']['meminfo_kB']['MemAvailable'] for r in rows if r['frame'].get('guest', {}).get('valid')]
    modes = {}
    for r in rows:
        modes[r['state']['mode']] = modes.get(r['state']['mode'], 0)+1
    return dict(samples=len(rows), modes=modes, swap_above_32=sum(x > 32 for x in rates), swap_max_MiBps=round(max(rates), 1) if rates else None,
        vm_available_min_mib=round(min(available)*1024/MIB) if available else None,
        local_oom_samples=sum(bool((r['frame'].get('task_cgroup_oom') or {}).get('container_ids')) for r in rows))


def main():
    rows, attempts = [], []
    for root in roots():
        if p.read(root/'STATUS.json')['stage'] not in ('completed', 'stopped_requires_review'):
            raise RuntimeError('Only analyze after the run ends: '+root.name)
        if not (root/LOCK).exists() or p.read(root/LOCK).get('scores_read') is not False:
            raise RuntimeError('Lock the public review before reading any score: '+root.name)
        rows += [scored_row(root, r) for r in p.read(root/LOCK)['rows']]
        finance = audit(root.name)
        terminal, cleanup = p.read(root/'TERMINAL.json'), p.read(root/'CLEANUP.json')
        attempts.append(dict(run_id=root.name, failure=terminal['failure'], cleanup_passed=cleanup['passed'], elapsed_seconds=cleanup['elapsed_seconds'],
            result={k: len(v) for k, v in terminal['result'].items()}, unstarted=terminal['unstarted'],
            effort_echo=effort_echo(root), pressure=pressure(root), known_tokens=finance['known_tokens'],
            actor_stops=len(jsonl(root/'transport/ACTOR_STOPS.jsonl')), stop_refusals=len(jsonl(root/'transport/STOP_REFUSALS.jsonl')),
            cap_truncations=len(jsonl(root/'transport/CAP_TRUNCATIONS.jsonl')), cpa_refusals=len(jsonl(root/'transport/CPA_REFUSALS.jsonl')),
            luna_recoveries=len(jsonl(root/'transport/LUNA_RECOVERIES.jsonl')), observation_trims=len(jsonl(root/'transport/OBSERVATION_TRIMS.jsonl')),
            unresolved={k: v['states'] for k, v in finance['providers'].items()}))
    cells = cells_of(rows)
    outcome = p.decision({e: {t: (v['scored'], v['successes']) for t, v in c.items()} for e, c in cells.items()})
    result = dict(utc=utc(), lock_sha256=p.sha(p.HERE/'LOCK.json'), outcome=outcome, cells=cells, attempts=attempts,
        with_checker_fallback=with_checker_fallback(rows), high_baseline=p.HIGH_BASELINE, rows=rows)
    save(p.OUT_ROOT/'ANALYSIS.json', result)
    print(json.dumps(dict(outcome=outcome, cells={e: {t: f"{v['successes']}/{v['scored']}" for t, v in c.items()} for e, c in cells.items()}), ensure_ascii=False, indent=0))


if __name__ == '__main__':
    main()
