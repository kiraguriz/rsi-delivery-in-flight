"""A screen cell's public record over all its legs, locked before any score is read: rsi_ladder_v2_20261110's review.py,
unchanged, on this package's protocol (BLINE_CELL names the cell). Opens the same files as v2's review; names no score
file.

    BLINE_CELL=s3-low-pmars python -m task_screen_bline_v2b_20261119.review --lock --out <result dir>/<cell> --comment '...'
"""
import argparse
import json
from pathlib import Path

from . import bind

c = bind()
from rsi_ladder_v2_20261110 import review as v2               # noqa: E402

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
