"""v13: one run is a campaign of blocks (PREREGISTRATION_ADDENDUM_4.zh-CN.md; user: "开始准备", to running the formal
experiment with no new block after 10 hours).

The pre-registered blocks run in their order, one at a time, each through pilot.run in a directory of its own
(<run>/blocks/<run id>-bNN): a block's records are those of a v12 run of it, its requests under its own requests/
(each lane of a block is a transport view writing there, its name prefixed with the block so no conversation crosses
blocks). After each block, its implementation check (analyze.block, which opens no score; only whether the block is
valid is kept here): a void block means the code is wrong (PREREGISTRATION "实现检查"), and the campaign stops for
review. After the INTERIM_BLOCK-th valid block, analyze.interim: stop or continue, nothing else. The campaign ends
with PRIMARY_BLOCKS valid blocks, at the interim rule, when no pre-registered block is left, or at the time rule: no
block starts once CAMPAIGN_NEW_BLOCK_SECONDS have passed since the campaign's first run started; the block running
then runs to its end.

A stop or an exception inside a block ends the run as it ends a v12 run (pilot.Stopped, BlockIncomplete, ...). A later
run continues the campaign (resume: every earlier run of it): the blocks it ended are carried, the block it cut
continues through pilot.run's own resume (its directories in every earlier run), and the clock is the first run's.
CAMPAIGN.json and CAMPAIGN_STATUS.json carry states only: no token by arm, no score.
"""
import json
import time
from pathlib import Path

from rsiagent_return_v3.records import claim, save, utc
from . import analyze, pilot, protocol, tb2

RUNNER = 'rsi_share_v15'


def block_dir(output, run_id, number):
    return Path(output) / 'blocks' / f'{run_id}-b{number:02d}'


def block_lanes(make_lane, root, number):
    """The run's lane factory for one block: each lane's transport view records under the block's directory."""
    def make(name):
        lane = make_lane(f'b{number:02d}/{name}')
        lane.backend.output = Path(root)
        return lane
    return make


def earlier(resume):
    """What earlier runs of the campaign did: the first run's start, each block's directories, the blocks ended."""
    found = dict(origin=None, dirs={}, ended={}, runs=[])
    for run in resume or ():
        run = Path(run)
        record = json.loads((run / 'CAMPAIGN.json').read_text())
        if record.get('runner') not in protocol.RUNNERS:
            raise RuntimeError(f'{run} is not a campaign run of {RUNNER}')
        found['runs'].append(str(run))
        found['origin'] = record['origin'] if found['origin'] is None else min(found['origin'], record['origin'])
        for root in sorted((run / 'blocks').glob('*-b[0-9][0-9]')) if (run / 'blocks').is_dir() else ():
            found['dirs'].setdefault(int(root.name[-2:]), []).append(root)
        status = run / 'CAMPAIGN_STATUS.json'
        for row in json.loads(status.read_text())['blocks'] if status.is_file() else ():
            if row['state'] == 'void':
                raise RuntimeError(f'block {row["block"]} of {run} is void: its fix is a new version, not a '
                                   'continuation')
            if row['state'] == 'valid':
                found['ended'][row['block']] = row['state']
    return found


def run(output, *, run_id, factory, make_lane, estimator, grader=tb2.grade, resume=(), stopping=lambda: False,
        clock=time.time, pilot_run=None):
    """The campaign; returns its report (states only). pilot_run: pilot.run, replaced only in tests."""
    pilot_run = pilot_run or pilot.run
    output = Path(output)
    prior = earlier(resume)
    origin = prior['origin'] if prior['origin'] is not None else clock()
    claim(output / 'CAMPAIGN.json', dict(
        utc=utc(), runner=RUNNER, run_id=run_id, origin=origin, resume_from=prior['runs'],
        resume_from_ids=[Path(r).name for r in prior['runs']], blocks=sorted(protocol.BLOCKS),
        primary_blocks=protocol.PRIMARY_BLOCKS, interim_block=protocol.INTERIM_BLOCK,
        new_block_seconds=protocol.CAMPAIGN_NEW_BLOCK_SECONDS,
        preregistration_addendum=['rsi_share_v15/PREREGISTRATION_ADDENDUM_4.zh-CN.md',
                                  'rsi_share_v15/PREREGISTRATION_ADDENDUM_5.zh-CN.md',
                                  'rsi_share_v15/PREREGISTRATION_V15.zh-CN.md']))
    rows = [dict(block=number, state='valid', carried_over=True) for number in sorted(prior['ended'])]
    specs = [(number, prior['dirs'][number]) for number in sorted(prior['ended'])]
    status = output / 'CAMPAIGN_STATUS.json'
    state = dict(interim=None, ended=None)

    def record():
        save(status, dict(utc=utc(), origin=origin, blocks=rows, valid_blocks=len(specs), **state))

    def valid():
        return len(specs)

    for number in sorted(protocol.BLOCKS):
        if number in prior['ended']:
            continue
        if valid() >= protocol.PRIMARY_BLOCKS:
            state['ended'] = 'primary_blocks'
            break
        started_before = number in prior['dirs']
        if not started_before and clock() - origin >= protocol.CAMPAIGN_NEW_BLOCK_SECONDS:
            state['ended'] = 'time'
            break
        pilot.checkpoint(stopping)
        root = block_dir(output, run_id, number)
        root.mkdir(parents=True)
        row = dict(block=number, dir=str(root), state='running', started_utc=utc(), continues=started_before)
        rows.append(row)
        record()
        try:
            pilot_run(root, block=number, factory=factory, make_lane=block_lanes(make_lane, root, number),
                      estimator=estimator, grader=grader, resume=prior['dirs'].get(number, []), stopping=stopping)
        except BaseException as exc:
            row.update(state='stopped' if stopping() else 'interrupted', error=f'{type(exc).__name__}: {exc}',
                       ended_utc=utc())
            record()
            raise
        runs = prior['dirs'].get(number, []) + [root]
        try:
            checked = analyze.block(number, runs)
        except BaseException as exc:
            row.update(state='check_failed', error=f'{type(exc).__name__}: {exc}', ended_utc=utc())
            record()
            raise
        row.update(state='valid' if checked['valid'] else 'void', ended_utc=utc(),
                   implementation_ok={k: v['ok'] for k, v in checked.get('implementation', {}).items()},
                   exams_ended=checked.get('exams_ended'))
        if not checked['valid']:
            state['ended'] = 'void_block'
            record()
            raise RuntimeError(f'block {number} is void (implementation check); the campaign stops for review')
        specs.append((number, runs))
        if valid() == protocol.INTERIM_BLOCK:
            decision = analyze.interim(specs)
            state['interim'] = dict(after_block=number, stop=decision['stop'])
            if decision['stop']:
                state['ended'] = 'interim_rule'
                record()
                break
        record()
    else:
        state['ended'] = 'primary_blocks' if valid() >= protocol.PRIMARY_BLOCKS else 'blocks_exhausted'
    record()
    report = dict(utc=utc(), runner=RUNNER, mode='campaign', run_id=run_id, origin=origin,
                  blocks=[{k: r[k] for k in ('block', 'state') if k in r} for r in rows],
                  valid_blocks=valid(), ended=state['ended'], interim=state['interim'], scores_in_this_file=False,
                  final_analysis=[{'block': number, 'runs': [str(r) for r in runs]} for number, runs in specs])
    claim(output / 'REPORT.json', report)
    return report
