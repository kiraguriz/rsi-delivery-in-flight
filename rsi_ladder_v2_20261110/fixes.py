"""Changes made after a cell's lock: engineering fixes, and guards on cost that had to be widened. None changes the
definition of a whole block, the stopping rule or a judgment; one that changes LOCK.json says so (changes_the_lock).
Each is recorded in the LEG.json of every leg that runs with it, and in the cell's report."""
UNSENT_RETRY = 'luna_unsent_retry_v1_20261110'
RESEND = 'luna_resend_v1_20261111'
LEDGER_RELEASE = 'ledger_release_v1_20261110'          # what the resend books a failed request with
CAP_CLOSED = 'haiku_cap_closed_v1_20261111'
CURRICULUM_OUTPUT = 'original_curriculum_output_v1_20261111'
FIXES = (
    dict(date='2026-11-10', package=UNSENT_RETRY, cells={'low-sched': 2},      # the cell's first leg that runs with it
         what='A Luna request whose connection to the local CPA proxy is refused waits and connects again inside the '
              'same request (about ten minutes in all) instead of ending at once as not sent. Nothing is sent twice.',
         why='rsi-ladder-low-sched5 (leg 1 of low-sched) stopped in block 1 at 18:43 when the proxy\'s local port '
             'refused one connection; the port was open again within a minute. The request is booked rejected at '
             'zero cost; block 1 is not whole and stays as it is.'),
    dict(date='2026-11-10', package='rsi_ladder_v2_20261110', cells={'low-sched': 3}, changes_the_lock=True,
         what='Two guards on cost are wider: a cell may start 14 blocks instead of 11, and a leg stops after more '
              'than 24 positions ended with an unknown Luna request instead of 8. LOCK.json changes in cell.blocks_max, '
              'in the listed block orders and in the sentence on unknown endings; nothing else. The cell\'s limits '
              '(80 hours, $50, 50,000 requests, 800 million tokens), the definition of a whole block, the stopping '
              'rule (eight whole blocks) and every judgment are as locked.',
         why='Blocks 1 and 2 are not whole (a refused proxy connection; three requests answered by an upstream '
             'server error and one request cut at its 900-second deadline). At that evening\'s rate eleven blocks '
             'would not give eight whole ones, and a leg of two days would pass eight unknown positions and stop '
             'inside a block. Decided on 2026-11-10 at 20:48, before any score of the cell was read; whether a '
             'block is whole depends on infrastructure failures only.'),
    dict(date='2026-11-11', package=RESEND, cells={'low-sched': 4}, changes_the_lock=True,
         what='A Luna request that was sent and ended without a result is booked as failed at its reservation, its '
              'slot is freed at once, and it is sent again: at most three times, and at most once after a cut at its '
              '900-second deadline. Three kinds, told apart by the reply stream: the provider\'s error before any '
              'output of the model; a stream that broke; a request cut at its deadline. Such a request does not make '
              'a part unknown and its time stays in the part\'s time. In a part\'s tokens it counts at its input '
              'bound; the judgments are also computed with it at its input bound plus the output cap, and a token '
              'test passes only if it passes both ways. LOCK.json gains the entry resent_requests.',
         why='Six requests ended without a result in the cell\'s first three blocks and no block was whole. The user '
             'decided on 2026-11-10 ("一般都允许重发吧") and on 2026-11-11 ("那就重发") that they may be sent again '
             '(AGENTS.md, 研究底线). Applied from the next block boundary; no score of the cell had been read.'),
    dict(date='2026-11-10', package='rsi_ladder_v2_20261110', cells={'low-sched': 4}, changes_the_lock=True,
         what='The cell stops when every judged comparison has its pairs (8 for each primary comparison, 6 for the '
              'ablation) instead of at eight whole blocks. A finished block gives a comparison a pair when both of '
              'its parts are clean, which is how judge() has counted from the start. LOCK.json gains the entry '
              'stopping; the judgments, the definition of a clean part and the cell\'s limits are as locked.',
         why='The first three blocks are not whole. Block 3 lost one attempt of the round group, a part neither '
             'primary comparison uses; under the first rule it would have been replaced by a whole new block for '
             'nothing the primary needs. Decided on 2026-11-10 before any score of the cell was read; the stop '
             'still depends on infrastructure failures only.'),
    dict(date='2026-11-11', package='rsi_ladder_v2_20261110', cells={'low-sched': 4},
         what='The memory monitor reads this run\'s containers as its own. A task container that fills its own 2 GiB '
              'limit while the VM is healthy is then that position\'s own event (the command the model ran is killed '
              'and the position goes on), as in every round before the ladder, and no longer stops the leg; what a '
              'checker snapshot holds under its fixed limit is added back when the monitor reads the VM\'s available '
              'memory. A kill the container counters do not explain, an unhealthy VM, or real available memory under '
              '512 MiB still stop the leg. Each such kill is in PRESSURE_EVENTS.jsonl (task_cgroup_oom).',
         why='rsi-ladder-low-sched7 (leg 3) was stopped in block 3 on 2026-11-11 at 01:00, in the exams after the '
             'original\'s first phase: one exam\'s container reached its 2 GiB limit and one process in it was '
             'killed, with 7 GiB of the VM\'s 8 free. The monitor\'s rule for this case recognises a run\'s '
             'containers by the start of their names; the ladder\'s run names (rsi-ladder-...) never matched it, so '
             'the rule had not applied to any ladder run. Block 3 is not whole and stays as it is. No score of the '
             'cell had been read.'),
    dict(date='2026-11-11', package=CAP_CLOSED, cells={'low-sched': 5},
         what='A Haiku reply that ends at its output cap with every block closed is read as a cap cut, like one whose '
              'last block was left open: it executes nothing, the identical request is sent again, at most twice, and '
              'when every attempt is cut that position (or that phase of the original) ends with the known ending '
              'position_cap_truncated. The cut reply is a known result; its tokens, cost and time are booked and '
              'counted as before. Each one is in CAP_TRUNCATIONS.jsonl with the shape closed:<last block>.',
         why='rsi-ladder-low-sched8 (leg 4) stopped in block 4 on 2026-11-11 at 03:14, 150 seconds into the '
             'original\'s first phase: the curriculum\'s Haiku spent its whole 32,000-token cap thinking and gave no '
             'action. The rule of 2026-11-03 for cap cuts (used three times in this cell, each time with a second '
             'reply that was whole) recognises a cut by an open last block; this reply\'s only block had closed, '
             'so it was decoded as an action, which failed. Block 4 is not whole and stays as it is. No score of the '
             'cell had been read.'),
    dict(date='2026-11-11', package=CURRICULUM_OUTPUT, cells={'low-sched': 6}, changes_the_lock=True,
         what='The original\'s Curriculum is sent with the original\'s own output limit, 65,536 tokens '
              '(config/roles/curriculum.yaml), instead of the 32,000 every Haiku request of a lane carried. The '
              'checker\'s cap, the same in every arm, stays. Blocks from 9 on run this way. A primary comparison\'s '
              'pairs count towards the stop from block 9 on (eight each); the primary judgments and those against '
              'Phase 2 alone are computed over all blocks, as locked, and again over the blocks from 9 on, and a '
              'test passes only if it passes both times. The ablation is not affected. A cell may start 20 blocks '
              'instead of 14; its limits (80 hours, $50, 50,000 requests, 800 million tokens) are as locked. '
              'LOCK.json gains the entry original_defaults and changes in cell.blocks_max and the listed orders.',
         why='The 32,000 cap on the Curriculum was a difference from the original that its table of changes does not '
             'list and nobody intended: it came with the lane\'s Haiku settings of the earlier rounds, where Haiku '
             'was only a checker. Authoring a wave is one reply of 16,000 to 32,000 output tokens; nine of about '
             '240 Curriculum replies ended at the cap, each after about 140 seconds, and blocks 4 and 8 lost their '
             'original part to such cuts. Two pairs of the primary comparisons (blocks 5 and 7) were run under the '
             'cap; they stay in the judgment over all blocks, and the second judgment leaves them out. Decided on '
             '2026-11-11 at 17:50 from the public record, with leg 5 paused at the end of block 8; no score of the '
             'cell had been read.'),
)


def of(cell_id, leg):
    """The fixes a leg of a cell runs with (a cell not named in a fix runs with it from its first leg)."""
    return [dict(f, cells=dict(f['cells'])) for f in FIXES if leg >= f['cells'].get(cell_id, 1)]
