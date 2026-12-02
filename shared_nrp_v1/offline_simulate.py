"""Complete offline shared-pool wiring check, never a research result.

Real tokenizer + Unix broker + original LaneTransport + new Codex Campaign;
SyntheticSender and FakeEnvironment guarantee zero model/Docker/VM calls.
Run explicitly with --output pointing at a fresh, isolated offline directory.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from continuous_memory_executor_v2_1_1.nrp_profile import load_carryover
from continuous_memory_executor_v2_1_1.transport import SyntheticSender, digest
from skill_sharing_v1.common import ROOT
from skill_sharing_v1.model_io import ModelIO, real_estimator
from skill_sharing_v1.protocol import make_protocol
from skill_sharing_v1.synthetic import FakeEnvironment, CODE_A, CODE_B
from skill_sharing_v1.tasks import spec

from .broker import BrokerServer
from .client import SharedSender
from .codex_runner import Campaign
from .common import RUNTIME, save, sha
from .ledger import Ledger

PRIVATE = 'OFFLINE_PRIVATE_REASONING_MUST_NOT_ENTER_EXPERIENCE'
CODEX_RUN = 'offline-codex'
OPUS_RUN = 'offline-opus-workload'


def estimator_from_frozen_source():
    staging = json.loads((ROOT / 'nonsecurity_screen2/ASSET_STAGING.json').read_text())
    assets = Path(staging['runtime_root']) / 'assets/model'
    return real_estimator(assets,
        tokenizer_sha256=staging['model_assets']['tokenizer.json']['sha256'],
        template_sha256=staging['model_assets']['chat_template.jinja']['sha256'])


class OfflineProvider:
    """Inspect public wire messages; no cross-process ContextVar assumptions."""
    def __init__(self, ledger):
        self.ledger = ledger
        self.audit = []
        self.active = {'codex': 0, 'opus': 0}
        self.peaks = {'codex': 0, 'opus': 0, 'global': 0, 'context_tokens': 0, 'output_window_total': 0}
        self.overlap = asyncio.Event()
        self.sources = {letter: spec('source_' + letter)['prompt'] for letter in ('A', 'B')}

    def classify(self, body):
        messages = body['messages']
        system = messages[0].get('content', '') if messages[0]['role'] == 'system' else ''
        if system == 'OFFLINE_OPUS_WORKLOAD':
            return 'opus', 'workload', 'OPUS_SYNTHETIC_READY', 5
        if system.startswith('Extract reusable'):
            evidence = json.loads(messages[1]['content'])
            letter = next(k for k, prompt in self.sources.items() if evidence['source_task'] == prompt)
            if 'The code will be /work/memory/skill_' in system:
                payload = {'text': 'Synthetic public primitive; verify applicability.',
                    'code': CODE_A if letter == 'A' else CODE_B,
                    'check': ('from memory.skill_A import clip\nassert clip(0,10,2,8)==6\n' if letter == 'A'
                              else 'from memory.skill_B import newest\nassert newest([(1,0),(2,0)])==(2,0)\n')}
                kind = 'extract_skills_' + letter
            else:
                payload = {'text': 'Reuse a tested local primitive; preserve interval boundaries and explicitly rank versions.'}
                kind = 'extract_notes_' + letter
            return 'codex', kind, json.dumps(payload), 100
        if len(messages) == 1 and messages[0].get('content') == 'Reply READY.':
            return 'codex', 'technical', 'READY', 1
        initial = messages[1]['content']
        marker = '\nOptional prior experience (complete content):\n'
        task_prompt, supplied = initial.split(marker, 1)
        payloads = json.loads(supplied)
        if task_prompt in self.sources.values():
            kind, cost = 'source', 100
        elif not payloads:
            kind, cost = 'none', 6000
        elif any('code' in item for item in payloads.values()):
            kind, cost = 'skills', 1000
        else:
            kind, cost = 'notes', 3000
        first = not any(message['role'] == 'assistant' for message in messages)
        action = {'command': 'python /work/solution.py /public/data /work/output.json', 'done': False} if first else {'done': True}
        return 'codex', kind, json.dumps(action), cost

    async def __call__(self, body, attempt):
        route, kind, text, output_tokens = self.classify(body)
        self.active[route] += 1
        self.peaks[route] = max(self.peaks[route], self.active[route])
        self.peaks['global'] = max(self.peaks['global'], sum(self.active.values()))
        resources = self.ledger.snapshot()['resources']
        for key in ('context_tokens', 'output_window_total'):
            self.peaks[key] = max(self.peaks[key], resources[key])
        if self.active['codex'] == 4:
            self.overlap.set()
        try:
            if route == 'opus':
                # Keep four small independent calls alive until Codex reaches four.
                await asyncio.wait_for(self.overlap.wait(), timeout=20)
            await asyncio.sleep(.01)
            usage = {'prompt_tokens': 1, 'completion_tokens': output_tokens, 'total_tokens': output_tokens + 1}
            self.audit.append({'route': route, 'kind': kind, 'body_sha256': digest(body), **usage})
            return {'status': 200, 'headers': {}, 'body': {
                'model': 'MiniMaxAI/MiniMax-M3.1-Flash',
                'choices': [{'finish_reason': 'stop', 'message': {
                    'role': 'assistant', 'content': text, 'reasoning_content': PRIVATE}}], 'usage': usage}}
        finally:
            self.active[route] -= 1


async def simulate(output):
    output = Path(output).resolve()
    if output == RUNTIME or output.is_relative_to(RUNTIME):
        raise ValueError('Offline simulation cannot use the real coordinator runtime')
    if output.exists() and any(output.iterdir()):
        raise FileExistsError('Explicit offline output must be fresh')
    output.mkdir(parents=True, mode=0o700, exist_ok=True)
    output.chmod(0o700)
    began = time.monotonic()
    estimator = estimator_from_frozen_source()
    ledger = Ledger(output / 'requests.sqlite')
    nonces = {CODEX_RUN: os.urandom(32).hex(), OPUS_RUN: os.urandom(32).hex()}
    for run_id, route, calls, cap in [(CODEX_RUN, 'codex', 839, 8192), (OPUS_RUN, 'opus', 4, 64)]:
        ledger.register_run(run_id, route, max_requests=calls, max_input_tokens=calls * 15360,
            max_output_tokens=calls * cap, input_cap=15360, output_cap=cap,
            nonce_sha256=hashlib.sha256(nonces[run_id].encode()).hexdigest())
        ledger.activate_run(run_id)
    provider = OfflineProvider(ledger)
    upstream = SyntheticSender(provider)
    codex_dir = output / 'codex'
    codex_dir.mkdir()
    save(codex_dir / 'PROTOCOL.json', make_protocol())
    # Short temp socket avoids macOS's small sockaddr_un path ceiling.
    with tempfile.TemporaryDirectory(prefix='shared-nrp-offline-', dir='/tmp') as socket_dir:
        socket_path = Path(socket_dir) / 'broker.sock'
        server = BrokerServer(socket_path, sender=upstream, estimator=estimator, ledger=ledger)
        await server.start()
        codex_sender = SharedSender(socket_path, run_id=CODEX_RUN, connection_nonce=nonces[CODEX_RUN],
            journal_path=codex_dir / 'transport/shared_sender_requests.jsonl')
        opus_sender = SharedSender(socket_path, run_id=OPUS_RUN, connection_nonce=nonces[OPUS_RUN],
            journal_path=output / 'opus/shared_sender_requests.jsonl')
        model = ModelIO.__new__(ModelIO)
        model._initialize(codex_dir / 'transport', estimator=estimator, sender=codex_sender, ledger=load_carryover())
        opus_tasks = []
        try:
            for index in range(4):
                body = {'model': 'minimax', 'messages': [
                    {'role': 'system', 'content': 'OFFLINE_OPUS_WORKLOAD'},
                    {'role': 'user', 'content': 'synthetic independent workload ' + str(index)}],
                    'max_tokens': 64, 'stream': False, 'n': 1,
                    'chat_template_kwargs': {'reasoning_effort': 'high'}}
                opus_tasks.append(asyncio.create_task(opus_sender.send(body, 30)))
            report = await Campaign(codex_dir, model, FakeEnvironment, synthetic=True).run()
            await asyncio.gather(*opus_tasks)
            await model.drain(timeout=2)
            # Lookup uses journaled broker IDs after completion, never send again.
            looked_up = await codex_sender.lookup_journal()
            assert len(looked_up) == 57
            pool = ledger.snapshot()
            codex_totals = model.stream_totals()
            journal = codex_sender.journal_records()
            by_hash = defaultdict(list)
            for row in journal:
                by_hash[row['body_sha256']].append(row['request_id'])
            bindings = []
            for key, claim in model.transport.budget.records.items():
                raw_path = codex_dir / 'transport' / (hashlib.sha256(key.encode()).hexdigest() + '.request.json')
                body_hash = digest(json.loads(raw_path.read_text()))
                broker_id = by_hash[body_hash].pop()
                broker = looked_up[broker_id]
                assert claim['actual_usage']['prompt_tokens'] == broker['prompt_tokens']
                assert claim['actual_usage']['completion_tokens'] == broker['completion_tokens']
                assert claim['request_id'] != broker_id
                bindings.append({'request_key': key, 'transport_request_id': claim['request_id'],
                                 'broker_request_id': broker_id, 'body_sha256': body_hash})
            assert not any(by_hash.values())
            # Independent provider audit reconciles every physical dispatch by route/hash/usage.
            actual = Counter((r['route'], r['body_sha256'], r['prompt_tokens'], r['completion_tokens'])
                             for r in pool['requests'])
            expected = Counter((r['route'], r['body_sha256'], r['prompt_tokens'], r['completion_tokens'])
                               for r in provider.audit)
            assert actual == expected
            run_costs = {r['run_id']: r['charged_input_tokens'] + r['charged_output_tokens'] for r in pool['runs']}
            audit_tokens = sum(r['total_tokens'] for r in provider.audit)
            broker_tokens = sum(run_costs.values())
            assert broker_tokens == audit_tokens
            assert run_costs[CODEX_RUN] == codex_totals['charged_tokens']
            assert run_costs[OPUS_RUN] == 24
            assert len(provider.audit) == 61 and codex_totals['requests'] == 57
            assert report['stage'] == 'completed' and report['counts']['success'] == 26
            assert report['gate']['passed'] and report['started_denominator'] == 26
            assert provider.peaks['codex'] == 4 and provider.peaks['opus'] == 4 and provider.peaks['global'] == 8
            assert provider.peaks['context_tokens'] <= 367001 and provider.peaks['output_window_total'] <= 200000
            locks = sorted((codex_dir / 'positions').glob('*/PUBLIC_LOCK.json'))
            assert len(locks) == 26
            # Campaign keeps result rows separately; verify every locked hash against its durable RESULT.
            for lock in locks:
                result = json.loads((lock.parent / 'RESULT.json').read_text())
                assert result['public_lock_sha256'] == sha(lock)
                assert PRIVATE not in lock.read_text()
            for path in (codex_dir / 'library').glob('*.json'):
                assert PRIVATE not in path.read_text()
            for path in [codex_dir / 'transport/shared_sender_requests.jsonl', output / 'opus/shared_sender_requests.jsonl']:
                text = path.read_text()
                assert PRIVATE not in text and not any(nonce in text for nonce in nonces.values())
            save(output / 'AUDIT.json', {'provider_usage': provider.audit, 'request_id_bindings': bindings,
                                        'raw_message_content_included': False})
            summary = {'passed': True, 'synthetic': True, 'codex_stage': report['stage'],
                'codex_positions': report['started_denominator'], 'codex_synthetic_successes': report['counts']['success'],
                'codex_requests': codex_totals['requests'], 'opus_synthetic_requests': 4,
                'broker_synthetic_dispatches': len(provider.audit), 'route_charged_tokens': run_costs,
                'broker_charged_tokens': broker_tokens, 'independent_audit_tokens': audit_tokens,
                'codex_transport_charged_tokens': codex_totals['charged_tokens'],
                'peaks': provider.peaks, 'private_reasoning_excluded_from_library_and_public_locks': True,
                'public_locks_unchanged': 26, 'journal_broker_bindings_verified': len(bindings),
                'real_tokenizer': estimator.provenance, 'real_model_requests': 0, 'docker_operations': 0,
                'vm_operations': 0, 'real_opus_harbor_tested': False,
                'used_real_coordinator_database': False, 'elapsed_seconds': time.monotonic() - began,
                'limitations': ['FakeEnvironment returns expected fixtures; success counts are control-flow checks only.',
                    'Opus route ran four synthetic requests, not the real Opus method or Harbor.',
                    'Only shared broker, token estimation, accounting, isolation and campaign control flow were exercised.']}
            save(output / 'POOL_FINAL.json', pool)
            save(output / 'SUMMARY.json', summary)
            return summary
        finally:
            provider.overlap.set()
            if opus_tasks:
                await asyncio.gather(*opus_tasks, return_exceptions=True)
            await model.drain(timeout=2)
            model.close()
            opus_sender.close()
            await server.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(simulate(args.output))
    print(json.dumps({key: result[key] for key in ('passed', 'codex_positions', 'codex_requests',
          'opus_synthetic_requests', 'broker_charged_tokens', 'real_model_requests')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
