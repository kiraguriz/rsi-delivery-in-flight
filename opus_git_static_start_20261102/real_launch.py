"""Activate the real-file technical fixture; never bypass peer acceptance."""
import argparse
from . import launch,real_marker
from opus_git_static_ready_20261102 import protocol as p

def check():
    frozen=p.read(launch.HERE/'FREEZE.real.json')
    for name,h in frozen['files'].items():
        if p.sha(name)!=h:raise RuntimeError('Real-file activation drift: '+name)
    if not p.read(launch.HERE/'REAL_OFFLINE_VALIDATION.json')['passed']:
        raise RuntimeError('Real-file offline validation missing')
    return launch.check()

def main():
    checked=check();saved=launch.technical
    import uuid
    from rsiagent_return_v3.records import claim,utc
    attempt=launch.HERE/'real_activation_attempts'/(uuid.uuid4().hex+'.json')
    binding=dict(utc=utc(),real_freeze_sha256=p.sha(launch.HERE/'FREEZE.real.json'),
        authorization_sha256=p.sha(launch.AUTH),technical_generation_cap=4,
        scientific_protocol_unchanged=True,original_check=checked)
    claim(attempt,binding)
    try:
        launch.technical=real_marker
        return launch.main()
    finally:
        launch.technical=saved
        if p.OUTPUT.exists():
            claim(p.OUTPUT/'REAL_FIXTURE_BINDING.json',dict(attempt=str(attempt),sha256=p.sha(attempt),**binding))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true')
    parser.add_argument('--start',action='store_true');args=parser.parse_args()
    if args.check:
        import json
        print(json.dumps(check(),ensure_ascii=False,indent=2))
    elif args.start:raise SystemExit(main())
    else:parser.error('Conditional start requires --start and verified peer acceptance')
