"""Admit one frozen, pre-Actor checkpoint; never replay a sent request.

Private histories and notes are transported opaquely. This module executes no
saved model program and imports no sealed benchmark grader or score.
"""
import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from .records import claim, sha, tree, utc


def require(ok, message):
    if not ok:
        raise RuntimeError('Source continuation: ' + message)


def read(path):
    return json.loads(Path(path).read_text())


def notes_from_program(path):
    # This exact quoted heredoc is a literal write, not shell expansion. Never
    # execute the surrounding program to recover the private notebook.
    text = Path(path).read_text()
    hits = re.findall(r"^cat > /home/user/curriculum_notes.md <<'EOF'\n(.*?)\nEOF$",
                      text, re.M | re.S)
    require(len(hits) == 1, 'missing or ambiguous literal Curriculum notes')
    return hits[0] + '\n'


def inspect_boundary(old):
    from .bootstrap import activate
    activate()
    from explore.practice_loop import _read_memory_tree, _manifest, _parse_handoff
    from explore.unified_evolution import _PHASE2_CURRICULUM_TOKEN
    from explore.practice_evidence_recovery import paired
    from .protocol import public_task, SOURCE
    old = Path(old)
    source = old/'source'
    cycle = source/'evolution_cycles/cycle_001'
    episode = cycle/'episodes/ep001'
    segment = cycle/'curriculum/turn_001/segment_000'
    require(not list((old/'positions').glob('*/START.json')), 'receiver already started')
    require(not (source/'MEMORY_FREEZE.json').exists(), 'source already finalized')
    require(sorted(p.name for p in (source/'target_cycles').iterdir()) == ['cycle_001'], 'target boundary changed')
    require(sorted(p.name for p in (source/'evolution_cycles').iterdir()) == ['cycle_001'], 'evolution boundary changed')
    require(sorted(p.name for p in (cycle/'episodes').iterdir()) == ['ep001'], 'practice count changed')
    require(sorted(p.name for p in episode.iterdir()) == ['fixtures', 'project.md'], 'practice Actor already started')
    require(sorted(p.name for p in (cycle/'curriculum').iterdir()) == ['turn_001'], 'Curriculum boundary changed')
    require(not list(source.rglob('audit_rejects.jsonl')), 'source has boundary rejections')
    stop = read(old/'STOP_RECORD.json')
    require(stop['error'] == 'InfrastructureFailure' and
            "TypeError: '<' not supported between instances of 'NoneType' and 'NoneType'" in stop['detail'],
            'different interruption requires fresh review')
    state = read(cycle/'state.json')
    require(state['status'] == 'infra' and state['projects'] == 1 and state['learning_experiences'] == 0,
            'not the pre-Actor boundary')
    target = read(source/'target_cycles/cycle_001/result.json')
    require(target['status'] == 'done' and target['verifier_route'] == 'HANDOFF', 'source target lacks independent PASS')
    trigger = read(cycle/'trigger/outcome.json')
    require(trigger['verifier_outcome'] == 'PASS' and trigger['trigger_authority'] == 'phase2_outcome_protocol',
            'learning trigger changed')
    require(trigger['target'] == public_task(SOURCE)['instruction'], 'source task changed')
    memory = _read_memory_tree(str(source/'memory'))
    require(_manifest(memory) == trigger['memory_before'] == state['memory_manifest'] and
            memory == _read_memory_tree(str(cycle/'memory')), 'committed memory chain differs')
    project = _parse_handoff((episode/'project.md').read_text(), _PHASE2_CURRICULUM_TOKEN)
    require(project is not None and project.token == 'PROJECT' and bool(project.body), 'published PROJECT missing')
    require({p.name for p in (episode/'fixtures').iterdir()} ==
            {'materials.ROOTS.json', 'materials.MANIFEST.sha256', 'materials.SYMLINKS.json', 'materials.tgz'},
            'fixture capture incomplete')
    transcript = read(segment/'transcript.json')
    history = transcript['messages']
    require(paired(history) and len(history) == 50 and read(segment/'result.json')['status'] == 'done',
            'Curriculum publication incomplete')
    require(read(segment/'iter_20/trace_meta.json')['exit_code'] == 0 and
            read(segment/'iter_24/trace_meta.json')['exit_code'] == 0, 'notes write/check failed')
    notes = notes_from_program(segment/'iter_20/program.sh')
    sizes = re.findall(r'^\s*(\d+)\s+/home/user/curriculum_notes.md\s*$',
                       (segment/'iter_24/trace.txt').read_text(), re.M)
    require(sizes == [str(len(notes.encode()))], 'published notebook byte witness differs')
    programs = sorted(segment.glob('iter_*/program.*'))
    mentions = [p.parent.name for p in programs if 'curriculum_notes.md' in p.read_text()]
    require(mentions == ['iter_20', 'iter_24'] and
            all(line == 'wc -c /home/user/project_next.md /home/user/curriculum_notes.md'
                for line in (segment/'iter_24/program.sh').read_text().splitlines() if 'curriculum_notes.md' in line),
            'notes may have changed after their literal publication')
    start = next(json.loads(line)['utc'] for line in (source/'EVENTS.jsonl').read_text().splitlines()
                 if json.loads(line)['kind'] == 'TARGET_STARTED')
    wall = (datetime.fromisoformat(stop['utc']) - datetime.fromisoformat(start)).total_seconds()
    require(wall > 0, 'invalid predecessor active wall time')
    return dict(memory=memory, trigger=trigger, history=history, notes=notes,
                project=project.body, prior_wall_seconds=wall, target_status=target['status'])


def make_plan(old, destination):
    from .analyze import costs
    old = Path(old).resolve()
    data = inspect_boundary(old)
    usage = costs(old)
    require(usage['all']['requests'] == 187 and usage['all']['exact_total'] == 10826371 and
            usage['all']['unknown'] == usage['all']['other'] == usage['all']['estimated_total'] == 0,
            'predecessor request reconciliation differs')
    require(usage['source'] == usage['all'], 'predecessor contains non-source calls')
    files = {}
    for folder in ('source', 'requests'):
        files.update({str(old/folder/name): digest for name, digest in tree(old/folder).items()})
    for name in ('STOP_RECORD.json', 'PUBLIC_LOCK.json', 'REPORT.json', 'CAMPAIGN.json', 'ANALYSIS.json'):
        files[str(old/name)] = sha(old/name)
    claim(destination, dict(schema='rsi-source-continuation/1', utc=utc(), predecessor=str(old),
          predecessor_run_id=old.name, boundary='first_published_project_before_actor', files=files,
          prior_costs=usage, prior_source_wall_seconds=data['prior_wall_seconds'],
          wall_basis='First TARGET_STARTED to STOP_RECORD; excludes repair/waiting time',
          memory_files=tree(old/'source/memory'), curriculum_history_messages=len(data['history']),
          notes_sha256=hashlib.sha256(data['notes'].encode()).hexdigest(),
          notes_bytes=len(data['notes'].encode()), replayed_requests=0, receiver_positions_started=0))


def validate_plan(path):
    plan = read(path)
    require(plan['schema'] == 'rsi-source-continuation/1', 'unsupported checkpoint schema')
    for name, digest in plan['files'].items():
        require(sha(name) == digest, 'preserved input changed: ' + name)
    data = inspect_boundary(plan['predecessor'])
    require(hashlib.sha256(data['notes'].encode()).hexdigest() == plan['notes_sha256'], 'notes identity differs')
    require(data['prior_wall_seconds'] == plan['prior_source_wall_seconds'], 'source wall receipt differs')
    from .analyze import costs
    require(costs(plan['predecessor']) == plan['prior_costs'], 'cost carry-forward differs')
    return plan, data


@dataclass
class BeforeActorBoundary:
    root: Path
    trigger: dict
    memory: dict
    pending_practice: dict
    plan_path: Path
    projects: int = 0
    curriculum_memory_access: str = 'read_only'

    def validate_evolution(self, root, target, memory, report, diagnosis, authority, outcome):
        t = self.trigger
        require(Path(root).resolve() == self.root.resolve(), 'wrong recovery destination')
        require((target, memory, report, diagnosis, authority, outcome) ==
                (t['target'], self.memory, t['verifier_report'], t['actor_learning_diagnosis'],
                 t['trigger_authority'], t['verifier_outcome']), 'recovery trigger changed')


def restore(path, root, session):
    plan, data = validate_plan(path)
    root = Path(root)
    require(not root.exists() or not any(root.iterdir()), 'destination is not empty')
    shutil.copytree(Path(plan['predecessor'])/'source', root, dirs_exist_ok=True)
    require(tree(root) == tree(Path(plan['predecessor'])/'source'), 'checkpoint copy differs')
    session.history = data['history']
    session.notes = data['notes']
    session.turns = 1
    cycle = root/'evolution_cycles/cycle_001'
    boundary = BeforeActorBoundary(cycle, data['trigger'], data['memory'],
                 {'resume_kind': 'before_actor', 'project': data['project']}, Path(path).resolve())
    receipt = dict(schema='rsi-source-continuation-receipt/1', utc=utc(), plan=str(Path(path).resolve()),
                   plan_sha256=sha(path), predecessor_run_id=plan['predecessor_run_id'],
                   predecessor_costs=plan['prior_costs'],
                   prior_source_wall_seconds=plan['prior_source_wall_seconds'],
                   notes_sha256=plan['notes_sha256'], replayed_requests=0,
                   boundary='first_published_project_before_actor')
    claim(root.parent/'SOURCE_CONTINUATION.json', receipt)
    return data, boundary


def prior_costs(output):
    receipt_path = Path(output)/'SOURCE_CONTINUATION.json'
    if not receipt_path.exists():
        return {}
    receipt = read(receipt_path)
    require(sha(receipt['plan']) == receipt['plan_sha256'], 'continuation plan changed')
    plan = read(receipt['plan'])
    require(receipt['predecessor_costs'] == plan['prior_costs'], 'carry-forward receipt changed')
    return plan['prior_costs']
