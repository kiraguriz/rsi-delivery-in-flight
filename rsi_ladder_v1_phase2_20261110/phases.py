"""The original part of a block, ending at a phase the way the pilot's lock says.

The pilot's rule: an unknown request, a known interruption or a Docker failure inside a phase ends the block's
original part there; anything else stops the run. The pilot looked for those endings in the exception a phase raised.
The original's practice loops catch every exception themselves and report a status instead:

  Phase 1   explore.phase1_wave.evolve_parallel_phase1 returns status "infra" (or "quarantined"); the pilot's code
            took any returned result as a finished phase and went on to its exams and to Phase 2
  Phase 2   explore.unified_evolution.evolve_until_ready returns "infra"; rsi_original_v1_20261109.phases raises a plain
            RuntimeError("Practice stopped without semantic completion: ..."), in which the pilot found no ending and
            stopped the whole run (rsi-ladder-low-sched1, 2026-11-10)

Here every failure that reaches the original's code during a phase is recorded as it is raised: on the phase's request
lane and around the five functions the harness wraps. When a phase does not finish, the locked endings are looked for in
the exception itself and in those recorded failures. Everything else is the pilot's original_part, line by line.
"""
import time

from rsiagent_return_v3.records import claim, event, utc
from rsi_ladder_v1_20261109 import campaign as pilot, protocol as p
from rsi_original_v1_20261109 import phases
from rsi_original_v1_20261109.environment import Environment
from rsi_original_v1_20261109.harness import Harness

WRAPPED = (('phase1_wave', '_author_wave'), ('phase1_wave', '_execute_branch'), ('phase1_wave', '_commit_branch_memory'),
           ('unified_evolution', '_run_practice_attempt'), ('unified_evolution', '_promote_learning'))


class PhaseNotFinished(RuntimeError):
    """A phase returned without being ready for what follows it."""


def recorded(call, failures):
    def wrapped(*args, **kwargs):
        try:
            return call(*args, **kwargs)
        except BaseException as exc:
            failures.append(exc)
            raise
    return wrapped


class Recording(Harness):
    """The pilot's harness; a failure leaving one of its five wrapped functions is also kept."""

    def __init__(self, failures, **kwargs):
        super().__init__(**kwargs)
        self.failures = failures

    def install(self):
        import explore
        from explore import phase1_wave, unified_evolution      # noqa: F401
        super().install()
        for module, name in WRAPPED:
            owner = getattr(explore, module)
            setattr(owner, name, recorded(getattr(owner, name), self.failures))
        return self


def listening(lane, failures):
    """The same lane; a failure of one of its requests is also kept."""
    lane.send = recorded(lane.send, failures)
    return lane


def ending(excs):
    """The locked endings found in these exceptions: (unknown request id, known interruption, Docker failure)."""
    lost = known = docker = None
    for exc in excs:
        lost = lost or pilot.lost_request(exc)
        known = known or pilot.known_ending(exc)
        docker = docker or pilot.docker_failure(exc)
    return lost, known, docker


def original_part(ctx, block):
    from rsi_share_v33 import fence
    base = ctx.runtime.root / 'blocks' / f'b{block:02d}' / 'original'
    gate = fence.Fence.prepare(base / 'PUBLIC_FENCE.json', roots=ctx.fence_roots)
    hooks = gate.hooks()
    failures = []
    harness = Recording(failures, seconds=ctx.spec['agent_seconds'], block_seed=p.block_seed(block),
                        emit=lambda kind, **fields: event(base / 'EVENTS.jsonl', kind, **fields)).install()
    out, memory = {}, None
    try:
        for phase in ('phase1', 'phase2'):
            name = p.lane_name(block, phase)
            row = dict(id=name)
            ctx.runtime.guard()
            environment = Environment(ctx.runtime.factory(name, task=ctx.spec['task']), ctx.image)
            lane = listening(ctx.runtime.backend(name), failures)
            del failures[:]
            event(ctx.schedule, 'phase_start', block=block, phase=phase, epoch=time.time())
            try:
                try:
                    if phase == 'phase1':
                        result = phases.phase1(base / phase, ctx.spec, environment=environment, hooks=hooks,
                                               corpus=gate.path, harness=harness, lane=lane)
                        if not result['transition_ready']:
                            raise PhaseNotFinished(f"Phase 1 ended at {result['status']}: {result['reason']}")
                    else:
                        result = phases.phase2(base / phase, ctx.spec, memory, environment=environment, hooks=hooks,
                                               corpus=gate.path, harness=harness, lane=lane)
                except BaseException as exc:
                    lost, known, failed = ending([exc] + list(failures))
                    if ctx.stopping(exc) or (lost is None and known is None and failed is None):
                        raise
                    record = dict(status='interrupted', error=type(exc).__name__, detail=str(exc)[:500],
                                  unknown_request=lost, known=known, docker=failed,
                                  recorded_failures=[type(e).__name__ for e in failures][:20])
                    claim(base / (phase + '_INTERRUPTED.json'), dict(utc=utc(), block=block, **record))
                    event(ctx.schedule, 'phase_interrupted', block=block, phase=phase, epoch=time.time())
                    ctx.settle(row, lost=lost)
                    out[phase] = record
                    break
                ctx.settle(row)
            finally:
                ctx.close(row)
            memory = result['memory_dir']
            out[phase] = {k: v for k, v in result.items() if k != 'memory'}
            event(ctx.schedule, 'phase_end', block=block, phase=phase, epoch=time.time())
            out['exams_' + phase] = pilot.examine(ctx, block, p.EXAM_KINDS[phase], memory)
    finally:
        harness.uninstall()
    return out
