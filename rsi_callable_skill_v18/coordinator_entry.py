"""Manager child entry. Does not own or start the coordinator."""
import argparse
import asyncio
import json
from codex_runner_router_v29.router import validate_approval, run

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--approval',required=True);parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args()
    if args.preflight:
        validate_approval(args.approval)
        print(json.dumps(dict(passed=True,model_calls=0,container_calls=0)))
    else:raise SystemExit(asyncio.run(run(args.approval)))

if __name__=='__main__':main()
