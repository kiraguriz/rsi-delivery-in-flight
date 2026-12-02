"""Public adoption review: the locked effective markers in public Actor programs, M vs N, judged by the fixed table.

opus-sched-note2's review, unchanged except that the note's query overlap is reported instead of the scheduler's
parameter check. Run after the run terminates and before any score is read. Opens only NOTE.json, NOTE_LOCK.json, and
each position's START.json, DELIVERY.jsonl and actor/iter_*/program.*; never RESULT.json, grading/ or a verifier's
files. The table (protocol.ADOPTED_* and NOT_ADOPTED_MARKERS_MIN, also locked in NOTE_LOCK.json) gives adopted,
not_adopted, unclear or cannot_tell; --lock writes the review once, with the reviewer's own comment quoted beside it.
"""
import argparse
import json
from pathlib import Path
from . import protocol as p
from .writer import present
from rsiagent_return_v3.records import claim, utc


def programs(folder):
    return sorted(Path(folder, 'actor').glob('iter_*/program.*'))


def judge(per_marker, started, table):
    """The fixed decision table over the effective markers' M and N counts."""
    if not per_marker:
        return 'cannot_tell'
    def share(x, arm):
        return x[arm]/started[arm] if started[arm] else 0.
    if any(share(x, 'M') >= table['adopted_m_share']-1e-9 and share(x, 'N') <= table['adopted_n_share']+1e-9
           for x in per_marker):
        return 'adopted'
    if (len(per_marker) >= table['not_adopted_markers_min']
            and all(share(x, 'M') <= table['adopted_n_share']+1e-9 for x in per_marker)):
        return 'not_adopted'
    return 'unclear'


def review(root=None):
    root = Path(root or p.OUTPUT)
    lock, note = p.read(root/'NOTE_LOCK.json'), p.read(root/'NOTE.json')['sha256']
    if lock['note_sha256'] != note:
        raise RuntimeError('The locked note and the delivered note differ')
    markers = [m for m in lock['markers'] if m['effective']]
    rows = []
    for pos in p.positions():
        folder = root/'positions'/pos['id']
        texts = [(prog.parent.name, prog.read_text(errors='replace')) for prog in programs(folder)]
        delivery = [json.loads(x) for x in (folder/'DELIVERY.jsonl').read_text().splitlines()] \
            if (folder/'DELIVERY.jsonl').exists() else []
        hits = []
        for m in markers:
            found = [it for it, text in texts if present(m, text)]
            hits.append(dict(present=bool(found), first=found[0] if found else None, iterations=len(found)))
        rows.append(dict(position=pos['id'], arm=pos['arm'], pair=pos['pair'], started=(folder/'START.json').exists(),
            programs=len(texts), note_on_first_request=bool(delivery) and delivery[0].get('visible_note_hashes') == [note]
            and delivery[0].get('first_injection') is True, any_marker=any(h['present'] for h in hits), markers=hits))
    started = {a: sum(r['started'] for r in rows if r['arm'] == a) for a in ('M', 'N')}
    per_marker = [dict(marker=m['shown'], kind=m['kind'], baseline_attempts=m['baseline_attempts'],
                       **{a: sum(r['markers'][i]['present'] for r in rows if r['arm'] == a) for a in ('M', 'N')})
                  for i, m in enumerate(markers)]
    counts = {a: dict(positions=started[a],
                      note_on_first_request=sum(r['note_on_first_request'] for r in rows if r['arm'] == a),
                      any_marker=sum(r['any_marker'] for r in rows if r['arm'] == a)) for a in ('M', 'N')}
    return dict(verdict=judge(per_marker, started, lock['table']), per_marker=per_marker, counts=counts,
                ineffective=[m['shown'] for m in lock['markers'] if not m['effective']],
                query_overlap=lock['query_overlap'], note_sha256=note, rows=rows)


def main(lock, comment):
    if not (p.OUTPUT/'TERMINAL.json').exists():
        raise RuntimeError('Review only after the finite run terminates')
    value = review()
    if lock:
        if not comment.strip():
            raise ValueError('Quote the reviewer comment')
        claim(p.OUTPUT/'PUBLIC_ADOPTION_REVIEW.json', dict(utc=utc(), scores_read=False, reviewer_comment=comment,
            files_opened='NOTE.json, NOTE_LOCK.json, START.json, DELIVERY.jsonl and actor/iter_*/program.* only',
            **value))
    print(json.dumps({k: value[k] for k in ('verdict', 'per_marker', 'counts')} if lock else value,
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--comment', default='')
    args = parser.parse_args()
    main(args.lock, args.comment)
