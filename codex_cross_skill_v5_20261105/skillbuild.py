"""Stage 1: the native-score controls, four source positions, then the peer skill from their public records.

No receiver. The writer has at most WRITER_ATTEMPTS Luna calls, one at a time, and sees the allowlisted public files
(opus_transfer_live public_source) of every source position, whatever its outcome, and the source task's public
instruction. It sees no native score and nothing about the receiving task. A rejected format or a failed self-test's
traced output goes to the next attempt. The self-test runs in a fresh source-task container.
"""
import argparse
import json
from pathlib import Path
import time
from . import protocol as p, skill, window
from opus_transfer_live_20261102.mechanism import public_source
from rsiagent_return_v3.records import claim, utc

CLEAN = 'test ! -e /tests && test ! -e /solution && test ! -S /var/run/docker.sock'


def source_roots():
    return [p.BUILD_OUTPUT/'positions'/row['id'] for row in p.source_positions()]


def evidence(previous=None):
    sources = []
    for root in source_roots():
        text, manifest = public_source(root)
        # The most recent public evidence is kept, as in public_source, within this round's smaller bound.
        sources.append(dict(position=root.name, public_files=manifest, text=text[-p.SOURCE_CHARS:]))
    value = dict(task_instruction=p.task(p.SOURCE_TASK)['instruction'], earlier_attempts=sources)
    if previous:
        value['previous_attempt'] = previous
    return value


def generate(runtime, value):
    from model_providers_v2 import responses
    from rsi_share_v33.client import ROUTE
    token = ROUTE.set(dict(lane='skill-writer', phase='skill_packaging', position='skill-writer', framework_role='writer'))
    try:
        result = runtime.luna.generate(system=skill.WRITER_SYSTEM,
            items=[responses.message('user', json.dumps(value, ensure_ascii=False))], operation='skill_packaging')
    finally:
        ROUTE.reset(token)
    return result.text, result.request_id


def selftest(runtime, image, files, attempt):
    """Zero-model: fresh source-task container, install, run selftest.sh once; only its public output is kept."""
    factory = runtime.factory(f'selftest-{attempt}', task=p.SOURCE_TASK)
    try:
        vm = factory.create(image, role='preflight')
        clean = vm.run_script('bash', CLEAN, timeout=60)
        if clean.exit_code:
            raise RuntimeError('Nonpublic task material present in the task image')
        installed = skill.install(vm, files)
        # xtrace in the self-test and every bash it starts, so a failure shows the command and values.
        trace = vm.run_script('bash', f'cd /tmp && env SHELLOPTS=xtrace bash {p.SKILL_DIR}/selftest.sh 2>&1',
                              timeout=p.SELFTEST_SECONDS)
        passed = (trace.exit_code == 0 and any(line.strip() == p.SKILL_PASS_MARKER for line in trace.stdout.splitlines())
                  and not getattr(trace, 'timed_out', False))
        result = dict(utc=utc(), attempt=attempt, passed=passed, exit_code=trace.exit_code,
                      timed_out=bool(getattr(trace, 'timed_out', False)), output_tail=trace.stdout[-p.SELFTEST_TAIL_CHARS:],
                      xtrace=True, installed=installed, image=image, model_calls=0)
        claim(factory.output/'SELFTEST.json', result)
        return result
    finally:
        factory.close()


def build(runtime, *, generate=generate, selftest=selftest, image=p.SOURCE_IMAGE):
    root = runtime.root/'skill'
    previous = None
    attempts = []
    for attempt in range(1, p.WRITER_ATTEMPTS+1):
        runtime.guard()
        value = evidence(previous)
        folder = root/str(attempt)
        claim(folder/'PUBLIC_INPUT.json', value)
        started = time.time()
        text, request_id = generate(runtime, value)
        claim(folder/'RESULT.json', dict(utc=utc(), seconds=time.time()-started, request_id=request_id, raw_public_text=text))
        try:
            files, outside = skill.parse(text)
            if outside:
                claim(folder/'OUTSIDE_IGNORED.json', dict(characters=outside))
        except (ValueError, KeyError, TypeError) as exc:
            row = dict(attempt=attempt, request_id=request_id, rejected=type(exc).__name__, detail=str(exc)[:500])
            claim(folder/'REJECTED.json', row)
            attempts.append(row)
            previous = dict(attempt=attempt, problem='Output did not contain exactly the three required file blocks: '
                            +str(exc)[:300])
            continue
        tested = selftest(runtime, image, files, attempt)
        attempts.append(dict(attempt=attempt, request_id=request_id, skill_sha256=skill.digest(files),
                             selftest_passed=tested['passed'], exit_code=tested['exit_code']))
        if tested['passed']:
            value = dict(utc=utc(), passed=True, attempt=attempt, files=files, skill_sha256=skill.digest(files),
                         attempts=attempts, source_task=p.SOURCE_TASK, source_image=image,
                         source_public_files={s['position']: s['public_files'] for s in evidence()['earlier_attempts']},
                         selftest=dict(exit_code=tested['exit_code'], output_tail=tested['output_tail']),
                         selftest_on_task_image=True, human_edits=0)
            claim(runtime.root/'SKILL_RESULT.json', value)
            return value
        previous = dict(attempt=attempt, files=files, selftest_exit_code=tested['exit_code'],
                        selftest_timed_out=tested['timed_out'], selftest_output_tail=tested['output_tail'])
    value = dict(utc=utc(), passed=False, attempts=attempts, stage2_must_not_start=True)
    claim(runtime.root/'SKILL_RESULT.json', value)
    return value


def body(runtime, deadline, status):
    from opus_git_static_v6_20261103 import diagnostics
    from .transport import create_clients
    from . import campaign, preflight, technical
    status('zero_model_preflight_and_controls')
    preflight.run_source(runtime)
    claim(p.BUILD_OUTPUT/'MODEL_GATE.json', dict(utc=utc(), preflight_sha256=p.sha(p.BUILD_OUTPUT/'PREFLIGHT.json'),
        controls_sha256=p.sha(p.BUILD_OUTPUT/'CONTROLS.json'), first_model_not_yet_sent=True))
    runtime.luna, runtime.haiku, runtime.combined = create_clients(p.BUILD_OUTPUT/'transport', run_id=p.BUILD_RUN_ID,
        limits=p.BUILD_LIMITS, deadline=deadline, guard=runtime.guard)
    diagnostics.install(runtime.haiku, p.BUILD_OUTPUT)
    status('technical_preflight')
    technical.run(runtime)
    status('four_source_positions_two_at_once')
    sources = campaign.run(runtime, rows=p.source_positions())
    claim(p.BUILD_OUTPUT/'SOURCE_RESULT.json', dict(utc=utc(), **sources))
    status('skill_packaging')
    result = build(runtime)
    return dict(result, sources=sources)


def accounted(result):
    from . import campaign
    return bool(result) and result.get('passed') is True and campaign.accounted(result.get('sources'), p.source_positions())


def material():
    """Offline, after a passed build: the skill files unchanged, bound to the build run."""
    result = p.read(p.BUILD_OUTPUT/'SKILL_RESULT.json')
    if result.get('passed') is not True or p.read(p.BUILD_OUTPUT/'STATUS.json')['stage'] != 'completed':
        raise RuntimeError('No cleanly completed, passed build run')
    value = dict(files=result['files'], skill_sha256=result['skill_sha256'], selftest_passed=True,
                 frozen_at=time.time(), build_run_id=p.BUILD_RUN_ID, attempt=result['attempt'],
                 build_result_sha256=p.sha(p.BUILD_OUTPUT/'SKILL_RESULT.json'), human_edits=0)
    with p.SKILL_MATERIAL.open('x') as out:
        json.dump(value, out, ensure_ascii=False, indent=1)
    print(json.dumps(dict(skill_sha256=value['skill_sha256'], material_sha256=p.sha(p.SKILL_MATERIAL))))


def main(authorization):
    freeze = window.verify_freeze()
    return window.run(run_id=p.BUILD_RUN_ID, output=p.BUILD_OUTPUT, admission_root=p.BUILD_ADMISSION_ROOT,
        work_seconds=p.BUILD_WORK_SECONDS, cleanup_seconds=p.BUILD_CLEANUP_SECONDS, limits=p.BUILD_LIMITS,
        authorization=authorization, freeze=freeze, body=body, expected=accounted)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorization', type=Path)
    parser.add_argument('--material', action='store_true')
    args = parser.parse_args()
    if args.material:
        material()
    elif args.authorization:
        raise SystemExit(main(args.authorization))
    else:
        parser.error('Preparation does not authorize launch; use an explicitly approved authorization file')
