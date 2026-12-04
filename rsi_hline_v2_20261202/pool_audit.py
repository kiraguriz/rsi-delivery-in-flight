"""Generate the H roster from public metadata and the shared exclusion list."""
import json
from pathlib import Path
import random

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'rsi_gline_design_v1_20261129/POOL_AUDIT.json'
EXCLUSIONS = HERE.parent / 'cleanup_followup_20261103/TASK_EXCLUSIONS.json'
SEED = 20261202
RULES = ('共用排除清单', '超过资源或时限', 'no-verified-solution 标签',
         'E、F 线正式配置', '已知工作目录缺陷')
FORMER = {'chess-best-move', 'llm-inference-batching-scheduler', 'largest-eigenval'}
SHORT = dict(line.split() for line in """adaptive-rejection-sampler ars
build-cython-ext cython
build-pmars pmars
caffe-cifar-10 caffe
cancel-async-tasks cancel
cobol-modernization cobol
code-from-image cfi
configure-git-webserver gitweb
constraints-scheduling constr
custom-memory-heap-crash cmhc
extract-moves-from-video emv
fix-git fixgit
gcode-to-text gcode
git-multibranch gitmulti
headless-terminal hterm
hf-model-inference hfmi
kv-store-grpc kvgrpc
large-scale-text-editing lste
log-summary-date-ranges logdate
mailman mail
make-doom-for-mips doom
make-mips-interpreter mipsint
modernize-scientific-stack modsci
mteb-retrieve mteb
multi-source-data-merger merger
nginx-request-logging nginx
path-tracing path
polyglot-c-py poly
pypi-server pypi
pytorch-model-cli ptcli
pytorch-model-recovery ptrec
query-optimize qopt
raman-fitting raman
regex-log relog
sparql-university sparql
sqlite-db-truncate sqltrunc
sqlite-with-gcov gcov
tune-mjcf mjcf
write-compressor wcomp""".splitlines())


def generate(rows, barred):
    removed, pool = [], []
    counts = [len(rows)] * (len(RULES) + 1)
    for row in sorted(rows, key=lambda r: r['task']):
        name, sec = row['task'], row['agent_seconds']
        conditions = (name in barred, row['cpu'] != 1 or float(row['memory'].removesuffix('G')) > 2 or sec > 1800,
                      'no-verified-solution' in row['tags'], name in FORMER, name == 'prove-plus-comm')
        if any(conditions):
            i = conditions.index(True)
            removed.append(dict(task=name, seconds=sec, reason=RULES[i]))
            for j in range(i+1, len(counts)):
                counts[j] -= 1
        else:
            pool.append(dict(task=name, short=SHORT[name], seconds=sec))
    random.Random(SEED).shuffle(pool)
    return dict(rules=RULES, counts=counts, removed=removed, seed=SEED,
                order=[r['task'] for r in pool], candidates=pool)


def audit():
    barred = json.loads(EXCLUSIONS.read_bytes())
    result = generate(json.loads(SOURCE.read_bytes())['tasks'], set(barred['security']['tasks'] + barred['bio']['tasks']))
    if result['counts'] != [72, 69, 44, 43, 40, 39] or len(set(SHORT.values())) != len(SHORT):
        raise ValueError('Candidate metadata or short names differ from draft 3')
    return result


if __name__ == '__main__':
    out = HERE / 'POOL_AUDIT.json'
    value = json.dumps(audit(), ensure_ascii=False, indent=2) + '\n'
    if out.exists() and out.read_text() != value:
        raise ValueError('Pool differs from existing audit')
    if not out.exists():
        with out.open('x') as f:
            f.write(value)
