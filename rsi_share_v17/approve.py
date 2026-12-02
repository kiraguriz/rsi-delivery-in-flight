"""Write the approval of one v7 run (offline): no registration, model request, container or VM.

v7: the approval also binds the provider profile (its path and hash) and, for coordinator v1.20, names the model
route 'direct_provider' with direct_model_provider_allowed. The connection nonce stays because the coordinator
requires one for every registered run, although v7 opens no NRP connection.

Only after the user authorized the run and the package is frozen (prepare.py --freeze). The approval binds the
freeze and every file it lists, this coordinator's opus_adapter and activation, the block and, for a
continuation, every earlier run of that block. Then, by the operator:

    <venv>/python -B -m shared_nrp_v1_20.opus_adapter --approval APPROVAL --preflight
    <venv>/python -B -m shared_nrp_v1_20.registration --config shared_nrp_v1_20/ACTIVATION.json --approval APPROVAL

    <venv>/python -B -m rsi_share_v17.approve RUN_ID BLOCK "USER MESSAGE" [--resume-from RUN_ID ...]

v13: the formal runs are campaign runs (campaign.py), approved through the coordinator that runs them (--core, the
activation and opus_adapter of that coordinator; v1.30 for v13), with BLOCK given as "campaign":

    <venv>/python -B -m rsi_share_v17.approve RUN_ID campaign "USER MESSAGE" --core shared_nrp_v1_30 [--resume-from ...]

v16: a CPA run is the one CPA block (protocol.CPA_BLOCK) with its limits in the shared CPA ledger:

    <venv>/python -B -m rsi_share_v17.approve opus-cpaN 7 "USER MESSAGE" --core shared_nrp_v1_34
"""
import argparse
import json
import os
import secrets
from pathlib import Path

from rsiagent_return_v3.records import sha, utc
from . import protocol
from .protocol import INPUT_CAP, OUTPUT_CAP, PROFILE
from .adapter import BUDGET, CONTAINER_MEMORY_MB, CORE, MODEL_ROUTE, RUN_ID, RUNNER, campaign_chain, resume_chain

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APPROVALS = protocol.BASE / 'opus-approvals'


def approval(run_id, block, user_message, resume_from=(), context='', core=CORE):
    """The approval of one run, as write() stores it (tests check it against coordinator v1.20's own rules). v13:
    block 'campaign' approves a campaign run (no block of its own); core: the coordinator that runs it."""
    if not RUN_ID.fullmatch(run_id) or (protocol.BASE / run_id).exists() or (APPROVALS / f'{run_id}.json').exists():
        raise RuntimeError('A new, unused pilot run id is required')
    freeze = HERE / 'FREEZE.json'
    frozen = json.loads(freeze.read_text())
    activation = json.loads((ROOT / core / 'ACTIVATION.json').read_text())
    which = dict(mode='campaign') if block == 'campaign' else dict(block=block)
    a = dict(authorized=True, route='opus', scope='shared_opus_run_once', opus_runner=RUNNER, **which,
             resume_from=list(resume_from), run_id=run_id, output=str(protocol.BASE / run_id),
             confirmation=dict(user_message=user_message, utc=utc(), context=context),
             entrypoint=dict(module=RUNNER + '.adapter', freeze_path=str(freeze), freeze_sha256=sha(freeze)),
             adapter_sha256=sha(ROOT / core / 'opus_adapter.py'), session_id=activation['session_id'],
             socket=activation['socket'], resources_db=activation['resources_db'],
             coordinator_freeze_sha256=activation['freeze_sha256'], budget_mode='unbounded', budget=dict(BUDGET),
             container_memory_mb=CONTAINER_MEMORY_MB, input_cap=INPUT_CAP, output_cap=OUTPUT_CAP,
             provider_profile=dict(path=PROFILE.path, sha256=PROFILE.sha256), model_route=MODEL_ROUTE,
             direct_model_provider_allowed=True,
             connection_nonce=secrets.token_hex(32), files=dict(frozen['files'], **{str(freeze): sha(freeze)}))
    if block == 'campaign':
        campaign_chain(a)
        return a
    if block not in protocol.BLOCKS:
        raise RuntimeError('Not a pre-registered block')
    resume_chain(a)
    a['cpa_limits'] = dict(protocol.CPA_LIMITS['block'])     # v16: the block's limits in the shared CPA ledger
    return a


def write(run_id, block, user_message, resume_from=(), context='', core=CORE):
    a = approval(run_id, block, user_message, resume_from, context, core)
    path = APPROVALS / f'{run_id}.json'
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump(a, stream, indent=1, ensure_ascii=False)
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('run_id')
    parser.add_argument('block', type=lambda v: v if v == 'campaign' else int(v))
    parser.add_argument('user_message')
    parser.add_argument('--resume-from', nargs='*', default=[])
    parser.add_argument('--context', default='')
    parser.add_argument('--core', default=CORE)
    args = parser.parse_args()
    print(write(args.run_id, args.block, args.user_message, args.resume_from, args.context, args.core))
