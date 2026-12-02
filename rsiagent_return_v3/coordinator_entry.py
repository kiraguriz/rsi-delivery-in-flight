"""Claude may bind this entry to the new core; it never starts a manager."""
import argparse
import asyncio
import json
from codex_runner_router_v11.router import validate_approval,run

def main():
    p=argparse.ArgumentParser();p.add_argument('--approval',required=True);p.add_argument('--preflight',action='store_true')
    a=p.parse_args()
    if a.preflight:
        validate_approval(a.approval)
        print(json.dumps(dict(passed=True,model_calls=0,container_calls=0)))
    else:raise SystemExit(asyncio.run(run(a.approval)))

if __name__=='__main__':main()
