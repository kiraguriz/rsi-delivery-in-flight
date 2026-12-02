"""Independent reconstruction using only allowlisted public runtime files."""
import hashlib
import json
import random
import statistics as st
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

repo = Path('/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement')
package = repo / 'rsi_eline_v1_20261127'
reviews = repo / 'rsi_eline_result_v1_20261127'
root = Path('/Volumes/Apple/ResearchRuntime/eline-v1')


def read(path):
    return json.loads(path.read_text())


def lines(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(cell, f, seed):
    s = read(f)
    gid = f.parent.name
    assert (s['cell'], s['group']) == (cell, gid)
    label = f'{seed}/split/{gid}'
    rng = random.Random(label)
    order = sorted(s['starts'], key=lambda p: int(p.rsplit('a', 1)[1]))
    assert order == s['in_flight'] and label == s['seed_label']
    # Unroll descending Fisher-Yates separately from plan.draw.
    for end in range(len(order) - 1, 0, -1):
        other = rng.randrange(end + 1)
        order[other], order[end] = order[end], order[other]
    coin = rng.random() < .5
    k = (len(order) + int(coin)) // 2
    assert [order, coin, sorted(order[:k]), sorted(order[k:])] == [
        s[key] for key in ('order', 'coin', 'deliver', 'withhold')]
    return s


def locked(run, review, splits):
    times = defaultdict(list)
    ends, receipts, whole = Counter(), Counter(), Counter()
    npos = late = early_end = edges = logs = early_inputs = 0
    sizes = []
    rp = {row['id']: row for row in review['rows']}
    for g in review['groups']:
        name = g['group']
        folder = run / 'groups' / name
        record = read(folder / 'GROUP.json')
        split = splits.get(name)
        assert split == g['split'] and g['clean']
        ready = split['ready_epoch'] if split else None
        board = [r for r in lines(folder / 'BOARD.jsonl') if r['kind'] in ('split', 'note_ready')]
        peers = {p['id']: p for p in g['peers']}
        if split:
            assert [r['kind'] for r in board] == ['note_ready', 'split']
            assert all(board[1][k] == split[k] for k in ['group','coin','ready_epoch','order','deliver','withhold'])
            assert board[0]['ready_epoch'] == ready == record['note']['ready_epoch']
            assert board[0]['sha256'] == record['note']['sha256']
            sizes.append(len(split['in_flight']))
            assert set(peers) == set(split['in_flight'])
        else:
            assert not board and not record['note'] and not peers
        for rid in record['positions']:
            pos = run / 'positions' / rid
            start = read(pos / 'START.json')['epoch']
            end_lock = read(pos / 'PUBLIC_LOCK.json')
            seal = read(run / 'position_locks' / rid / 'PUBLIC_LOCK.json')
            assert seal['delivery_sha256'] == sha(pos / 'DELIVERY.jsonl')
            assert seal['public_lock_sha256'] == sha(pos / 'PUBLIC_LOCK.json')
            status, end = end_lock['outcome']['actor_status'], end_lock['ended_epoch']
            registered = record['starts'][rid]
            assert end == record['actor_ends'][rid]['epoch']
            assert (rp[rid]['actor_status'], rp[rid]['end_epoch'], rp[rid]['start_epoch']) == (status, end, start)
            entries = lines(pos / 'DELIVERY.jsonl')
            first_seen = []
            for i, entry in enumerate(entries):
                visible = bool(split and rid not in split['withhold'] and entry['epoch'] >= ready)
                assert entry['visible_note_hashes'] == ([record['note']['sha256']] if visible else [])
                assert not entry['early_items']
                if visible and not first_seen:
                    first_seen.append(i)
                assert entry['first_injection'] == (first_seen == [i])
            actual = (pos / 'DELIVERED.json').is_file()
            assert actual == bool(first_seen) == seal['note_delivered'] == rp[rid]['received']
            if actual:
                received = read(pos / 'DELIVERED.json')
                assert received['epoch'] == entries[first_seen[0]]['epoch']
                assert received['request_ordinal'] == first_seen[0]+1
                assert received['note_sha256'] == record['note']['sha256']
            whole[status] += 1
            npos += 1
            logs += len(entries)
            if split and registered <= ready <= end:
                assert rid in peers
            if split and registered > ready:
                assert rid not in peers and first_seen == [0]
                late += 1
            if rid in peers:
                pp = peers[rid]
                arm = 'deliver' if rid in split['deliver'] else 'withhold'
                assert split['starts'][rid] == registered <= ready
                assert (pp['arm'], pp['actor_status'], pp['remaining_seconds'], pp['received']) == (
                    arm, status, max(0, end-ready), actual)
                assert (end < ready) == pp['ended_before_ready']
                assert pp['requests_after_ready'] == sum(e['epoch'] >= ready for e in entries)
                if actual:
                    assert pp['received_after_seconds'] == received['epoch']-ready
                times[arm].append(end-ready)
                ends[arm, status] += 1
                receipts[arm] += actual
                early_end += end < ready
                edges += min(abs(end-ready), abs(registered-ready)) <= 2
                early_inputs += entries[0]['epoch'] >= ready
    for arm, values in times.items():
        print(arm, len(values), 'mean/median', round(st.mean(values), 6), round(st.median(values), 6))
    print('endings', dict(ends), 'receipts', dict(receipts), 'total', dict(whole))
    print('positions/logs/late/ended_before/2s/no_input_before_ready', npos, logs, late, early_end, edges, early_inputs,
          'roster_sizes', dict(Counter(sizes)))
    assert sorted(sizes) == sorted(g['in_flight_count'] for g in review['groups'] if g['has_note'])
    su = review['summary']
    assert [len(review['groups']),len(splits),sum(sizes),len(times['deliver']),len(times['withhold']),npos] == [
        su[k] for k in ('clean_groups','note_groups','randomized_peers','deliver','withhold','positions')]
    sched = lines(run / 'SCHEDULE.jsonl')
    print('distinct graded markers',len({e['position'] for e in sched if e['kind']=='graded'}))
    note_replies = Counter()
    for gid in splits:
        gnotes = run / 'notes' / gid
        assert read(gnotes / 'NOTE_LOCK.json')['note_sha256'] == read(run/'groups'/gid/'GROUP.json')['note']['sha256']
        note_replies[len(list((gnotes/'writer').glob('*/PUBLIC_INPUT.json')))] += 1
    group5 = read(run/'groups'/'b05-sp'/'GROUP.json') if run.name.endswith('sched-1') else {}
    if group5:
        assert group5['source'] is None and all(a['status']=='stopped' for a in group5['actor_ends'].values())
    rejects = lines(run/'transport'/'STOP_REFUSALS.jsonl') if (run/'transport'/'STOP_REFUSALS.jsonl').exists() else []
    print('valid note reply counts', dict(note_replies),'refusals',len(rejects))


print('snapshot', datetime.now().astimezone().isoformat())
for cell in ('e1-low-sched','e1-low-eig','e1-low-chess'):
    lockfile = package / f'LOCK.{cell}.json'
    lock = read(lockfile)
    auth = read(package / f'AUTHORIZATION.{cell}.json')
    assert auth['cell_limits'] == dict(lock['limits'], work_seconds=lock['work_seconds'])
    for run in sorted(root.glob('rsi-eline1-'+cell+'-[0-9]*')):
        if not run.name.rsplit('-', 1)[1].isdecimal() or not run.is_dir():
            continue
        ws = read(run / 'WORK_START.json')
        assert ws['authorization'] == auth and ws['lock_sha256'] == sha(lockfile)
        files = sorted((run/'groups').glob('b*-sp/SPLIT.json'))
        splits = {f.parent.name: replay(cell, f, lock['cell']['seed']) for f in files}
        print(cell, 'matching split files',len(splits),list(splits), 'peers',sum(len(s['order']) for s in splits.values()))
        path = reviews / cell / 'PUBLIC_REVIEW.json'
        if path.exists():
            locked(run, read(path), splits)
