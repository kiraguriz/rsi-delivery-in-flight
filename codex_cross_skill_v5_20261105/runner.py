"""The six receivers of qemu-alpine-ssh that the two stopped runs never started. No automatic start: an authorization bound
to this exact plan/freeze is required.

The peer skill must come unchanged from stage 1 (BUILD_RUN_ID), cleanly completed with a passed self-test and a
passed cleanup, and bound offline in SKILL_MATERIAL.json. The VM-stopped check and the 120 s quiet-host window
run before the run identity is consumed.
"""
import argparse
import json
from pathlib import Path
from . import protocol as p, window


def verify_package():
    freeze = window.verify_freeze()
    peer = p.read(p.SKILL_MATERIAL)
    build = p.read(p.BUILD_OUTPUT/'SKILL_RESULT.json')
    if not (build.get('passed') is True and peer.get('selftest_passed') is True
            and build['skill_sha256'] == peer['skill_sha256'] and build['files'] == peer['files']
            and peer['build_result_sha256'] == p.sha(p.BUILD_OUTPUT/'SKILL_RESULT.json')
            and p.read(p.BUILD_OUTPUT/'STATUS.json')['stage'] == 'completed'
            and p.read(p.BUILD_OUTPUT/'CLEANUP.json')['passed'] is True):
        raise RuntimeError('Peer skill not bound to a cleanly completed, passed build run')
    return freeze


def check():
    return dict(prepared=True, freeze_sha256=window.verify_freeze(), run_output_exists=p.OUTPUT.exists(),
        build_output_exists=p.BUILD_OUTPUT.exists(), skill_material=p.SKILL_MATERIAL.exists(),
        ledger=window.ledger_state(p.RUN_ID),
        pending=['Exact authorization file', 'Exclusive idle VM/global locks', 'Quiet host window before run identity',
                 'Stage 1 (controls, source positions, writer) passed and its skill bound offline',
                 'Fresh zero-model preflight and technical gate'])


def body(runtime, deadline, status):
    from opus_git_static_v6_20261103 import diagnostics
    from rsiagent_return_v3.records import claim, utc
    from .transport import create_clients
    from . import preflight, technical, campaign
    peer = p.read(p.SKILL_MATERIAL)
    status('zero_model_preflight')
    preflight.run(runtime, peer)
    claim(p.OUTPUT/'MODEL_GATE.json', dict(utc=utc(), preflight_sha256=p.sha(p.OUTPUT/'PREFLIGHT.json'),
        skill_sha256=peer['skill_sha256'], first_model_not_yet_sent=True))
    runtime.luna, runtime.haiku, runtime.combined = create_clients(p.OUTPUT/'transport', run_id=p.RUN_ID,
        limits=p.LIMITS, deadline=deadline, guard=runtime.guard)
    diagnostics.install(runtime.haiku, p.OUTPUT)
    status('technical_preflight')
    technical.run(runtime)
    status('six_remaining_positions_two_at_once')
    return campaign.run(runtime)


def accounted(result):
    """Every position ended exactly once, scored or unscored by one of the three counted endings; nothing else."""
    from .campaign import accounted as every_position
    return every_position(result)


def main(authorization):
    freeze = verify_package()
    return window.run(run_id=p.RUN_ID, output=p.OUTPUT, admission_root=p.ADMISSION_ROOT,
        work_seconds=p.WORK_SECONDS, cleanup_seconds=p.CLEANUP_SECONDS, limits=p.LIMITS,
        authorization=authorization, freeze=freeze, body=body, expected=accounted)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(), ensure_ascii=False, indent=2))
    elif args.authorization:
        raise SystemExit(main(args.authorization))
    else:
        parser.error('Preparation does not authorize launch; use --check or an explicitly approved authorization file')
