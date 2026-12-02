"""A fixed exploratory cross-task sample; no cumulative execution ceilings."""
import hashlib
import json
import random
import tomllib
from pathlib import Path
from .records import sha

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
PREP = BASE/'tb2-screen15-preparation'
TASKS = PREP/'tasks'
SOURCE = 'pytorch-model-recovery'
TARGET = 'pytorch-model-cli'
TB_COMMIT = '69671fbaac6d67a7ef0dfec016cc38a64ef7a77c'
INPUT_CAP, OUTPUT_CAP = 262144, 16384
CONTEXT_POOL, API_LANES = 367001, 4
REQUEST_SECONDS = 2400
REPEATS = 6
RUN_ID='codex-rsi19'
OUTPUT=BASE/RUN_ID
IMAGE_IDS = {
    SOURCE: 'sha256:83efba8d1a163dfe62694789e271ed55010509b6deabbf2d7d6472b40ca8d69a',
    TARGET: 'sha256:c996884b5fb5fb2c0c07d67da2c4f974f271f07234ed28e1a868240375c57a67',
}

def public_task(name):
    if name not in IMAGE_IDS:
        raise ValueError('Task is outside the prospective pair')
    root = PREP/'public-review'/name
    meta = tomllib.loads((root/'task.toml').read_text())
    if meta['environment']['memory'] != '2G' or meta['environment']['cpus'] != 1:
        raise RuntimeError('Native task resource declarations changed')
    return dict(task=name, instruction=(root/'instruction.md').read_text(),
                image=IMAGE_IDS[name], metadata=meta,
                public_files={str(root/n): sha(root/n) for n in
                              ('instruction.md', 'task.toml', 'environment/Dockerfile')})

def positions():
    # Seed pairing balances sampling; it does not guarantee deterministic serving.
    rng = random.Random(2026102617)
    rows = []
    for rep in range(1, REPEATS+1):
        arms = ['none', 'memory']; rng.shuffle(arms)
        seed = int.from_bytes(hashlib.sha256(f'rsi-return-1:{rep}'.encode()).digest()[:4], 'big') & 0x7fffffff
        rows.extend(dict(id=f'p{rep:02d}-{arm}', pair=rep, arm=arm, seed=seed,
                         task=TARGET) for arm in arms)
    return rows

def manifest():
    return dict(schema='rsiagent-return-protocol/1',run_id=RUN_ID,output=str(OUTPUT),source=SOURCE, target=TARGET,
                positions=positions(), source_learning='official_phase2_curriculum_review',
                phase1_broad_pretraining=False, evaluator='original_TB2_sealed',
                model='MiniMaxAI/MiniMax-M3.1-Flash', reasoning_effort='high',
                no_cumulative_limits=True, budget_mode='unbounded',
                budget=dict(requests=None, input_tokens=None, output_tokens=None, wall_seconds=None),
                per_task_replies=None, per_task_wall_seconds=None,
                input_cap=INPUT_CAP, output_cap=OUTPUT_CAP, request_seconds=REQUEST_SECONDS,
                request_lanes=API_LANES, target_workers=2, container_limit=4,
                memory_mb_per_container=2048, cpu_per_container=1,
                tb2_commit=TB_COMMIT, tasks={t: public_task(t) for t in (SOURCE,TARGET)})
