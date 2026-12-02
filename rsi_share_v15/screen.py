"""v9: the no-memory difficulty screening (v9's SCREENING_PLAN.zh-CN.md; user, 2026-10-29: "可以不留，你重新挑题，挑难一点的，
但是一整轮的预计完成时间能相对可控一点的。别像之前的实验一跑就跑20几个小时").

Every task of protocol.SCREEN_TASKS gets protocol.SCREEN_RUNS exams with empty memory. Each is a block's
empty-memory exam (phase3.evaluate: the target Actor through upstream's run_with_resume with its Verifier sessions,
an empty memory volume, the framework's memory preamble, the public lock, then the native grade), with one
difference: the Actor's own loop stops at the task's official agent limit (cfg.wall_clock_secs = the task's
agent timeout_sec; protocol.screen_task). Exams run protocol.SCREEN_PARALLEL at a time, task by task in the listed
order. An exam stopped by an exception is an interruption: never graded, rerun once with a new seed, then missing.
An exam cut by a coordinator stop is marked STOPPED.json and not counted. Grading writes only the exam's own
grading/SCORE.json and RESULT.json; SCREEN_STATUS.json and REPORT.json carry states, never scores, and the
selection reads scores only after the run ends (analyze_screen.py).

v10 runs it again for configure-git-webserver alone, 6 exams, with the Verifier's scratch export fixed; its
preflight also takes a hard-linked file and an empty directory through two inspections of the exam's own Verifier
class on the real task container (scratch_round_trip). v11: the same with no python3 in the container (tb2), and
the preflight also writes a file through write_bytes (write_check).
"""
import dataclasses
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, save, tree, utc
from rsiagent_return_v3.transport import InfrastructureFailure
from . import fence, lanes, protocol, sharing, tb2, transport
from .phase3 import NO_HINTS, memory_reads, seed
from .protocol import role_config

PHASE = 'screen'


def positions(attempt=1):
    """Every screening exam, task by task in the listed order; attempt 2 is the rerun of an interrupted exam."""
    rows = []
    for name in protocol.SCREEN_TASKS:
        for k in range(1, protocol.SCREEN_RUNS + 1):
            suffix = '' if attempt == 1 else f'-r{attempt}'
            rows.append({'id': f'{name}-{k}{suffix}', 'task': name, 'run': k, 'attempt': attempt,
                         'seed': seed(protocol.SCREEN_SEED, PHASE, name, k) if attempt == 1
                         else seed(protocol.SCREEN_SEED, PHASE, name, k, f'attempt{attempt}')})
    return rows


def evaluate(factory, output, position, memory_volume, *, grader, lane):
    activate()
    from core.actor import build_system
    from core.loop import _memory_revisit, run_with_resume
    from core.trace import ArtifactSink
    from explore.charter import memory_preamble
    from explore.practice_loop import _listing
    root = Path(output) / PHASE / position['id']
    task = protocol.screen_task(position['task'])
    claim(root / 'START.json', dict(utc=utc(), position=position, image=task['image'], cap_seconds=task['cap']))
    vm, sessions, start = None, {}, time.monotonic()
    try:
        vm = factory.create(task['image'], role='target', memory_volume=memory_volume)
        cfg = role_config('target', memory_dir='')
        cfg.wall_clock_secs = task['cap']                 # the task's official agent limit (v8: 36,000 s)
        sink = ArtifactSink(str(root / 'actor'))
        with lanes.scope(lane, PHASE, position['id'], position['seed']), \
                transport.fold_notices({'target': _memory_revisit(cfg, 'fold')}):
            try:
                result, history = run_with_resume(task['instruction'], vm, cfg, sink,
                                                  opening_extra=memory_preamble(_listing({})),
                                                  verifier_sessions=sessions, ask_user=lambda q: NO_HINTS)
            finally:
                for session in sessions.values():
                    session.close_executor()
        sink.save_transcript(build_system(cfg), history)
        sink.save_result(dataclasses.asdict(result))
        public = dict(utc=utc(), position=position, task=task['task'], actor_status=result.status,
                      verifier_route=result.verifier_route,
                      verifier_report_sha256=hashlib.sha256((result.verifier_report or '').encode()).hexdigest(),
                      public_artifacts=tree(root / 'actor'), memory_reads=memory_reads(root / 'actor'),
                      active_wall_seconds=time.monotonic() - start, cap_seconds=task['cap'],
                      official_score_read=False, experience_updates_allowed=False)
        claim(root / 'PUBLIC_LOCK.json', public)
        score = grader(vm, root / 'grading', root / 'PUBLIC_LOCK.json', task)
        claim(root / 'RESULT.json', dict(position=position, state='scored', task=task['task'], score=score,
                                         actor_status=result.status, verifier_route=result.verifier_route,
                                         active_wall_seconds=public['active_wall_seconds'],
                                         cap_seconds=task['cap']))
        return dict(position=position, state='scored')
    except Exception as exc:
        if not (root / 'PUBLIC_LOCK.json').exists():
            claim(root / 'PUBLIC_LOCK.json', dict(utc=utc(), position=position, state='infrastructure_interruption',
                                                exception=type(exc).__name__, detail=str(exc),
                                                public_artifacts=tree(root / 'actor') if (root / 'actor').exists() else {},
                                                official_score_read=False))
        claim(root / 'INTERRUPTION.json', dict(utc=utc(), exception=type(exc).__name__, detail=str(exc)))
        raise
    finally:
        if vm is not None:
            vm.close()


def run(factory, output, *, grader, make_lane, estimator, workers=protocol.SCREEN_PARALLEL, stopping=lambda: False):
    """Every screening exam; (rows, missing). REPORT.json: states only. The model transport and the program guard are
    installed as pilot.run installs them, so an exam's requests take the same path as a block's exam."""
    output = Path(output)
    fence.install_program_guard()
    sharing.install(lanes.Router(), lanes.ChainEstimator(estimator), input_upper=protocol.INPUT_CAP)
    images = {protocol.screen_task(name)['image'] for name in protocol.SCREEN_TASKS}
    volumes = {image: factory.memory_volume(image, {}) for image in sorted(images)}
    rows, missing = [], []
    first = positions()
    retry = {p['id'][:-3]: p for p in positions(attempt=2)}
    status = output / 'SCREEN_STATUS.json'

    def submit(pool, futures, position):
        lane = make_lane('screen-' + position['id'])
        image = protocol.screen_task(position['task'])['image']
        futures[pool.submit(evaluate, factory, output, position, volumes[image], grader=grader, lane=lane)] = \
            (position, lane)

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='rsi-screen') as pool:
        futures = {}
        for position in first:
            submit(pool, futures, position)
        while futures:
            for future in as_completed(list(futures)):
                position, lane = futures.pop(future)
                try:
                    rows.append(future.result())
                except Exception as exc:
                    error = f'{type(exc).__name__}: {exc}'
                    root = output / PHASE / position['id']
                    if stopping() and not lane.fatal.is_set():
                        claim(root / 'STOPPED.json', dict(utc=utc(), error=error))
                        rows.append(dict(position=position, state='stopped', error=error))
                    elif stopping():
                        rows.append(dict(position=position, state='interrupted_after_stop', error=error))
                    elif position['attempt'] < protocol.SCREEN_ATTEMPTS:
                        submit(pool, futures, retry[position['id']])
                        rows.append(dict(position=position, state='interrupted_rerun', error=error))
                    else:
                        missing.append(position['id'])
                        rows.append(dict(position=position, state='missing', error=error))
                save(status, dict(utc=utc(), positions=[{'id': r['position']['id'], 'state': r['state']}
                                                        for r in rows]))
                break
    claim(output / 'REPORT.json', dict(utc=utc(), runner='rsi_share_v15', mode='screen', stopped=bool(stopping()),
                                       tasks=list(protocol.SCREEN_TASKS), runs_per_task=protocol.SCREEN_RUNS,
                                       states=[{'id': r['position']['id'], 'state': r['state']} for r in rows],
                                       missing=missing, scores_in_this_file=False))
    return rows, missing


# v12: the python3 probe comes before the memory test, whose status stays the command's, as in v9 and v10 (v11 put the
# probe last, so an image without python3 failed the preflight: opus-scr3)
PREFLIGHT_COMMAND = ('echo SCREEN_PREFLIGHT_OK; if command -v python3 >/dev/null; then echo PYTHON3_PRESENT; fi; '
                     'test -d /home/user/.memory && echo MEMORY_MOUNTED')
SCRATCH_WRITE = """s="$VERIFIER_SCRATCH"
mkdir -p "$s/repo/objects" "$s/repo/refs/tags" && printf linked > "$s/repo/objects/a" && ln "$s/repo/objects/a" "$s/clone-a" \\
  && [ "$(stat -c %h "$s/clone-a")" = 2 ] && echo SCRATCH_WRITE_OK
"""
SCRATCH_READ = """s="$VERIFIER_SCRATCH"
[ "$(cat "$s/repo/objects/a")" = linked ] && [ "$(cat "$s/clone-a")" = linked ] && [ -d "$s/repo/refs/tags" ] \\
  && echo SCRATCH_RESTORE_OK
"""


def scratch_round_trip(vm):
    """v10, on a real task container: a hard-linked file and an empty directory written in a Verifier's scratch are
    there at its next inspection, through the exam's own Verifier class (tb2.RefusingVerifier). v11: in sh, as the
    task image may have no python3."""
    from .live_preflight import PRIVATE, _expect
    archive = None
    for code, marker in ((SCRATCH_WRITE, 'SCRATCH_WRITE_OK'), (SCRATCH_READ, 'SCRATCH_RESTORE_OK')):
        executor = vm.make_verifier_executor(vm, hide_actor_memory=True, private_paths=PRIVATE, scratch_archive=archive)
        if type(executor) is not tb2.RefusingVerifier:
            raise InfrastructureFailure('An exam Verifier is not the v11 Verifier')
        try:
            _expect(executor('bash', code), marker, 'Verifier scratch round trip')
            archive = executor.export_scratch()
        finally:
            executor.close()


def write_check(vm):
    """v11: a file written through write_bytes (sh and cat) reads back the same, its parent directories made."""
    data = bytes(range(256)) * 4
    vm.write_bytes('/tmp/rsi_preflight/write/check.bin', data)
    if vm.fetch_file('/tmp/rsi_preflight/write/check.bin')[0] != data:
        raise InfrastructureFailure('A file written into the task container does not read back')


def preflight(factory, root):
    """Before any model request: every screening image is present, starts, takes an empty memory volume and runs a
    command; every task directory loads as the native grader's Task; v10: a Verifier's scratch round trip on it
    (scratch_round_trip); v11: a file write (write_check), and whether the image has python3 (recorded only). No
    model call, no grading."""
    from harbor.models.task.task import Task
    root = Path(root)
    checks = []
    for name in protocol.SCREEN_TASKS:
        task = protocol.screen_task(name)
        Task(task['dir'])                                   # the grader's own reading of the task directory
        image_id = factory.docker.call('image', 'inspect', task['image'], '--format', '{{.Id}}').stdout.decode().strip()
        volume = factory.memory_volume(task['image'], {})
        vm = factory.create(task['image'], role='preflight', memory_volume=volume)
        try:
            out = vm.run_script('bash', PREFLIGHT_COMMAND, timeout=60)
            write_check(vm)
            scratch_round_trip(vm)
        finally:
            vm.close()
        if out.exit_code or 'SCREEN_PREFLIGHT_OK' not in out.stdout:
            raise InfrastructureFailure(f'{name}: the task container does not run a command')
        checks.append(dict(task=name, image=task['image'], image_id=image_id, cap_seconds=task['cap'],
                           memory_mounted='MEMORY_MOUNTED' in out.stdout, python3_in_image='PYTHON3_PRESENT' in out.stdout,
                           file_write=True, verifier_scratch_round_trip=True))
    record = dict(utc=utc(), passed=True, model_calls=0, tasks=checks)
    claim(root / 'SCREEN_PREFLIGHT.json', record)
    return record
