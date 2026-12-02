"""Three real Haiku requests that show whether the markers work: a write, a read within a conversation, and a read
of tools and system by a second conversation. The run's own client classes and profile; neutral text only.

Limits (its own run on the shared Haiku ledger): 12 requests, 3,000,000 tokens, 5 minutes. The cash limit of $1.50 is
what admission needs, since every request reserves about $1.00 until it settles; three short requests cost under $0.01.
Records usage numbers only, never request or reply text.
"""
import argparse
import json
from pathlib import Path
import time

from claude_platform_v1.client import native_tools
from claude_platform_v2.client import ClaudeClient
from model_providers_v2.native_tools import definitions
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_live_round_v1_20261109 import protocol as live
from . import adopt

HERE = Path(__file__).resolve().parent
RUN_ID = 'haiku-cache-probe1'
LIMITS = dict(budget_usd=1.5, max_requests=12, max_tokens=3_000_000, max_seconds=300)
SYSTEM = 'You are checking a small public fixture. Follow these rules.\n' + '\n'.join(
    f'Rule {n}: when a step asks for a command, call the program tool once with exactly that command, '
    f'wait for its output, and report the output in one short sentence without adding anything else.'
    for n in range(1, 41))
ASK = 'Call the program tool once with lang "bash" and code "pwd".'


def numbers(result):
    usage, cost = result.receipt['usage'], result.receipt['cost']
    return dict(request_id=result.request_id, stop_reason=result.receipt['stop_reason'],
                input_tokens=usage['input_tokens'], cache_read=usage['cache_read_input_tokens'],
                cache_written=usage['cache_creation_input_tokens'], output_tokens=usage['output_tokens'],
                total_tokens=cost['total_tokens'], estimated_usd=cost['estimated_usd'])


def main(record):
    client = ClaudeClient(config=live.HERE / 'haiku-5-5.toml', run_id=RUN_ID, line='opus', **LIMITS)
    adopt(verifier_cap.adopt(client, Path(record) / 'CAP_TRUNCATIONS.jsonl'))
    tools = native_tools(definitions('actor'))

    def ask(messages):
        return client.generate(system=SYSTEM, tools=tools, messages=messages, max_output_tokens=4000)
    first = ask([dict(role='user', content=ASK)])
    call = first.tool_calls[0]
    second = ask([dict(role='user', content=ASK), first.assistant_message(),
                  dict(role='user', content=[dict(type='tool_result', tool_use_id=call['id'], content='/app\n')])])
    other = ask([dict(role='user', content='Call the program tool once with lang "bash" and code "date".')])
    rows = dict(first=numbers(first), second_same_conversation=numbers(second), other_conversation=numbers(other))
    passed = (rows['first']['cache_written'] > 0
              and rows['second_same_conversation']['cache_read'] >= rows['first']['cache_written']
              and rows['other_conversation']['cache_read'] > 0)
    out = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), run_id=RUN_ID, limits=LIMITS, passed=passed,
               rows=rows, spent_usd=round(sum(r['estimated_usd'] for r in rows.values()), 6))
    (HERE / 'PROBE.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if passed else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--record', required=True, help='A directory outside the repository for the cut-off record')
    raise SystemExit(main(parser.parse_args().record))
