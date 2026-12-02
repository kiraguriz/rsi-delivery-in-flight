"""rsi_ladder_v2_20261110's review for version 3: the same command line, run on this package's protocol, collecting also
the three transport records version 3 adds (2026-11-15).

v2's review reads two transport records of a leg (connections tried again, requests without a result). Version 3's
runner writes three more, which v2's review never read, so v3-low-sched's locked review lacks them (its results folder
holds them in TRANSPORT_SUPPLEMENT.zh-CN.md, written after the lock). From now on each process in the review carries
them, counted by kind and by block and part: Luna replies without a tool call, Luna replies cut short and sent again,
Haiku requests sent again after an explicit server error. Nothing else of the review changes.

    python -m rsi_ladder_v3_20261113.review --show
    python -m rsi_ladder_v3_20261113.review --lock --out <folder> --comment <text>
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from . import protocol  # noqa: F401  (importing this package binds v2's modules to its protocol)
from rsi_ladder_v2_20261110 import review as v2

V3_RECORDS = dict(without_tool_call='LUNA_WITHOUT_TOOL_CALL.jsonl', incomplete_resends='LUNA_INCOMPLETE_RESENDS.jsonl',
                  haiku_error_resends='HAIKU_ERROR_RESENDS.jsonl')
WHERE = re.compile(r'^b(?P<block>\d+)-(?P<part>[a-z0-9]+)')
LOCKED_COLLECT = v2.collect


def records(root):
    """{record: {count, by: [{block, part, count}]}} for one leg's three version-3 transport records."""
    out = {}
    for name, filename in V3_RECORDS.items():
        path = Path(root) / 'transport' / filename
        lines = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
        where = Counter()
        for e in lines:
            m = WHERE.match(str(e.get('position') or e.get('lane') or ''))
            where[(int(m['block']), m['part']) if m else (None, str(e.get('position') or e.get('lane')))] += 1
        out[name] = dict(count=len(lines), by=[dict(block=b, part=p, count=n) for (b, p), n in
                                               sorted(where.items(), key=lambda x: (x[0][0] is None, x[0]))])
    return out


def collect(roots=None):
    value = LOCKED_COLLECT(roots)
    by_name = {Path(root).name: root for root in v2.legs(roots).values()}
    for process in value['processes']:
        process['v3_transport'] = records(by_name[process['process']])
    return value


v2.collect = collect                                          # v2's lock and --show read these too
v2.FILES = v2.FILES + '; transport/' + ', transport/'.join(V3_RECORDS.values())

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--comment', default='')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.lock and args.out:
        value = v2.lock(args.comment, args.out)
    elif args.show:
        value = collect()
        value['summary'] = v2.summary(value)
    else:
        parser.error('Use --show, or --lock with --out and --comment')
    print(json.dumps({k: value[k] for k in ('processes', 'blocks', 'phases', 'groups', 'summary')},
                     ensure_ascii=False, indent=1, default=str))
