"""One block end to end: fence, one authored wave, Phase 1 per arm in the block's order, the exams, a report.

Containers, the lane factory and the grader are passed in, so the fake-model dry run (dryrun.py) runs this
same code. A block is a run parameter: its arm order and seed are pre-registered (protocol.BLOCKS).

Interruptions (PREREGISTRATION.zh-CN.md): an arm attempt that stops is recorded and rerun on the same
projects with new seeds after a pause, up to protocol.MAX_ARM_ATTEMPTS counted attempts per arm in this run. A
coordinator stop ends the run at once: the attempt or exam it cut is marked STOPPED, is not counted, and is
started again when the block continues. A block can continue in a later run (resume, the full chain of its
earlier runs): it reuses their wave and fence record, every arm that completed there and every exam that ended
there; attempt numbers continue after the highest one used, so no two attempts share a label. No score is
read here; the report carries states only.

v7: the model is the provider profile (protocol.PROFILE), through transport.py; the share layer's note allowance
is fitted to what that transport sends (lanes.ChainEstimator). Everything else is v6.

v13: a block is one step of a campaign (campaign.py), in a directory of the campaign run; the framework's two python3
checks of a practice container are replaced first (tb2.install_guest_checks).
"""
import json
import shutil
import time
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, event, sha, utc
from . import fence, lanes, phase3, protocol, sharing, tb2, wave
from .protocol import INPUT_CAP, role_config


class BlockIncomplete(RuntimeError):
    pass


class Stopped(RuntimeError):
    """The coordinator asked this run to stop."""


def checkpoint(stopping):
    if stopping():
        raise Stopped('coordinator stop requested')


def pause(seconds, stopping):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        checkpoint(stopping)
        time.sleep(min(5, max(0, end - time.monotonic())))
    checkpoint(stopping)


def attempt_label(phase, attempt):
    return phase if attempt == 1 else f'{phase}#a{attempt}'


def make_scope(lane, block_seed, attempt=1):
    def scope(phase, position):
        parts = ('phase1', position) if attempt == 1 else ('phase1', position, f'attempt{attempt}')
        if phase == 'curriculum':
            parts = ('curriculum', position)
        return lanes.scope(lane, attempt_label(phase, attempt), position, phase3.seed(block_seed, *parts))
    return scope


def attempt_of(lineage):
    """The attempt number of a Phase-1 lineage directory (wave.lineage_name)."""
    return int(lineage.name.split('.attempt')[1]) if '.attempt' in lineage.name else 1


def earlier(resume, block):
    """What earlier runs of this block finished: wave, completed arms, attempt numbers used, exam states."""
    found = {'wave': None, 'fence': None, 'arms': {}, 'used': {arm: 0 for arm in protocol.ARMS},
             'interrupted': {arm: 0 for arm in protocol.ARMS}, 'exams_done': set(), 'exams_interrupted': set(),
             'runs': []}
    for run in resume or ():
        run = Path(run)
        pilot = json.loads((run / 'PILOT.json').read_text())
        if pilot.get('runner') not in protocol.RUNNERS or pilot.get('block') != block:
            raise RuntimeError(f'{run} is not a run of this block')
        found['runs'].append(str(run))
        if (run / 'shared_wave/WAVE.json').is_file():
            found['wave'] = found['wave'] or run / 'shared_wave'
            found['fence'] = found['fence'] or run / 'PUBLIC_FENCE.json'
        for lineage in sorted((run / 'phase1').glob('*')) if (run / 'phase1').is_dir() else ():
            arm = lineage.name.split('.')[0]
            if arm not in protocol.ARMS:
                continue
            found['used'][arm] = max(found['used'][arm], attempt_of(lineage))
            result = lineage / 'PHASE1_RESULT.json'
            if result.is_file():
                found['arms'][arm] = json.loads(result.read_text())
            elif not (lineage / 'STOPPED.json').is_file():
                found['interrupted'][arm] += 1
        for exam in sorted((run / 'phase3').glob('t*')) if (run / 'phase3').is_dir() else ():
            if (exam / 'STOPPED.json').is_file():
                continue                           # cut by a coordinator stop: as if never started
            base = exam.name[:-3] if exam.name.endswith('-r2') else exam.name
            if (exam / 'RESULT.json').is_file() or exam.name.endswith('-r2'):
                found['exams_done'].add(base)      # scored, or its one rerun was used (then missing)
            else:
                found['exams_interrupted'].add(base)
    found['exams_interrupted'] -= found['exams_done']
    return found


def run(output, *, block, factory, make_lane, estimator, grader=tb2.grade, resume=(), stopping=lambda: False):
    activate()
    order, block_seed = protocol.block(block)
    output = Path(output)
    prior = earlier(resume, block)
    claim(output / 'PILOT.json', dict(
        utc=utc(), runner='rsi_share_v15', task=protocol.TASK, image=protocol.IMAGE, block=block, arm_order=list(order),
        seed=block_seed, resume_from=prior['runs'], resume_from_ids=[Path(r).name for r in prior['runs']],
        max_wave_projects=protocol.MAX_WAVE_PROJECTS,
        max_parallel=protocol.MAX_PARALLEL, exams_per_arm=protocol.EXAMS_PER_ARM, empty_exams=protocol.EMPTY_EXAMS,
        target_inputs_removed_in_practice=list(protocol.TARGET_INPUTS), preregistration='rsi_share_v15/PREREGISTRATION.zh-CN.md',
        preregistration_addenda=['rsi_share_v15/PREREGISTRATION_ADDENDUM_1.zh-CN.md',
                                 'rsi_share_v15/PREREGISTRATION_ADDENDUM_2.zh-CN.md',
                                 'rsi_share_v15/PREREGISTRATION_ADDENDUM_3.zh-CN.md',
                                 'rsi_share_v15/PREREGISTRATION_ADDENDUM_4.zh-CN.md',
                                 'rsi_share_v15/PREREGISTRATION_ADDENDUM_5.zh-CN.md',
                                 'rsi_share_v15/PREREGISTRATION_V15.zh-CN.md'],
        provider=protocol.PROFILE.summary(), framework_folding=protocol.PROFILE.compaction_mode == 'framework',
        framework='RSIAgent 4d7ef43 through rsiagent_return_v3 (Codex, frozen)'))

    def emit(kind, **payload):
        event(output / 'EVENTS.jsonl', kind, **payload)

    if prior['wave']:
        shutil.copyfile(prior['fence'], output / 'PUBLIC_FENCE.json')
        shutil.copytree(prior['wave'], output / 'shared_wave')
        claim(output / 'RESUME.json', dict(utc=utc(), runs=prior['runs'], wave_from=str(prior['wave']),
                                          wave_sha256=sha(prior['wave'] / 'WAVE.json'),
                                          arms_completed={a: r['memory_dir'] for a, r in prior['arms'].items()},
                                          attempt_numbers_used=prior['used'],
                                          interrupted_attempts=prior['interrupted'],
                                          exams_done=sorted(prior['exams_done']),
                                          exams_interrupted=sorted(prior['exams_interrupted'])))
        gate = fence.Fence(output / 'PUBLIC_FENCE.json')
    else:
        gate = fence.Fence.prepare(output / 'PUBLIC_FENCE.json')
    fence.install_program_guard()
    tb2.install_guest_checks()                 # v13: no framework check runs python3 in a practice container
    hooks = gate.hooks()
    sharing.install(lanes.Router(), lanes.ChainEstimator(estimator), input_upper=INPUT_CAP)
    target = protocol.public_task()['instruction']

    if prior['wave']:
        decision, assignments = wave.load_wave(output / 'shared_wave')
        emit('PILOT_WAVE_REUSED', source=str(prior['wave']), used=len(assignments))
    else:
        lane = make_lane('curriculum')
        decision, assignments = wave.author(
            root=output, target_direction=target, curriculum_cfg=role_config('curriculum'),
            vm_factory=tb2.practice_vms(factory, role='curriculum'), hooks=hooks, emit=emit,
            order_seed=phase3.seed(block_seed, 'order'), scope=make_scope(lane, block_seed))
    phase1, banks, failed = {}, {}, []
    for arm in (order if assignments else ()):
        if arm in prior['arms']:
            phase1[arm] = dict(prior['arms'][arm], carried_over=True)
            banks[arm] = Path(prior['arms'][arm]['memory_dir'])
            continue
        attempt, counted = prior['used'][arm] + 1, 0
        while arm not in banks:
            checkpoint(stopping)
            if counted >= protocol.MAX_ARM_ATTEMPTS:
                raise BlockIncomplete(f'{arm} did not complete in {protocol.MAX_ARM_ATTEMPTS} attempts of this run')
            if counted:
                pause(protocol.RERUN_PAUSE_SECONDS[counted - 1], stopping)
            lane = make_lane(f'phase1-{arm}-attempt{attempt}')
            try:
                result = wave.run(arm=arm, root=output / 'phase1', assignments=assignments, target_direction=target,
                                  actor_cfg=role_config('actor'), memory_cfg=role_config('memory'),
                                  verifier_control_cfg=role_config('actor'), vm_factory=tb2.practice_vms(factory),
                                  corpus_path=str(gate.path), hooks=hooks, emit=emit, lane=lane,
                                  scope=make_scope(lane, block_seed, attempt), attempt=attempt)
                phase1[arm], banks[arm] = result, Path(result['memory_dir'])
            except Exception as exc:
                lineage = output / 'phase1' / wave.lineage_name(arm, attempt)
                stopped = stopping()
                failed.append(dict(arm=arm, attempt=attempt, error=f'{type(exc).__name__}: {exc}', stopped=stopped))
                claim(lineage / ('STOPPED.json' if stopped else 'INTERRUPTED.json'), dict(utc=utc(), **failed[-1]))
                emit('PHASE1_ATTEMPT_INTERRUPTED', arm=arm, attempt=attempt, error=failed[-1]['error'],
                     stopped=stopped, lane_fatal=bool(getattr(lane, 'fatal', None) and lane.fatal.is_set()))
                if stopped:
                    raise Stopped(f'coordinator stop during {arm} attempt {attempt}') from exc
                attempt, counted = attempt + 1, counted + 1
    rows, missing = [], []
    if banks:
        checkpoint(stopping)
        rows, missing = phase3.run(factory, output, banks, grader=grader, make_lane=make_lane, block_seed=block_seed,
                                   done=prior['exams_done'], interrupted=prior['exams_interrupted'],
                                   stopping=stopping)
    report = dict(utc=utc(), block=block, arm_order=list(order), wave_decision=decision.decision,
                  projects=len(assignments), phase1=phase1, phase1_interrupted_attempts=failed,
                  phase3=[{'id': r['position']['id'], 'arm': r['position']['arm'], 'state': r['state']} for r in rows],
                  phase3_missing=missing, phase3_carried_over=sorted(prior['exams_done']),
                  stopped=any(r['state'] in {'stopped', 'interrupted_after_stop'} for r in rows))
    claim(output / 'REPORT.json', report)
    if report['stopped']:
        raise Stopped('coordinator stop during the exams; the block continues in a later run')
    return report
