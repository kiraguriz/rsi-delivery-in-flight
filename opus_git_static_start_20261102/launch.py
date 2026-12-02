"""Wait for independently checked peer acceptance and handoff before activation."""
import argparse
from pathlib import Path
from opus_git_static_ready_20261102 import protocol as p,runner as original,technical as prior_technical
from . import technical

HERE=Path(__file__).resolve().parent
AUTH=p.HERE/'AUTHORIZATION.json'
GATE=HERE/'PEER_ACCEPTANCE.json'

def peer_gate(path=GATE):
    gate=p.read(path)
    for key in ('passed','technical_chain_passed','peer_terminal','handoff_received','cleanup_verified'):
        if gate.get(key) is not True:raise RuntimeError('Peer acceptance/handoff incomplete: '+key)
    if gate.get('peer_thread_id')!='01a19e06-75c8-7542-81a0-3bfe083d17ff' or not gate.get('evidence_files'):
        raise RuntimeError('Missing exact peer evidence binding')
    for name,h in gate['evidence_files'].items():
        if p.sha(name)!=h:raise RuntimeError('Peer evidence changed: '+name)
    return gate

def check():
    original_freeze=original.verify_package()
    auth=p.read(AUTH);original.validate_approval(auth,original_freeze,original.ledger_state())
    if not auth.get('conditional_on_peer_interface_acceptance_and_handoff'):
        raise RuntimeError('Conditional approval absent')
    frozen=p.read(HERE/'FREEZE.json')
    if frozen['approved_plan_sha256']!=p.sha(p.HERE/'PLAN.json') or frozen['original_freeze_sha256']!=original_freeze:
        raise RuntimeError('Scientific protocol binding changed')
    for name,h in frozen['files'].items():
        if p.sha(name)!=h:raise RuntimeError('Activation source changed: '+name)
    if not p.read(HERE/'OFFLINE_VALIDATION.json')['passed']:raise RuntimeError('Activation checks missing')
    gate=peer_gate()
    if p.OUTPUT.exists():raise RuntimeError('Original run identity already consumed')
    return dict(passed=True,peer_gate_sha256=p.sha(GATE),activation_freeze_sha256=p.sha(HERE/'FREEZE.json'),
        original_freeze_sha256=original_freeze,run_id=p.RUN_ID,original_budget_and_clock_policy_unchanged=True)

def main():
    checked=check()
    from rsiagent_return_v3.records import claim,utc
    import uuid
    attempt=HERE/'activation_attempts'/(uuid.uuid4().hex+'.json')
    claim(attempt,dict(utc=utc(),**checked,user_authorization_sha256=p.sha(AUTH),
        science_unchanged=True,technical_only_change='Fixed tools; first turn tool_choice none; signed history intact'))
    saved=prior_technical.run
    try:
        prior_technical.run=technical.run  # Isolated process binding, no old file changes.
        return original.main(AUTH)
    finally:
        prior_technical.run=saved
        if p.OUTPUT.exists():
            claim(p.OUTPUT/'ACTIVATION_BINDING.json',dict(attempt=str(attempt),sha256=p.sha(attempt),**checked))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true')
    parser.add_argument('--start',action='store_true');args=parser.parse_args()
    if args.check:
        import json
        print(json.dumps(check(),ensure_ascii=False,indent=2))
    elif args.start:raise SystemExit(main())
    else:parser.error('Use --check; --start additionally requires verified peer handoff')
