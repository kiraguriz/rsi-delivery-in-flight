"""A B-line cell's public record over all its legs, locked before any score is read: rsi_ladder_v2_20261110's
review.py, unchanged, on this package's protocol (BLINE_CELL names the cell), with one name added. The pilot review's
pattern for a position's folder knows rd, of and lv; without nw the new_only group's attempts would be left out of
the record without a word. Opens the same files as v2's review; names no score file.

    BLINE_CELL=b1-low-eig python -m rsi_bline_v1_20261114.review --lock --out <result dir> --comment '...'
"""
import argparse
import json
import re
from pathlib import Path

from . import bind

c = bind()
import rsi_ladder_v1_pilot_review_20261110 as pilot_review                 # noqa: E402
from rsi_ladder_v1_pilot_review_20261110 import review as pilot_rows       # noqa: E402
from rsi_ladder_v2_20261110 import review as v2                           # noqa: E402

POSITION = re.compile(r'^b(?P<block>\d\d)-(?P<part>none|phase1|phase2|of|lv|rd|nw)-(?P<kind>[ae])(?P<n>\d+)$')
pilot_review.POSITION = pilot_rows.POSITION = v2.POSITION = POSITION
NAME, collect, summary, lock = v2.NAME, v2.collect, v2.summary, v2.lock

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lock', action='store_true')
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--comment', default='')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.lock and args.out:
        value = lock(args.comment, args.out)
    elif args.show:
        value = collect()
        value['summary'] = summary(value)
    else:
        parser.error('Use --show, or --lock with --out and --comment')
    print(json.dumps({k: value[k] for k in ('processes', 'blocks', 'groups', 'summary')},
                     ensure_ascii=False, indent=1, default=str))
