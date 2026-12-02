"""Blocks one after the other; in each block its two groups one after the other (protocol.ORDERS); in a group at most four
Actors at once.

A position's slot is free as soon as its Actor ends (positions.NotePositions tells the group); its public lock and native
grading follow outside the slot (one grading at a time, each candidate graded twice). L: a slot is refilled at once (after
the stagger); the group's first attempt whose Actor ends done is the source, and the writer runs in the background; its note
goes onto the group's board. R: the first four run as a round; when all four have ended the writer runs on the first of them
that ended done, and only then do the next four start. Position failures are handled as in opus-sched-timing1 (an unknown
Luna request, a Docker failure on its own container or a failed grader ends only that position; known interruptions are graded
as is). A position's lock checks the board: no request before the note was ready carried it, the first request at or after it
did, and every later one too.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from opus_effort_screen_v1_20261106.campaign import chain, docker_failure, kill_active, KNOWN, KINDS
from opus_hard_screen_v7_20261104 import cpa_refusal
from opus_hard_screen_v7_20261104.campaign import settle_position
from opus_git_static_v6_20261103.campaign import close_position
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_static_value_20261102.lifecycle import unresolved
from rsiagent_return_v3.records import claim, event, sha, utc
from rsi_share_v33 import tb2
from shared_nrp_v1_49.shutdown import StopRequested
from . import protocol as p
from . import writer as note_writer
from .positions import Board, NotePositions

GRADE_LOCK = threading.Lock()


def usable(runtime):
    return runtime.deadline-p.FINAL_MARGIN_SECONDS


def stopping(runtime, exc):
    return (runtime.stop.is_set() or time.time() >= usable(runtime)
            or any(isinstance(e, StopRequested) for e in chain(exc)))


def lock_position(runtime, row, positions):
    root = runtime.root/'positions'/row['id']
    public = p.read(root/'PUBLIC_LOCK.json')
    if public.get('scores_read') is not False:
        raise RuntimeError('Public lock must precede native score')
    entries = [json.loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
    if not entries:
        raise RuntimeError('No Actor request was logged')
    note = positions.boards[row['group']].get()
    sent = [i for i, x in enumerate(entries) if x.get('first_injection')]
    if note is None:
        ok = not sent and all(x['visible_note_hashes'] == [] for x in entries)
    else:
        ready, h = note['ready_epoch'], [note['sha256']]
        if sent:
            k = sent[0]
            ok = (len(sent) == 1 and entries[k]['epoch'] >= ready
                  and all(x['visible_note_hashes'] == [] and x['epoch'] < ready for x in entries[:k])
                  and all(x['visible_note_hashes'] == h for x in entries[k:]))
        else:
            ok = all(x['visible_note_hashes'] == [] and x['epoch'] < ready for x in entries)
    if not ok or bool(sent) != (root/'DELIVERED.json').exists():
        raise RuntimeError('Group note not delivered consistently')
    for name, digest in public['public_artifacts'].items():
        if sha(root/'actor'/name) != digest:
            raise RuntimeError('Public file changed before score')
    decisions = root/'DECISIONS.jsonl'
    value = dict(utc=utc(), scores_read=False, position=row['id'], task=row['task'], arm=row['arm'], block=row['block'],
        group=row['group'], k=row['k'], public_lock_sha256=sha(root/'PUBLIC_LOCK.json'), delivery_sha256=sha(root/'DELIVERY.jsonl'),
        decisions_sha256=sha(decisions) if decisions.exists() else None, note_delivered=bool(sent),
        candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'), unresolved=unresolved(runtime))
    claim(runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json', value)
    return value


def one_grade(runtime, row, positions, folder):
    root = runtime.root/'positions'/row['id']
    spec = p.task(row['task'])
    left = int(usable(runtime)-time.time())
    if left < 60:
        raise RuntimeError('No time left for grading')
    verifier = dict(spec['metadata']['verifier'], timeout_sec=min(spec['metadata']['verifier']['timeout_sec'], left))
    score = tb2.grade(positions.vms[row['id']], root/folder, root/'PUBLIC_LOCK.json',
                      dict(spec, metadata=dict(spec['metadata'], verifier=verifier)))
    reward = (score.get('rewards') or {}).get('reward')
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise RuntimeError('Missing original binary reward')
    return reward


def native_grade(runtime, row, positions):
    """Under the run's one grading lock: the native score, then a second grading of the same candidate (reported only)."""
    root = runtime.root/'positions'/row['id']
    lock = runtime.root/'position_locks'/row['id']/'PUBLIC_LOCK.json'
    if p.read(lock)['scores_read'] is not False:
        raise RuntimeError('Score before position lock')
    with GRADE_LOCK:
        waited = time.time()
        reward = one_grade(runtime, row, positions, 'grading')
        claim(root/'RESULT.json', dict(row=row, utc=utc(), reward=reward, native_original_candidate=True,
            position_pregrade_lock_sha256=sha(lock), candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
        try:
            second = one_grade(runtime, row, positions, 'grading2')
            claim(root/'RESULT2.json', dict(utc=utc(), reward=second, same_container_after_first=True, reported_only=True))
        except Exception as exc:
            if stopping(runtime, exc):
                raise
            claim(root/'GRADE2_FAILED.json', dict(utc=utc(), error=type(exc).__name__, detail=str(exc)[:300],
                                                  reported_only=True))
        event(runtime.root/'SCHEDULE.jsonl', 'graded', position=row['id'], seconds=round(time.time()-waited, 1),
              epoch=time.time())
    return reward


def pressure_hard(runtime):
    try:
        return p.read(runtime.root/'PRESSURE.json').get('mode') == 'hard'
    except (OSError, ValueError):
        return False


def memory_allows(runtime):
    try:
        state = p.read(runtime.root/'PRESSURE.json')
    except (OSError, ValueError):
        return True
    available = state.get('guest_available_mib')
    return available is None or available >= p.START_MIN_AVAILABLE_MIB


class Group:
    """One group's slots, actor ends, source and note. on_end is wired into NotePositions."""
    def __init__(self, runtime, arm, name, rows, board, *, write, stagger, tick):
        self.runtime, self.arm, self.name, self.rows, self.board = runtime, arm, name, rows, board
        self.write, self.stagger, self.tick = write, stagger, tick
        self.cond = threading.Condition()
        self.ended, self.starts = {}, {}
        self.source = None; self.writer_thread = None; self.writer_outcome = None; self.writer_error = None
        self.last_start = None; self.memory_wait = 0.

    def on_end(self, row, outcome, epoch):
        with self.cond:
            if row['id'] in self.ended:
                return
            status = (outcome or {}).get('actor_status')
            self.ended[row['id']] = dict(epoch=epoch, status=status, state=(outcome or {}).get('state'))
            if self.arm == 'L' and self.source is None and status == p.TRIGGER_STATUS:
                self.source = dict(position=row['id'], epoch=epoch)
                self.writer_thread = threading.Thread(target=self.run_writer, args=(row['id'],), daemon=True)
                self.writer_thread.start()
            self.cond.notify_all()

    def run_writer(self, source_id):
        started = time.time()
        try:
            material = self.write(self.runtime, self.name, source_id)
            if material is None:
                self.writer_outcome = dict(state='no_note', seconds=round(time.time()-started, 3))
            else:
                ready = self.board.set(material)
                self.writer_outcome = dict(state='note', seconds=round(time.time()-started, 3), ready_epoch=ready,
                                           sha256=material['sha256'], replies=material['writer_replies'])
        except BaseException as exc:
            lost = cpa_refusal.lost(exc)
            partial = None if lost is not None else cpa_refusal.incomplete(exc)
            if lost is not None:
                self.writer_outcome = dict(state='unknown', request_id=lost, seconds=round(time.time()-started, 3))
                event(self.runtime.root/'SCHEDULE.jsonl', 'writer_unknown', group=self.name, request_id=lost,
                      epoch=time.time())
            elif partial is not None or cpa_refusal.too_large(exc):
                self.writer_outcome = dict(state='no_note_incomplete', request_id=partial,
                                           seconds=round(time.time()-started, 3))
                event(self.runtime.root/'SCHEDULE.jsonl', 'writer_incomplete', group=self.name, request_id=partial,
                      epoch=time.time())
            else:
                self.writer_outcome = dict(state='error', error=type(exc).__name__, detail=str(exc)[:300])
                self.writer_error = exc
        finally:
            with self.cond:
                self.cond.notify_all()

    def wait_until(self, condition, mine, everything):
        """Wait (in ticks) until condition() holds; any finished position that raised (this group's or one still being
        graded from the last group) stops the run."""
        while True:
            with self.cond:
                if condition():
                    return
                self.cond.wait(self.tick)
            self.runtime.guard()
            if self.writer_error is not None and stopping(self.runtime, self.writer_error):
                raise self.writer_error
            for future in list(everything.values()):
                if future.done() and future.exception() is not None:
                    raise future.exception()
            for row_id, future in list(mine.items()):
                if future.done():
                    with self.cond:
                        self.ended.setdefault(row_id, dict(epoch=time.time(), status=None, state='future_only'))

    def running(self):
        return sum(1 for r in self.starts if r not in self.ended)


def run(runtime, *, images, actor=None, lock=lock_position, grade=native_grade, write=note_writer.write_note,
        stagger=p.STAGGER_SECONDS, rows=None, tick=1., block_worst=p.BLOCK_WORST_SECONDS):
    rows = list(rows if rows is not None else p.remaining())
    actor = actor or NotePositions(runtime, {t: p.task(t) for t in p.TASKS}, images)
    schedule = runtime.root/'SCHEDULE.jsonl'
    unknown, docker, tally = [], [], threading.Lock()
    groups = {}
    current = {}

    def on_actor_end(row, outcome, epoch):
        g = groups.get(row['group'])
        if g is not None:
            g.on_end(row, outcome, epoch)
    actor.on_actor_end = on_actor_end

    def finish(row, kind):
        if lock(runtime, row, actor).get('scores_read') is not False:
            raise RuntimeError('Candidate audit already read scores')
        runtime.guard()
        try:
            grade(runtime, row, actor)
        except Exception as exc:
            if stopping(runtime, exc):
                raise
            claim(runtime.root/'positions'/row['id']/'GRADE_FAILED.json', dict(utc=utc(), position=row['id'],
                task=row['task'], error=type(exc).__name__, scored=False, siblings_continue=True,
                reason='The native grader gave no binary reward'))
            event(schedule, 'position_grade_failed', position=row['id'], task=row['task'], epoch=time.time())
            return 'grade_failed', row['id']
        event(schedule, 'position_scored', position=row['id'], task=row['task'], epoch=time.time())
        return kind, row['id']

    def one(row):
        try:
            try:
                actor(row)
            except BaseException as exc:
                cut = verifier_cap.cause(exc)
                partial = None if cut is not None else cpa_refusal.incomplete(exc)
                big = cut is None and partial is None and cpa_refusal.too_large(exc)
                lost = None if cut is not None or partial is not None or big else cpa_refusal.lost(exc)
                failed = None if stopping(runtime, exc) else docker_failure(exc)
                if lost is not None:
                    with tally:
                        unknown.append(row['id'])
                        if len(unknown) > p.UNKNOWN_POSITIONS_MAX:
                            raise RuntimeError('Too many positions ended with an unknown Luna request; the run stops') from exc
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_UNKNOWN.json', dict(utc=utc(),
                        position=row['id'], task=row['task'], request_id=lost, scored=False, siblings_continue=True,
                        replay_prohibited=True, counts_as='unscored (result unknown); its block is left out',
                        reason='A Luna request forwarded upstream ended without a result (unknown, risk retained)'))
                    event(schedule, 'position_unknown', position=row['id'], task=row['task'], request_id=lost, epoch=time.time())
                    settle_position(runtime, row, lost=lost)
                    return 'interrupted_unknown', row['id']
                if cut is None and partial is None and not big:
                    if failed is None:
                        raise
                    with tally:
                        docker.append(row['id'])
                        if len(docker) > p.DOCKER_POSITIONS_MAX:
                            raise RuntimeError('A third position ended with a Docker failure; the run stops') from exc
                    claim(runtime.root/'positions'/row['id']/'INTERRUPTED_DOCKER.json', dict(utc=utc(), position=row['id'],
                        task=row['task'], detail=failed[:300], scored=False, siblings_continue=True,
                        counts_as='unscored (its container\'s state is not known); its block is left out'))
                    event(schedule, 'position_docker_failure', position=row['id'], task=row['task'], epoch=time.time())
                    settle_position(runtime, row)
                    return 'interrupted_docker', row['id']
                kind = 'position_input_bound' if big else 'position_cap_truncated' if cut is not None else 'position_incomplete'
                ids = [] if big else cut.attempts if cut is not None else [partial]
                claim(runtime.root/'positions'/row['id']/'INTERRUPTED_KNOWN.json', dict(utc=utc(), position=row['id'],
                    task=row['task'], request_ids=ids, scored=True, siblings_continue=True,
                    counts_as='graded as is (user rule 2026-11-04)', reason=KNOWN[kind]))
                event(schedule, kind, position=row['id'], task=row['task'], request_ids=ids, epoch=time.time())
                settle_position(runtime, row)
                return finish(row, 'interrupted_known')
            settle_position(runtime, row)
            return finish(row, 'completed')
        finally:
            close_position(runtime, row)

    def start(g, row, pool, futures):
        while True:
            runtime.guard()
            wait = 0. if g.last_start is None else g.last_start+stagger-time.monotonic()
            if wait > 0:
                time.sleep(min(wait, tick))
                continue
            if not memory_allows(runtime):
                time.sleep(tick); g.memory_wait += tick
                continue
            break
        if p.needed_seconds(row['task']) > usable(runtime)-time.time():
            raise RuntimeError('A position of a started block no longer fits the clock')
        event(schedule, 'position_start', position=row['id'], task=row['task'], arm=row['arm'], group=row['group'],
              k=row['k'], epoch=time.time())
        with g.cond:
            g.starts[row['id']] = time.time()
        g.last_start = time.monotonic()
        futures[row['id']] = pool.submit(one, row)

    def run_group(arm, group_rows, pool, futures):
        name = group_rows[0]['group']
        board = Board(name, runtime.root/'groups'/name)
        actor.boards[name] = board
        g = Group(runtime, arm, name, group_rows, board, write=write, stagger=stagger, tick=tick)
        groups[name] = g
        event(schedule, 'group_start', group=name, arm=arm, block=group_rows[0]['block'], epoch=time.time())
        mine = {}
        if arm == 'L':
            for row in group_rows:
                g.wait_until(lambda: g.running() < p.GROUP_SLOTS, mine, futures)
                start(g, row, pool, mine); futures.update(mine)
        else:
            first, second = group_rows[:p.ROUND], group_rows[p.ROUND:]
            for row in first:
                start(g, row, pool, mine); futures.update(mine)
            g.wait_until(lambda: all(r['id'] in g.ended for r in first), mine, futures)
            done = sorted((g.ended[r['id']]['epoch'], r['id']) for r in first
                          if g.ended[r['id']]['status'] == p.TRIGGER_STATUS)
            if done:
                g.source = dict(position=done[0][1], epoch=done[0][0])
                g.run_writer(done[0][1])
                if g.writer_error is not None:
                    raise g.writer_error
            for row in second:
                start(g, row, pool, mine); futures.update(mine)
        g.wait_until(lambda: all(r['id'] in g.ended for r in group_rows), mine, futures)
        if g.writer_thread is not None:
            g.writer_thread.join()
            if g.writer_error is not None:
                raise g.writer_error
        starts = {r['id']: p.read(runtime.root/'positions'/r['id']/'START.json')['epoch']
                  for r in group_rows if (runtime.root/'positions'/r['id']/'START.json').exists()}
        first_start = min(starts.values()) if starts else None
        last_end = max(v['epoch'] for v in g.ended.values())
        note = board.get()
        claim(runtime.root/'groups'/name/'GROUP.json', dict(utc=utc(), group=name, arm=arm, block=group_rows[0]['block'],
            positions=[r['id'] for r in group_rows], starts=starts, actor_ends=g.ended, first_start_epoch=first_start,
            last_actor_end_epoch=last_end, seconds=(last_end-first_start) if first_start else None,
            source=g.source, writer=g.writer_outcome,
            note=None if note is None else dict(sha256=note['sha256'], frozen_at=note['frozen_at'],
                                                ready_epoch=note['ready_epoch'], source=note['source']),
            memory_wait_seconds=round(g.memory_wait, 1), stagger_seconds=stagger, scores_read=False))
        event(schedule, 'group_end', group=name, arm=arm, seconds=round(last_end-first_start, 1) if first_start else None,
              epoch=time.time())

    out = {k: [] for k in KINDS}
    futures = {}
    order = [r['id'] for r in rows]
    blocks = []
    for r in rows:
        if r['block'] not in blocks:
            blocks.append(r['block'])
    not_started_blocks = []
    try:
        with ThreadPoolExecutor(max_workers=p.POOL_THREADS) as pool:
            try:
                for b in blocks:
                    runtime.guard()
                    if usable(runtime)-time.time() < block_worst:
                        not_started_blocks.append(b)
                        continue
                    block_rows = [r for r in rows if r['block'] == b]
                    for arm in p.ORDERS[(b-1) % 2]:
                        group_rows = sorted([r for r in block_rows if r['arm'] == arm], key=lambda r: r['k'])
                        if group_rows:
                            current['group'] = group_rows[0]['group']
                            run_group(arm, group_rows, pool, futures)
                for row_id, future in futures.items():
                    kind, position = future.result()
                    out[kind].append(position)
            except BaseException:
                runtime.stop.set()
                if pressure_hard(runtime):
                    kill_active(runtime)
                raise
        started = set(futures)
        waiting = [r for r in rows if r['id'] not in started]
        for row in waiting:
            event(schedule, 'position_not_started', position=row['id'], task=row['task'], epoch=time.time(),
                  reason='Its block no longer fitted the clock')
        result = {k: sorted(v, key=order.index) for k, v in out.items()}
        result['not_started'] = [r['id'] for r in waiting]
        result['rows'] = order
        result['blocks_not_started'] = not_started_blocks
        return result
    except BaseException:
        runtime.stop.set()
        raise


def accounted(result, rows=None):
    """Every position this attempt planned ended exactly once."""
    ids = result.get('rows') if rows is None else [r['id'] for r in rows]
    if ids is None:
        return False
    seen = [x for k in KINDS for x in result.get(k, [])]
    return sorted(seen) == sorted(ids) and len(seen) == len(set(seen))
