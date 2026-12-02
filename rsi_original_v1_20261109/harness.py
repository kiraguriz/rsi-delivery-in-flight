"""What the original leaves to its host, added around its own functions without changing them.

The original's loops call a process-wide model transport from threads of their own and say nothing about which
conversation a request belongs to. Our transport keeps one provider conversation per (lane, phase, position, role), so
each call of five of the original's functions is entered inside a request scope of its own:

  explore.phase1_wave._author_wave            phase1-curriculum / session   (one persistent Curriculum conversation)
  explore.phase1_wave._execute_branch         phase1-practice   / epNNN     (the branch's Actor and its Verifier)
  explore.phase1_wave._commit_branch_memory   phase1-practice   / epNNN     (the same Actor conversation, memory role)
  explore.unified_evolution._run_practice_attempt, _promote_learning
                                              phase2-practice   / cycle_NNN-epNNN

The same wrappers apply this machine's time limits to a practice Actor and to a memory commit (CHANGES.zh-CN.md):
a practice Actor that reaches the task's time limit is taken as having handed in its project as it stands
(rsi_share_v33.wave.practice_cap, in use since 2026-10-30), and a memory commit has MEMORY_SECONDS in all.

Nothing here changes what a role is told or what the original decides. The wrappers are installed in this process only
and removed by uninstall().
"""
import contextlib
import hashlib
import threading
from pathlib import Path

from rsi_share_v33 import lanes
from rsi_share_v33.wave import memory_cap, practice_cap
from . import protocol as p


def seed_of(*parts):
    return int.from_bytes(hashlib.sha256(':'.join(map(str, parts)).encode()).digest()[:4], 'big') & 0x7fffffff


class Harness:
    def __init__(self, *, seconds, block_seed, emit=lambda kind, **fields: None):
        self.seconds, self.block_seed, self.emit = seconds, block_seed, emit
        self.lane = None
        self.mutex = threading.Lock()
        self.attempts, self.positions, self.saved = {}, {}, []

    # ---- scopes ---------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def use(self, lane):
        """Every scope opened inside goes through this lane (one per phase)."""
        previous, self.lane = self.lane, lane
        try:
            yield lane
        finally:
            self.lane = previous

    def scope(self, phase, position):
        if self.lane is None:
            raise RuntimeError('A model request scope outside every phase lane')
        return lanes.scope(self.lane, phase, position, seed_of(self.block_seed, phase, position))

    # ---- the five wrappers -------------------------------------------------------------------------------------
    def install(self):
        from explore import phase1_wave as wave, unified_evolution as unified
        if self.saved:
            raise RuntimeError('Already installed')
        originals = dict(author=wave._author_wave, branch=wave._execute_branch, commit=wave._commit_branch_memory,
                         practice=unified._run_practice_attempt, learn=unified._promote_learning)
        self.saved = [(wave, '_author_wave', originals['author']), (wave, '_execute_branch', originals['branch']),
                      (wave, '_commit_branch_memory', originals['commit']),
                      (unified, '_run_practice_attempt', originals['practice']),
                      (unified, '_promote_learning', originals['learn'])]

        def author(**kwargs):
            with self.scope('phase1-curriculum', 'session'):
                return originals['author'](**kwargs)

        def branch(**kwargs):
            index = kwargs['project_index']
            with self.mutex:
                number = self.attempts[index] = self.attempts.get(index, 0) + 1
                # the original's one clean retry of a broken branch is a new Actor conversation
                position = f'ep{index:03d}' if number == 1 else f'ep{index:03d}.retry{number - 1}'
                self.positions[index] = position
            kwargs['hooks'] = self.capped(kwargs['hooks'], position)
            with self.scope('phase1-practice', position):
                return originals['branch'](**kwargs)

        def commit(**kwargs):
            position = self.positions[kwargs['branch'].project_index]
            kwargs['hooks'] = memory_cap(kwargs['hooks'], turns=p.ACTOR_TURNS, seconds=p.MEMORY_SECONDS)
            with self.scope('phase1-practice', position):
                return originals['commit'](**kwargs)

        def position_of(kwargs):
            return Path(kwargs['lineage']).name + '-' + Path(kwargs['episode_dir']).name

        def practice(**kwargs):
            position = position_of(kwargs)
            kwargs['hooks'] = self.capped(kwargs['hooks'], position)
            with self.scope('phase2-practice', position):
                return originals['practice'](**kwargs)

        def learn(**kwargs):
            kwargs['hooks'] = memory_cap(kwargs['hooks'], turns=p.ACTOR_TURNS, seconds=p.MEMORY_SECONDS)
            with self.scope('phase2-practice', position_of(kwargs)):
                return originals['learn'](**kwargs)

        wave._author_wave, wave._execute_branch, wave._commit_branch_memory = author, branch, commit
        unified._run_practice_attempt, unified._promote_learning = practice, learn
        return self

    def uninstall(self):
        for module, name, original in self.saved:
            setattr(module, name, original)
        self.saved = []

    def capped(self, hooks, position):
        def on_cap(active_seconds, turns):
            self.emit('PRACTICE_TIME_LIMIT', position=position, active_seconds=active_seconds, turns=turns)
        return practice_cap(hooks, p.ACTOR_TURNS, self.seconds, on_cap)
