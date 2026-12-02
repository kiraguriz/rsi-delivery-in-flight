import copy
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import subprocess
import threading
import time
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, skill, skillbuild, window, campaign, analyze, runner, position, transport, verifier_cap
from . import technical, preflight, qemu, controls
from . import runtime as own_runtime
from opus_luna_screen_v2_20261103.test_screen import ScreenFixtureRuntime as LunaScreenFixtureRuntime, OwnDrainBackend
from opus_luna_screen_v2_20261103.test_screen import grade_fixture
from opus_static_value_20261102.test_lifecycle import FixtureRuntime, fixture_archive
from rsi_share_v33 import lanes
from rsi_share_v33.client import CPAError, KnownIncompleteAssessment
from llm.client import install_transport
from rsiagent_return_v3.records import claim

FILES = {'README.md': 'Run bash /opt/peer-skill/run.sh to reach the login prompt.\n',
         'run.sh': '#!/bin/bash\nset -e\n[ "$1" = --help ] && echo "usage: run.sh [--port N]" && exit 0\necho started\n',
         'selftest.sh': '#!/bin/bash\nset -e\nbash "$(dirname "$0")/run.sh" | grep -q started && echo SELFTEST_PASS\n'}


def jsonl(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def blocks(files):
    return ''.join(f'=== FILE {name} ===\n{text}=== END FILE ===\n' for name, text in files.items())


def peer_material(tmp_path, files=FILES):
    value = dict(files=files, skill_sha256=skill.digest(files), selftest_passed=True, frozen_at=time.time()-60,
                 build_run_id=p.BUILD_RUN_ID, attempt=1, build_result_sha256='synthetic', human_edits=0)
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path/'SKILL_MATERIAL.json'
    path.write_text(json.dumps(value))
    return path, value


def approved(**extra):
    return dict(approved_by_user=True, run_ids=[p.RUN_ID], user_approval_text='synthetic, local test only',
                plan_sha256=p.sha(p.HERE/'PLAN.json'), freeze_sha256='frozen', accepted_retained_unknown_ids=[], **extra)


def utc_of(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


class CodexDrainBackend(OwnDrainBackend):
    """opus-luna-screen2's fixture backend, cutting a verifier off with this package's own CapTruncation."""
    def chat(self, **kwargs):
        if kwargs['model'] == 'rsi/verifier' and self.position in self.runtime.truncate:
            rid = self.position+'-verifier-cut'
            self.runtime.insert(rid, 'known')
            raise verifier_cap.CapTruncation(rid, [rid+'-a', rid+'-b', rid])
        return super().chat(**kwargs)


class ScreenFixtureRuntime(LunaScreenFixtureRuntime):
    """opus-luna-screen2's fixture, with receipts that name the position a request was sent for (as opus-hard-screen4)."""
    def __init__(self, root):
        super().__init__(root)
        for path in self.paths.values():
            with sqlite3.connect(path) as db:
                db.execute('ALTER TABLE calls ADD COLUMN receipt TEXT')

    def insert(self, rid, state, receipt=None, provider='luna'):
        columns, values = 'id,run_id,state,reserved_tokens,reserved_usd', [rid, self.run_id, state, 1178000, .306]
        if receipt is not None:
            columns += ',receipt'
            values.append(json.dumps(receipt))
        with sqlite3.connect(self.paths[provider]) as db:
            db.execute(f'INSERT INTO calls({columns}) VALUES({",".join("?"*len(values))})', values)

    def backend(self, position):
        b = CodexDrainBackend(self, position)
        with self.mutex:
            self.backends.append(b)
            self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat)
        lane.backend = b
        lane.fatal = threading.Event()
        return lane


# ---- plan, task and the reused skill ----------------------------------------------------------

def test_plan_sixteen_positions_in_alternating_pairs_and_caps_cover_reservations():
    rows = p.positions()
    assert len(rows) == 16 and len({r['id'] for r in rows}) == 16 and all(r['task'] == p.TASK for r in rows)
    for i in range(1, p.PAIRS+1):
        assert sorted(r['arm'] for r in rows if r['pair'] == i) == ['N', 'S']
    assert [rows[2*i]['arm'] for i in range(p.PAIRS)] == ['N', 'S']*4
    haiku_risk = 1.0+p.VERIFIER_OUTPUT_CAP*2.5/1e6
    # one Luna and one Haiku request of each position in flight, plus the two unknowns a run may keep
    assert p.LIMITS['budget_usd'] >= p.WORKERS*(haiku_risk+.306)+2*.306+2
    assert p.BUILD_LIMITS['budget_usd'] >= p.WORKERS*(haiku_risk+.306)+2*.306+1
    # git-multibranch's worst position, with a verifier that could never confirm, used 3.1M tokens and about 60 requests
    assert p.LIMITS['max_tokens'] >= 6*2_000_000+4*1_178_000+2*1_032_000 and p.LIMITS['max_requests'] >= 6*60
    assert p.BUILD_LIMITS['max_tokens'] >= 4*3_100_000 and p.BUILD_LIMITS['max_requests'] >= 4*60+p.WRITER_ATTEMPTS
    assert p.VERIFIER_OUTPUT_CAP == 32000 and p.CAP_RESAMPLES == 2
    # three rounds of two positions at the 900 s limit, a verifier overrun, the export and the native score fit with margin
    assert p.WORK_SECONDS-900 >= 3*1500*1.5 and p.BUILD_WORK_SECONDS-900 >= 2*1500+3*(900+p.SELFTEST_SECONDS)+1500 and p.LINE == 'codex'
    assert p.PAIRS_MIN == 6 and p.UNKNOWN_POSITIONS_MAX == 2 and p.SKILL_RAN_FRACTION == .5 and p.TIME_RATIO_MAX == .7
    assert p.TECHNICAL_GENERATIONS == 6 and p.CPA_RETRY_AFTER_MAX == 300 and p.SEED not in (2026110401, 2026110403, 2026110407)
    assert p.RUN_ID == 'codex-cross-skill3' and p.STOPPED_RUN_ID == 'codex-cross-skill1' and p.SECOND_STOPPED_RUN_ID == 'codex-cross-skill2' and p.BUILD_RUN_ID == 'codex-cross-source3' and p.ACTOR_SECONDS == 900
    assert p.WORKERS == 2 and p.VM_GIB == 8 and p.VM_CPUS == 6 and p.WRITER_ATTEMPTS == 3
    assert not p.OUTPUT.exists() and p.BUILD_OUTPUT.exists() and p.SKILL_MATERIAL.exists()
    plan = p.read(p.HERE/'PLAN.json')
    assert plan == json.loads(json.dumps(p.plan(), ensure_ascii=False))


def test_source_positions_are_four_with_nothing_added():
    rows = p.source_positions()
    assert [r['id'] for r in rows] == [f'source-{i}' for i in range(1, 5)]
    assert all(r['arm'] == 'N' and r['task'] == p.SOURCE_TASK for r in rows)
    assert len({r['seed_label'] for r in rows+p.positions()}) == 20


def test_plan_states_what_changed_from_v4_and_why():
    plan = p.plan()
    gate = plan['gate']
    assert gate['S_median_first_submission_seconds_at_most_fraction_of_N'] == .7 and 'before any data' in gate['threshold_why']
    assert gate['S_final_success_at_least_N'] and 'S_first_submission_success_at_least_N' not in gate
    assert 'ACTOR_SECONDS' in gate['first_submission_seconds']
    assert 'Not archived or scored' in plan['first_submission']['no_archive']
    for key in ('verifier_cap', 'luna_incomplete', 'input_bound'):
        assert 'scored as it is' in plan[key]['rule'], key
    assert 'unscored' in plan['luna_unknown']['rule'] and plan['luna_unknown']['positions_max'] == 2
    assert 'native score decides' in plan['native_score_rule']
    assert plan['second_judgment']['rule'].startswith('Both must hold') and 'never changing' in plan['second_judgment']['rule']
    changes = plan['environment_changes']
    assert changes['library']['sha256'] == p.LIBRARY_SHA256 and changes['vm_gib'] == 8 and changes['workers'] == 2
    assert changes['container_memory_bytes'] == 4*1024**3 and '282' in changes['library']['why']
    controls_plan = plan['stage1']['controls']
    assert controls_plan['ssh_max_seconds'] == 600 and controls_plan['login_max_seconds'] == 300 and 'before its first model' in controls_plan['failed']
    writer = plan['stage1']['writer']
    assert 'receiving task' in writer['never'] and 'native score' in writer['never'] and 'whatever' in writer['sees']
    assert plan['concurrent_positions'] == 2 and plan['vm']['memory_gib'] == 8
    assert '批准' in plan['authorization'] and any('contains the source task' in x for x in plan['limitations'])
    assert any('ld.so.preload' in x for x in plan['limitations'])


def test_tasks_are_not_excluded_their_envelopes_hold_and_the_environment_is_the_same():
    exclusions = p.read(p.EXCLUSIONS)
    for name in (p.SOURCE_TASK, p.TASK):
        assert name not in {t for k in ('security', 'bio') for t in exclusions[k]['tasks']}
        meta = p.task(name)
        assert meta['image'] == p.IMAGE_REFS[name] and meta['actor_seconds'] == 900 and meta['metadata']['environment']['memory'] == '4G'
        assert '/app/alpine.iso' in meta['instruction'] and all(f in meta['instruction'] for f in p.PUBLIC_FILES)
    with pytest.raises(ValueError, match='Two tasks'):
        p.task('tune-mjcf')
    evidence = p.read(p.ROOT/'codex_cross_skill_design_20261105/PUBLIC_EVIDENCE.json')
    assert evidence['identical_layers'] is True
    manifest = p.read(p.TASK_MANIFEST)
    assert manifest['solution_not_fetched'] and not any('/solution/' in k for k in manifest['files'])
    for name, digest in manifest['files'].items():
        assert p.sha(p.PREPARATION/'tasks'/name) == digest


def test_the_library_is_the_probe_built_one():
    assert p.sha(p.LIBRARY) == p.LIBRARY_SHA256 == p.sha(p.BASE/'codex-qemu-probe2/nosignalfd.so')
    assert p.sha(p.LIBRARY_SOURCE) == p.sha(p.ROOT/'codex_qemu_probe_v2_20261105/nosignalfd.c')
    assert p.read(p.PROBE_EVIDENCE)['single']['login_seen'] is True


def test_unapproved_or_mismatched_package_cannot_start():
    fake = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError, match='User launch'):
        window.validate_approval(dict(approved_by_user=False), 'frozen', fake, p.RUN_ID)
    for key, value in (('plan_sha256', 'other'), ('freeze_sha256', 'other'), ('run_ids', ['codex-cross-skill2'])):
        with pytest.raises(RuntimeError, match='User launch'):
            window.validate_approval(dict(approved(), **{key: value}), 'frozen', fake, p.RUN_ID)
    window.validate_approval(approved(), 'frozen', fake, p.RUN_ID)
    for run_id in (p.BUILD_RUN_ID, p.STOPPED_RUN_ID, p.SECOND_STOPPED_RUN_ID, 'opus-hard-screen5'):
        with pytest.raises(RuntimeError, match='User launch'):
            window.validate_approval(approved(), 'frozen', fake, run_id)


def test_new_unknown_requires_explicit_acceptance_and_run_id_is_single_use():
    state = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    state['haiku']['unresolved'] = [dict(id='new-unknown', state='unknown', reserved_tokens=1032000, reserved_usd=1.08)]
    before = copy.deepcopy(state)
    with pytest.raises(RuntimeError, match='explicit review'):
        window.validate_approval(approved(), 'frozen', state, p.RUN_ID)
    window.validate_approval(dict(approved(), accepted_retained_unknown_ids=['new-unknown']), 'frozen', state, p.RUN_ID)
    assert state == before
    state['haiku']['unresolved'][0]['state'] = 'pending'
    with pytest.raises(RuntimeError, match='Unexpected'):
        window.validate_approval(approved(), 'frozen', state, p.RUN_ID)
    used = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    used['luna']['own_calls'] = 1
    with pytest.raises(RuntimeError, match='already used'):
        window.validate_approval(approved(), 'frozen', used, p.RUN_ID)


def test_runner_requires_the_skill_from_a_cleanly_completed_passed_build(tmp_path, monkeypatch):
    monkeypatch.setattr(window, 'verify_freeze', lambda: 'frozen')
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path/'build')
    path, peer = peer_material(tmp_path)
    monkeypatch.setattr(p, 'SKILL_MATERIAL', path)
    (tmp_path/'build').mkdir()
    (tmp_path/'build/SKILL_RESULT.json').write_text(json.dumps(dict(passed=True, files=FILES, skill_sha256=skill.digest(FILES))))
    (tmp_path/'build/STATUS.json').write_text(json.dumps(dict(stage='completed')))
    (tmp_path/'build/CLEANUP.json').write_text(json.dumps(dict(passed=True)))
    with pytest.raises(RuntimeError, match='not bound'):
        runner.verify_package()
    path.write_text(json.dumps(dict(peer, build_result_sha256=p.sha(tmp_path/'build/SKILL_RESULT.json'))))
    assert runner.verify_package() == 'frozen'
    for name, value in (('STATUS.json', dict(stage='stopped_requires_review')), ('CLEANUP.json', dict(passed=False))):
        good = (tmp_path/'build'/name).read_text()
        (tmp_path/'build'/name).write_text(json.dumps(value))
        with pytest.raises(RuntimeError, match='not bound'):
            runner.verify_package()
        (tmp_path/'build'/name).write_text(good)


# ---- delivery and the skill files --------------------------------------------------------------

@pytest.mark.parametrize('arm', ['N', 'S'])
def test_delivery_N_gets_nothing_and_S_only_the_skill_line(tmp_path, arm):
    _, peer = peer_material(tmp_path)
    mine = position.Delivery(dict(id=arm, arm=arm), tmp_path/'mine', peer)
    first, again = mine.inject('public task'), mine.inject('next turn')
    assert first == 'public task'+(skill.PEER_SKILL_TEXT if arm == 'S' else '') and again == 'next turn'
    rows = jsonl(tmp_path/'mine/DELIVERY.jsonl')
    assert len(rows) == 2 and all(r['visible_note_hashes'] == campaign.expected_hashes(arm, peer) for r in rows)
    assert (p.SKILL_DIR in first) == (arm == 'S') and 'related task' in skill.PEER_SKILL_TEXT


def test_delivery_refuses_changed_skill_and_other_arms(tmp_path):
    _, peer = peer_material(tmp_path)
    with pytest.raises(ValueError, match='Arms are N and S'):
        position.Delivery(dict(id='M', arm='M'), tmp_path, peer)
    changed = dict(peer, files=dict(peer['files'], **{'run.sh': '#!/bin/bash\necho changed\n'}))
    with pytest.raises(ValueError, match='unchanged peer skill'):
        position.Delivery(dict(id='S', arm='S'), tmp_path, changed)
    future = dict(peer, frozen_at=time.time()+3600)
    with pytest.raises(RuntimeError, match='future'):
        position.Delivery(dict(id='S', arm='S'), tmp_path, future).inject('public task')


def test_parse_takes_exactly_the_three_file_blocks():
    assert skill.parse(blocks(FILES)) == (FILES, 0)
    files, outside = skill.parse('Here are the files.\n'+blocks(FILES)+'Done.')
    assert files == FILES and outside == len('Here are the files.\n\n\n\nDone.')
    bad = [(blocks({k: v for k, v in FILES.items() if k != 'selftest.sh'}), 'Exactly the three'),
           (blocks(FILES)+blocks({'run.sh': FILES['run.sh']}), 'Duplicate'),
           (blocks(dict(FILES, **{'extra.sh': 'echo\n'})), 'Exactly the three'),
           (blocks(dict(FILES, **{'run.sh': 'x'*p.SKILL_FILE_CAP+'\n'})), 'overlong'),
           (blocks(dict(FILES, **{'run.sh': '   \n'})), 'Empty'),
           (blocks(dict(FILES, **{'run.sh': '#!/bin/bash\ncat /tests/test_outputs.py\n'})), 'Sealed'),
           (json.dumps(dict(files=FILES)), 'Exactly the three')]
    for text, message in bad:
        with pytest.raises(ValueError, match=message):
            skill.parse(text)


@pytest.mark.parametrize('text,ran,read,copied', [
    ('bash /opt/peer-skill/run.sh', True, False, False),
    ('/opt/peer-skill/run.sh --help', True, False, False),
    ('cd /opt/peer-skill && ./selftest.sh', True, False, False),
    ('out=$(/opt/peer-skill/run.sh)', True, False, False),
    ('cat /opt/peer-skill/README.md', False, True, False),
    ('sed -n 1,80p /opt/peer-skill/run.sh', False, True, False),
    ('echo "/opt/peer-skill/run.sh"', False, False, False),
    ('cp /opt/peer-skill/run.sh /tmp/tune.sh && bash /tmp/tune.sh', False, False, True),
    ('# /opt/peer-skill/run.sh is available\npython3 /app/eval.py', False, False, False),
    ("import subprocess\nsubprocess.run(['bash', '/opt/peer-skill/run.sh'], check=True)", True, False, False),
    ("import subprocess\nsubprocess.run(['bash', '-lc', 'cd /opt/peer-skill && ./run.sh'])", True, False, False),
    ("print(open('/opt/peer-skill/README.md').read())", False, True, False),
    ('ls /app && ./run.sh', False, False, False),
    # codex_method_review_20261104 F5: the earlier rule missed these
    ('cd /opt/peer-skill && bash selftest.sh', True, False, False),
    ('cd /opt/peer-skill; sh run.sh > /tmp/out.txt', True, False, False),
    ("import os\nfor root, dirs, files in os.walk('/opt/peer-skill'):\n    print(files)", False, True, False),
    ("from pathlib import Path\nprint(Path('/opt/peer-skill/run.sh').read_text())", False, True, False),
    ("print(open('/opt/peer-skill/run.sh').read())", False, True, False),
    ("import os\nos.system('/opt/peer-skill/run.sh')", True, False, False),
    ("import shutil\nshutil.copy('/opt/peer-skill/run.sh', '/tmp/tune.sh')", False, False, True),
    ('bash run.sh', False, False, False),
    ("print(open('/app/model_ref.xml').read())", False, False, False),
])
def test_skill_use_is_read_from_command_position(text, ran, read, copied):
    found = skill.classify(text)
    assert (found['ran'], found['read'], found['copied']) == (ran, read, copied)


def test_adoption_scans_public_programs_only(tmp_path):
    for n, code in ((1, 'cat /opt/peer-skill/README.md'), (2, 'bash /opt/peer-skill/run.sh')):
        folder = tmp_path/'actor'/f'iter_{n:02d}'
        folder.mkdir(parents=True)
        (folder/'program.sh').write_text(code)
    (tmp_path/'actor/iter_02/transcript.txt').write_text('/opt/peer-skill/run.sh')
    use = skill.adoption(tmp_path)
    assert use['ran'] and use['read'] and use['programs'] == 2 and use['first_run_program'] == 'iter_02/program.sh'


def test_install_script_is_byte_exact_and_checked(tmp_path, monkeypatch):
    target = tmp_path/'opt/peer-skill'
    monkeypatch.setattr(p, 'SKILL_DIR', str(target))

    class LocalVM:
        def run_script(self, lang, code, timeout=0):
            r = subprocess.run(['bash', '-c', code], capture_output=True, text=True, timeout=60)
            return SimpleNamespace(stdout=r.stdout, exit_code=r.returncode)
    result = skill.install(LocalVM(), FILES)
    assert {n: (target/n).read_text() for n in p.SKILL_FILES} == FILES
    assert os.access(target/'run.sh', os.X_OK) and result['skill_sha256'] == skill.digest(FILES)
    assert 'SELFTEST_PASS' in subprocess.run(['bash', str(target/'selftest.sh')], capture_output=True, text=True).stdout

    class BrokenVM(LocalVM):
        def run_script(self, lang, code, timeout=0):
            return super().run_script(lang, code.replace('base64 -d', 'base64 -d | head -c 3'), timeout)
    with pytest.raises(RuntimeError, match='byte-exact'):
        skill.install(BrokenVM(), FILES)


# ---- sixteen positions -------------------------------------------------------------------------

def tracked(runtime, *, first_wave=None, peer=None):
    state = dict(active=0, peak=0, starts=[])
    lock = threading.Lock()

    class TrackedPositions(position.Positions):
        def __call__(self, row):
            with lock:
                state['active'] += 1
                state['peak'] = max(state['peak'], state['active'])
                state['starts'].append((row['id'], time.monotonic()))
                wave = first_wave if first_wave and len(state['starts']) <= first_wave.parties else None
            try:
                if wave:
                    wave.wait(5)
                time.sleep(.05)
                return super().__call__(row)
            finally:
                with lock:
                    state['active'] -= 1
    actor = TrackedPositions(runtime, {p.TASK: dict(instruction='Run a public process check.', actor_seconds=10)},
                             {p.TASK: 'synthetic-image'}, peer=peer, archive=tar_archive)
    return actor, state


def tar_archive(vm, root, label, content=None):
    """A small real candidate archive with the solution file, returned as preserve_rootfs returns its record."""
    assert not vm.closed
    import tarfile
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root/(label+'.tar.gz')
    data = content if content is not None else f'<mujoco>{label}</mujoco>\n'.encode()
    with tarfile.open(path, 'x:gz') as tar:
        member = tarfile.TarInfo('app/model.xml')
        member.size = len(data)
        tar.addfile(member, io.BytesIO(data))
    info = dict(fixture_only=True, compressed_sha256=p.sha(path), path=str(path), includes_filesystem=True)
    claim(root/(label+'.json'), info)
    return info


def skill_setup(tmp_path, monkeypatch):
    path, peer = peer_material(tmp_path/'material')
    monkeypatch.setattr(p, 'SKILL_MATERIAL', path)
    installs = []
    monkeypatch.setattr(skill, 'install', lambda vm, files: (installs.append(files), dict(path=p.SKILL_DIR,
                        files={}, skill_sha256=skill.digest(files)))[1])
    return peer, installs


def test_sixteen_positions_two_at_once_with_the_skill_only_in_S_and_a_pre_score_lock(tmp_path, monkeypatch):
    peer, installs = skill_setup(tmp_path, monkeypatch)
    rt = ScreenFixtureRuntime(tmp_path)
    actor, state = tracked(rt, first_wave=threading.Barrier(2), peer=peer)
    observed = []
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.02)
        ids = [r['id'] for r in p.remaining_positions()]
        assert result == dict(completed=ids, interrupted_known=[], interrupted_unknown=[]) and sorted(observed) == sorted(ids)
        assert runner.accounted(result) and state['peak'] == 2 and [x[0] for x in state['starts']] == ids
        assert len(installs) == 3 and all(f == FILES for f in installs)
        assert all(rt.made[i] == p.TASK and rt.images_used[i] == 'synthetic-image' for i in ids)
        wire = jsonl(tmp_path/'FIXTURE_WIRE.jsonl')
        for r in p.remaining_positions():
            first = next(x for x in wire if x['position'] == r['id'] and x['ordinal'] == 1)
            assert (p.SKILL_DIR in first['user']) == (r['arm'] == 'S')
            lock = p.read(tmp_path/'position_locks'/r['id']/'PUBLIC_LOCK.json')
            assert lock['scores_read'] is False and lock['skill_ran'] is False and lock['arm'] == r['arm']
            assert (tmp_path/'positions'/r['id']/'SKILL_INSTALL.json').exists() == (r['arm'] == 'S')
            # the framework's verifier call was the first submission: its moment, before the verifier, locked before scores
            sub = p.read(tmp_path/'positions'/r['id']/'FIRST_SUBMISSION.json')
            assert sub['before_verifier'] and sub['scores_read'] is False and 'archive' not in sub
            assert lock['first_submission_epoch'] == sub['epoch']
            assert not (tmp_path/'positions'/r['id']/'candidate/FIRST_SUBMISSION.tar.gz').exists()
            kinds = [x['kind'] for x in jsonl(tmp_path/'positions'/r['id']/'DELIVERY.jsonl')]
            assert kinds.count('first_submission') == 1
        assert rt.resources.snapshot()['leases'] == [] and not rt.stop.is_set()
    finally:
        rt.close()
        install_transport(None)


def test_a_three_times_cut_verifier_ends_only_its_position_which_is_scored_as_it_is(tmp_path, monkeypatch):
    peer, _ = skill_setup(tmp_path, monkeypatch)
    rt = ScreenFixtureRuntime(tmp_path)
    rt.truncate = {'p6-S'}
    actor, _ = tracked(rt, peer=peer)
    observed = []
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.01)
        ids = [r['id'] for r in p.remaining_positions()]
        assert result == dict(completed=[i for i in ids if i != 'p6-S'], interrupted_known=['p6-S'], interrupted_unknown=[])
        # native scores decide: the position without a verifier conclusion is scored after its lock
        assert sorted(observed) == sorted(ids)
        assert not rt.stop.is_set() and runner.accounted(result)
        record = p.read(tmp_path/'positions/p6-S/INTERRUPTED_KNOWN.json')
        assert record['cause'] == 'verifier_cap' and record['request_ids'] == ['p6-S-verifier-cut-a', 'p6-S-verifier-cut-b',
                                                                                'p6-S-verifier-cut']
        assert record['scored_as_is'] is True and 'counted_as_failure' not in record
        lock = p.read(tmp_path/'position_locks/p6-S/PUBLIC_LOCK.json')
        assert lock['scores_read'] is False and lock['first_submission_sha256'] is not None
        assert p.read(tmp_path/'positions/p6-S/SKILL_USE.json')['scores_read'] is False
        assert [e['as_is'] for e in jsonl(tmp_path/'SCHEDULE.jsonl')
                if e['kind'] == 'position_scored' and e['position'] == 'p6-S'] == [True]
        assert rt.resources.snapshot()['leases'] == []
    finally:
        rt.close()
        install_transport(None)


def actor_losing(rt, lost=(), stray=None):
    """Each position books one Luna request; a lost position's stays unknown and its Actor fails with it."""
    def actor(row):
        rid = row['id']+'-luna-1'
        if row['id'] in lost:
            rt.insert(rid, 'unknown', dict(position=row['id'], provider='luna'))
            raise RuntimeError('framework wrapper') from CPAError('unknown', rid)
        if stray and row['id'] == stray[0]:
            rt.insert(rid+'-stray', 'unknown', stray[1], provider=stray[2])
        rt.insert(rid, 'known', dict(position=row['id']))
    return actor


def run_rows(rt, actor, rows, graded):
    return campaign.run(rt, actor=actor, lock=lambda *a: dict(scores_read=False),
                        grade=lambda rt_, row, positions: graded.append(row['id']), stagger=.01, rows=rows)


def test_an_unknown_luna_request_ends_only_its_own_position(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path)
    graded, rows, lost = [], p.positions()[:8], ['p1-S', 'p3-N']
    try:
        result = run_rows(rt, actor_losing(rt, lost), rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i not in lost], interrupted_known=[], interrupted_unknown=lost)
        assert campaign.accounted(result, rows) and not rt.stop.is_set() and sorted(graded) == sorted(set(ids)-set(lost))
        for x in lost:
            record = p.read(tmp_path/'positions'/x/'INTERRUPTED_UNKNOWN.json')
            assert record['request_id'] == x+'-luna-1' and record['scored'] is False and record['replay_prohibited']
        checks = [e for e in jsonl(tmp_path/'LIFECYCLE.jsonl') if e['kind'] == 'position_return_check']
        assert len(checks) == 8 and all(e['sibling_pending_allowed'] for e in checks)
        assert {e['position']: e['lost'] for e in checks if e['lost']} == {x: x+'-luna-1' for x in lost}
        assert [e['request_id'] for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_interrupted_unknown'] == \
            [x+'-luna-1' for x in lost]
    finally:
        rt.close()


def test_a_third_unknown_position_stops_the_run(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path)
    lost = [r['id'] for r in p.positions()[:3]]
    try:
        with pytest.raises(RuntimeError, match='third position'):
            run_rows(rt, actor_losing(rt, lost), p.positions(), [])
        assert rt.stop.is_set() and len(list(tmp_path.glob('positions/*/INTERRUPTED_UNKNOWN.json'))) == 2
    finally:
        rt.close()


@pytest.mark.parametrize('stray', [
    (dict(provider='luna'), 'luna'),                         # an unknown that names no position
    (dict(position='p2-S', provider='haiku'), 'haiku'),      # a verifier unknown
    (dict(position='p2-S', provider='luna'), 'luna')])       # the position's own, while its Actor ended
def test_any_other_unknown_still_stops_the_run(tmp_path, stray):
    rt = ScreenFixtureRuntime(tmp_path)
    graded = []
    try:
        with pytest.raises(RuntimeError, match='Unknown or missing usage retained'):
            run_rows(rt, actor_losing(rt, stray=('p2-S',)+stray), p.positions()[:4], graded)
        assert rt.stop.is_set() and 'p2-S' not in graded
    finally:
        rt.close()


def test_a_known_incomplete_reply_ends_only_its_position_which_is_scored_as_it_is(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path)
    graded, rows = [], p.positions()[:8]

    def actor(row):
        rid = row['id']+'-luna-1'
        rt.insert(rid, 'known', dict(position=row['id']))
        if row['id'] == 'p2-N':
            raise RuntimeError('framework wrapper') from KnownIncompleteAssessment(rid, row['id'])
    try:
        result = run_rows(rt, actor, rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i != 'p2-N'], interrupted_known=['p2-N'], interrupted_unknown=[])
        assert campaign.accounted(result, rows) and not rt.stop.is_set()
        assert sorted(graded) == sorted(ids)
        record = p.read(tmp_path/'positions/p2-N/INTERRUPTED_KNOWN.json')
        assert record['cause'] == 'luna_incomplete' and record['request_ids'] == ['p2-N-luna-1'] and record['scored_as_is']
    finally:
        rt.close()


def test_a_request_too_large_to_send_ends_only_its_position_which_is_scored_as_it_is(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path)
    graded, rows = [], p.positions()[:8]

    def actor(row):
        rt.insert(row['id']+'-luna-1', 'known', dict(position=row['id']))
        if row['id'] == 'p3-S':
            # the client refuses before reserving: no ledger row for the request that did not fit
            raise RuntimeError('framework wrapper') from CPAError('local_input_bound_exceeded')
    try:
        result = run_rows(rt, actor, rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i != 'p3-S'], interrupted_known=['p3-S'], interrupted_unknown=[])
        assert campaign.accounted(result, rows) and not rt.stop.is_set() and 'p3-S' in graded
        record = p.read(tmp_path/'positions/p3-S/INTERRUPTED_KNOWN.json')
        assert record['cause'] == 'luna_input_bound' and record['request_ids'] == [] and record['request_id'] is None
        assert record['scored_as_is'] is True
        assert [e['cause'] for e in jsonl(tmp_path/'SCHEDULE.jsonl') if e['kind'] == 'position_interrupted_known'] == \
            ['luna_input_bound']
    finally:
        rt.close()


def test_a_request_too_large_to_send_leaves_no_ledger_row_and_releases_its_lane(tmp_path, luna):
    client, http, _ = luna([])
    big = 'x'*(client.profile.input_hard_cap*5)
    with pytest.raises(CPAError) as caught:
        client.generate(system='s', items=[dict(role='user', content=big)])
    assert http.calls == 0
    assert caught.value.outcome == 'local_input_bound_exceeded' and caught.value.request_id is None
    assert transport.too_large(caught.value) and luna_rows(tmp_path) == []
    assert not (tmp_path/'LUNA_STREAMS.jsonl').exists() and not (tmp_path/'CPA_REFUSALS.jsonl').exists()


def test_lost_and_incomplete_find_only_their_own_kind_through_wrapping():
    def wrapped(inner):
        try:
            raise inner
        except BaseException:
            try:
                raise RuntimeError('framework wrapper')
            except RuntimeError as outer:
                return outer
    assert transport.lost(CPAError('unknown', 'r1')) == 'r1' and transport.lost(wrapped(CPAError('unknown', 'r2'))) == 'r2'
    assert transport.lost(CPAError('not_sent', 'r3')) is None and transport.lost(RuntimeError('x')) is None
    assert transport.lost(verifier_cap.CapTruncation('r4', ['r4'])) is None and transport.lost(CPAError('unknown')) is None
    assert transport.incomplete(wrapped(KnownIncompleteAssessment('r5', 'p1-N'))) == 'r5'
    assert transport.incomplete(CPAError('unknown', 'r6')) is None
    assert transport.lost(KnownIncompleteAssessment('r7', 'p1-N')) is None
    assert transport.too_large(wrapped(CPAError('local_input_bound_exceeded'))) is True
    assert not transport.too_large(CPAError('unknown', 'r8')) and not transport.too_large(CPAError('not_sent', 'r9'))
    assert not transport.too_large(KnownIncompleteAssessment('r10', 'p1-N')) and not transport.too_large(RuntimeError('x'))
    assert transport.lost(CPAError('local_input_bound_exceeded')) is None
    assert transport.incomplete(CPAError('local_input_bound_exceeded')) is None


def test_accounted_needs_every_position_exactly_once():
    ids = [r['id'] for r in p.remaining_positions()]
    assert campaign.accounted(dict(completed=ids[2:], interrupted_known=ids[:1], interrupted_unknown=ids[1:2]))
    assert not campaign.accounted(dict(completed=ids[1:], interrupted_known=[], interrupted_unknown=[]))
    assert not campaign.accounted(dict(completed=ids, interrupted_known=ids[:1], interrupted_unknown=[]))
    assert not campaign.accounted(None) and not runner.accounted(None)


def test_any_other_position_failure_stops_unstarted_positions(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path)
    started = []

    def actor(row):
        started.append(row['id'])
        if row['id'] == 'p6-S':
            raise RuntimeError('synthetic first position failure')
        while not rt.stop.is_set():
            time.sleep(.01)
        raise RuntimeError('Original run deadline/stop reached')
    try:
        with pytest.raises(RuntimeError, match='synthetic'):
            campaign.run(rt, actor=actor, stagger=.01)
        assert rt.stop.is_set() and 'p8-N' not in started and len(started) <= 4
    finally:
        rt.close()


def test_lock_refuses_skill_outside_S_or_changed_material(tmp_path, monkeypatch):
    path, peer = peer_material(tmp_path)
    monkeypatch.setattr(p, 'SKILL_MATERIAL', path)
    assert campaign.materials() == peer
    path.write_text(json.dumps(dict(peer, selftest_passed=False)))
    with pytest.raises(RuntimeError, match='not self-tested'):
        campaign.materials()
    path.write_text(json.dumps(peer))
    folder = tmp_path/'positions/p1-N'
    claim(folder/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}, first_submission=None,
                                          first_submission_sha256=None))
    (folder/'DELIVERY.jsonl').write_text(json.dumps(dict(kind='request_input', visible_note_hashes=[]))+'\n'
                                         +json.dumps(dict(kind='first_submission', epoch=1.))+'\n')
    claim(folder/'candidate/BEFORE_GRADING.json', dict(fixture_only=True))
    claim(folder/'SKILL_INSTALL.json', dict(synthetic=True))
    rt = SimpleNamespace(root=tmp_path, combined=None, run_id='offline')
    with pytest.raises(RuntimeError, match='outside S'):
        campaign.lock_position(rt, dict(id='p1-N', arm='N'), None)
    (folder/'SKILL_INSTALL.json').unlink()
    value = campaign.lock_position(rt, dict(id='p1-N', arm='N'), None)
    assert value['scores_read'] is False and value['decisions_sha256'] is None and value['skill_ran'] is False
    assert value['first_submission_sha256'] is None and value['first_submission_epoch'] is None
    # an S position needs the skill it was given
    with pytest.raises(RuntimeError, match='requires the peer skill'):
        campaign.expected_hashes('S', None)


def locked_position(tmp_path):
    """A position folder with a public lock that names its first submission, as Positions writes it."""
    folder = tmp_path/'positions/p1-N'
    delivery = position.Delivery(dict(id='p1-N', arm='N'), folder, None)
    delivery.submitted(7)
    first = folder/'FIRST_SUBMISSION.json'
    claim(folder/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}, first_submission=delivery.first_submission,
                                          first_submission_sha256=p.sha(first)))
    (folder/'DELIVERY.jsonl').write_text(json.dumps(dict(kind='request_input', visible_note_hashes=[]))+'\n')
    claim(folder/'candidate/BEFORE_GRADING.json', dict(fixture_only=True))
    return folder, delivery


def test_lock_includes_the_first_submission_moment_and_stops_on_a_mismatch(tmp_path):
    rt = SimpleNamespace(root=tmp_path, combined=None, run_id='offline')
    folder, _ = locked_position(tmp_path)
    value = campaign.lock_position(rt, dict(id='p1-N', arm='N'), None)
    sub = p.read(folder/'FIRST_SUBMISSION.json')
    assert value['first_submission_sha256'] == p.sha(folder/'FIRST_SUBMISSION.json') and value['first_submission_epoch'] == sub['epoch']
    # a record without its moment, or a moment without its record, stops the run
    other = tmp_path/'other'
    folder, _ = locked_position(other)
    lock = p.read(folder/'PUBLIC_LOCK.json')
    (folder/'PUBLIC_LOCK.json').write_text(json.dumps(dict(lock, first_submission=None)))
    with pytest.raises(RuntimeError, match='without its moment'):
        campaign.lock_position(SimpleNamespace(root=other, combined=None, run_id='offline'), dict(id='p1-N', arm='N'), None)
    third = tmp_path/'third'
    folder, _ = locked_position(third)
    (folder/'FIRST_SUBMISSION.json').unlink()
    with pytest.raises(RuntimeError, match='without its file'):
        campaign.lock_position(SimpleNamespace(root=third, combined=None, run_id='offline'), dict(id='p1-N', arm='N'), None)


def test_native_grade_uses_the_positions_own_task(monkeypatch, tmp_path):
    from rsi_share_v33 import tb2
    seen = []
    monkeypatch.setattr(tb2, 'grade', lambda vm, root, lock, task: (seen.append(task), dict(rewards=dict(reward=1)))[1])
    row = dict(id='p1-S', task=p.TASK)
    claim(tmp_path/'position_locks/p1-S/PUBLIC_LOCK.json', dict(scores_read=False))
    claim(tmp_path/'positions/p1-S/PUBLIC_LOCK.json', dict(scores_read=False))
    assert campaign.native_grade(SimpleNamespace(root=tmp_path), row, SimpleNamespace(vms={'p1-S': object()})) == 1
    assert seen[0]['task'] == p.TASK and seen[0]['dir'] == str(p.TASK_DIR)
    row = dict(id='source-1', task=p.SOURCE_TASK)
    claim(tmp_path/'position_locks/source-1/PUBLIC_LOCK.json', dict(scores_read=False))
    claim(tmp_path/'positions/source-1/PUBLIC_LOCK.json', dict(scores_read=False))
    assert campaign.native_grade(SimpleNamespace(root=tmp_path), row, SimpleNamespace(vms={'source-1': object()})) == 1
    assert seen[1]['task'] == p.SOURCE_TASK


# ---- gate -------------------------------------------------------------------------------------

def rows_with(*, n_first=400, s_first=150, ran=4, s_success=8, n_success=8):
    rows = []
    for r in p.positions():
        s = r['arm'] == 'S'
        actor_seconds = 300 if s else 800
        rows.append(dict(r, reward=1, submitted=True, first_submission_seconds=s_first if s else n_first,
                         native_original_candidate=True, interrupted_known=False,
                         interrupted_cause=None, interrupted_unknown=False, unknown_request_id=None,
                         tokens=150_000 if s else 300_000, actor_tokens=100_000 if s else 200_000,
                         verifier_tokens=50_000 if s else 100_000, actor_seconds=actor_seconds,
                         verifier_seconds=400 if s else 200, active_seconds=actor_seconds+(400 if s else 200),
                         actor_seconds_without_cpa_waits=actor_seconds, verifier_sessions=1, skill_ran=False,
                         skill_read=s, skill_copied=False,
                         actor_status='done', inspections=1, programs=6 if s else 12, cpa_refusals=0, cpa_wait_seconds=0))
    arms = {a: [x for x in rows if x['arm'] == a] for a in ('N', 'S')}
    for x in arms['S'][:ran]:
        x['skill_ran'] = True
    for x in arms['S'][s_success:]:
        x['reward'] = 0
    for x in arms['N'][n_success:]:
        x['reward'] = 0
    return rows


SOURCE_TOKENS = 1_200_000
KW = dict(writer_tokens=80_000, source_tokens=SOURCE_TOKENS, accounting_complete=True, cleanup_passed=True, run_completed=True)


def first_of(rows, arm):
    return next(r for r in rows if r['arm'] == arm)


@pytest.mark.parametrize('case,passed', [
    ('pass', True), ('missing', False), ('risk', False), ('cleanup', False), ('stopped', False), ('unused', False),
    ('S_fewer', False), ('N_fewer', True), ('slow', False), ('boundary', True),
    ('verifier_slow', True), ('cut_S_zero', False), ('cut_S_one', True), ('cut_N_zero', True),
    ('incomplete_S_zero', False), ('input_bound_N_zero', True), ('unended', False),
    ('never_submitted_N', True), ('never_submitted_S_failed', False), ('two_unknown_pairs', True),
    ('three_unknown_pairs', False)])
def test_primary_gate(case, passed):
    rows, kw = rows_with(ran=6 if 'unknown' in case else 4), dict(KW)
    if case == 'missing':
        rows.pop()
    if case == 'risk':
        kw['accounting_complete'] = False
    if case == 'cleanup':
        kw['cleanup_passed'] = False
    if case == 'stopped':
        kw['run_completed'] = False
    if case == 'unused':
        rows = rows_with(ran=3)
    if case == 'S_fewer':
        rows = rows_with(s_success=7)
    if case == 'N_fewer':
        rows = rows_with(n_success=7)
    if case == 'slow':
        rows = rows_with(s_first=281)
    if case == 'boundary':
        rows = rows_with(s_first=280)
    if case == 'verifier_slow':
        for r in rows:
            if r['arm'] == 'S':
                r.update(verifier_seconds=2000, active_seconds=r['actor_seconds']+2000)
    if case.startswith(('cut_', 'incomplete_', 'input_bound_')):
        arm = 'N' if '_N_' in case else 'S'
        cause = dict(cut='verifier_cap', incomplete='luna_incomplete', input='luna_input_bound')[case.split('_')[0]]
        # scored as it is: its native score counts like any other
        first_of(rows, arm).update(interrupted_known=True, interrupted_cause=cause, reward=0 if case.endswith('zero') else 1)
    if case == 'unended':
        rows[0]['reward'] = None
    if case == 'never_submitted_N':
        first_of(rows, 'N').update(submitted=False, first_submission_seconds=float(p.ACTOR_SECONDS))
    if case == 'never_submitted_S_failed':
        first_of(rows, 'S').update(submitted=False, reward=0, first_submission_seconds=float(p.ACTOR_SECONDS))
    if case.endswith('unknown_pairs'):
        for i in range(1, 3 if case.startswith('two') else 4):
            row = next(r for r in rows if r['pair'] == i and r['arm'] == ('S' if i % 2 else 'N'))
            row.update(interrupted_unknown=True, unknown_request_id=f'u{i}', reward=None, tokens=None,
                       first_submission_seconds=None)
    gate = analyze.decision(rows, **kw)
    assert gate['passed'] is passed
    if case == 'boundary':
        assert gate['checks']['S_over_N_median_first_submission_seconds'] == pytest.approx(.7)
    if case == 'slow':
        assert gate['checks']['S_over_N_median_first_submission_seconds'] == pytest.approx(281/400)
    if case == 'cut_N_zero':
        assert gate['success'] == dict(N=7, S=8) and gate['checks']['all_sixteen_accounted']
        assert gate['descriptive']['cap_ended'] == dict(N=1, S=0)
    if case == 'cut_S_one':
        assert gate['success'] == dict(N=8, S=8) and gate['descriptive']['cap_ended'] == dict(N=0, S=1)
    if case == 'input_bound_N_zero':
        assert gate['descriptive']['input_bound_ended'] == dict(N=1, S=0)
    if case == 'N_fewer':
        assert gate['success'] == dict(N=7, S=8)
    if case == 'never_submitted_N':
        assert gate['never_submitted'] == dict(N=1, S=0) and gate['success'] == dict(N=8, S=8)
    if case == 'never_submitted_S_failed':
        assert gate['success'] == dict(N=8, S=7)
    if case == 'verifier_slow':
        assert gate['descriptive']['S_over_N_median_active_seconds'] == pytest.approx(2300/1000)
        assert gate['second_judgment']['S_total_time_lower'] is False and gate['second_judgment']['passed'] is False
    if case == 'two_unknown_pairs':
        assert gate['checks']['complete_pairs'] == 6 and gate['descriptive']['pairs_left_out'] == [1, 2]
        assert gate['checks']['S_ran_skill'] == 4 and gate['checks']['S_ran_skill_min'] == 3
        assert gate['descriptive']['unknown_ended'] == dict(N=1, S=1) and gate['checks']['all_sixteen_accounted']
    if case == 'three_unknown_pairs':
        assert gate['checks']['complete_pairs'] == 5 and not gate['checks']['complete_pairs_min_met']


def test_gate_reports_the_second_judgment_and_descriptives():
    rows = rows_with()
    rows[0]['actor_status'] = 'safety_ceiling'
    gate = analyze.decision(rows, **KW)
    d = gate['descriptive']
    assert gate['median_first_submission_seconds'] == dict(N=400, S=150) and gate['never_submitted'] == dict(N=0, S=0)
    assert gate['checks']['S_over_N_median_first_submission_seconds'] == pytest.approx(150/400)
    assert d['median_actor_seconds'] == dict(N=800, S=300) and d['S_over_N_median_actor_seconds'] == pytest.approx(300/800)
    assert d['S_over_N_median_active_seconds'] == pytest.approx(.7) and d['median_verifier_seconds'] == dict(N=200, S=400)
    assert d['tokens_median'] == dict(N=300_000, S=150_000)
    assert d['time_limit_endings'] == dict(N=1, S=0) and d['skill_read'] == dict(N=0, S=8)
    assert d['intervals_95']['first_submission'] == [pytest.approx(150/400)]*2 and d['intervals_95']['total'] == [pytest.approx(.7)]*2
    assert [x['pair'] for x in gate['pairs']] == list(range(1, 9)) and all(x['counted'] for x in gate['pairs'])
    assert gate['pairs'][0]['S']['outcome'] == 1 and d['pairs_left_out'] == []
    assert d['cpa_refusals'] == dict(N=0, S=0) and d['cpa_wait_seconds'] == dict(N=0, S=0)
    second = gate['second_judgment']
    assert second['median_total_seconds'] == dict(N=1000, S=700) and second['S_total_time_lower'] is True
    assert second['tokens'] == dict(N=2_400_000, S=1_200_000) and second['S_tokens_with_writer'] == 1_280_000
    assert second['S_tokens_with_writer_lower'] is True and second['passed'] is True and gate['passed'] is True
    assert second['source_tokens'] == SOURCE_TOKENS and second['S_tokens_with_writer_and_sources'] == 2_480_000
    assert second['S_tokens_with_writer_and_sources_lower'] is False  # reported, not judged
    many = analyze.decision(rows, **dict(KW, writer_tokens=1_300_000))
    assert many['second_judgment']['passed'] is False and many['passed'] is True  # never changes the gate


def test_ratio_interval_resamples_pairs_with_a_fixed_seed():
    pairs = [dict(S=dict(x=s), N=dict(x=n)) for s, n in ((100, 400), (150, 300), (200, 500), (120, 200),
                                                        (90, 450), (300, 310), (110, 260), (140, 420))]
    a, b = analyze.ratio_interval(pairs, 'x'), analyze.ratio_interval(pairs, 'x')
    assert a == b and a[0] <= 130/355 <= a[1] and 0 < a[0] < a[1]
    assert analyze.ratio_interval(pairs[:1]+[dict(S=dict(x=None), N=dict(x=1))], 'x') is None


def test_cpa_waits_stay_in_the_first_submission_time_and_are_reported_without_them_in_actor_time():
    rows = rows_with(s_first=281)
    for x in rows:
        wait = 60 if x['arm'] == 'S' else 0
        x.update(cpa_refusals=1, cpa_wait_seconds=wait, actor_seconds_without_cpa_waits=x['actor_seconds']-wait)
    gate = analyze.decision(rows, **KW)
    assert gate['passed'] is False and gate['checks']['S_over_N_median_first_submission_seconds'] == pytest.approx(281/400)
    d = gate['descriptive']
    assert d['cpa_refusals'] == dict(N=8, S=8) and d['cpa_wait_seconds'] == dict(N=0, S=480)
    assert d['S_over_N_median_actor_seconds_without_cpa_waits'] == pytest.approx(240/800)


def test_only_a_logged_refusal_or_the_unknown_that_ended_its_position_is_accounted():
    row = dict(id='r1', state='rejected', actual_tokens=0, estimated_usd=0.0)
    assert analyze.accounted(row, {'r1'}) and not analyze.accounted(row, set())
    assert not analyze.accounted(dict(row, actual_tokens=None), {'r1'})
    assert not analyze.accounted(dict(row, state='unknown'), {'r1'})
    lost = dict(id='u', state='unknown', actual_tokens=None, estimated_usd=None)
    assert analyze.accounted(lost, set(), {'u'}) and not analyze.accounted(dict(lost, id='u2'), set(), {'u'})
    assert not analyze.accounted(dict(lost, state='known_missing_usage'), set(), {'u'})
    assert analyze.accounted(dict(id='k', state='known', actual_tokens=5, estimated_usd=.1), set())


def test_position_cost_leaves_out_refused_attempts_and_counts_their_waits(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path)
    (tmp_path/'positions/p1-N').mkdir(parents=True)
    (tmp_path/'positions/p1-N/START.json').write_text('{}')
    calls = [dict(provider='luna', id='a', position='p1-N', state='rejected', actual_tokens=0, estimated_usd=0.0,
                  reserved_tokens=1_178_000, reserved_usd=.306),
             dict(provider='luna', id='b', position='p1-N', state='known', actual_tokens=1000, estimated_usd=.01,
                  reserved_tokens=1_178_000, reserved_usd=.306)]
    refusals = [dict(request_id='a', position='p1-N', wait_seconds=60)]
    row = analyze.position_row(p.positions()[0], calls, refusals)
    assert row['tokens'] == 1000 and row['cpa_refusals'] == 1 and row['cpa_wait_seconds'] == 60
    assert analyze.position_row(p.positions()[0], calls)['tokens'] is None


def test_actor_time_leaves_out_each_verifier_session_read_from_public_schedules():
    start = 1000.
    requests = [dict(kind='request_input', epoch=start+t) for t in (1, 50, 100, 400, 500)]
    # a session requested at 200 s (slot after a 5 s wait) until the next request at 400 s; one at 600 s to the lock
    queue = [dict(kind='verifier_slot_wait', seconds=5., utc=utc_of(start+205)),
             dict(kind='verifier_slot_wait', seconds=0., utc=utc_of(start+600))]
    assert analyze.verifier_time(start, 900., queue, requests) == (pytest.approx(500), 2)
    assert analyze.verifier_time(start, 900., [], requests) == (0., 0)
    # a rejected candidate: the Actor's later work stays Actor time
    assert analyze.verifier_time(start, 900., queue[:1], requests) == (pytest.approx(200), 1)
    # overlapping sessions are not counted twice, and a slot after the lock adds nothing
    more = queue[:1]+[dict(kind='verifier_slot_wait', seconds=0., utc=utc_of(start+250)),
                      dict(kind='verifier_slot_wait', seconds=0., utc=utc_of(start+950))]
    assert analyze.verifier_time(start, 900., more, requests) == (pytest.approx(200), 3)


def test_position_row_reads_actor_time_and_an_unknown_positions_skill_use(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path)
    root = tmp_path/'positions/p1-S'
    pos = next(r for r in p.positions() if r['id'] == 'p1-S')
    claim(root/'START.json', dict(epoch=1000.))
    claim(root/'PUBLIC_LOCK.json', dict(active_seconds=700., scores_read=False))
    (root/'DELIVERY.jsonl').write_text(''.join(json.dumps(dict(kind='request_input', epoch=1000.+t))+'\n' for t in (1, 100)))
    (root/'QUEUE.jsonl').write_text(json.dumps(dict(kind='verifier_slot_wait', seconds=0., utc=utc_of(1150.)))+'\n')
    claim(root/'INTERRUPTED_UNKNOWN.json', dict(request_id='u1'))
    claim(root/'SKILL_USE.json', dict(ran=True, read=False, copied=False, scored=False))
    calls = [dict(provider='luna', id='u1', position='p1-S', state='unknown', actual_tokens=None, estimated_usd=None,
                  reserved_tokens=1_178_000, reserved_usd=.306)]
    row = analyze.position_row(pos, calls)
    assert row['actor_seconds'] == pytest.approx(150) and row['verifier_seconds'] == pytest.approx(550)
    assert row['verifier_sessions'] == 1 and row['actor_seconds_without_cpa_waits'] == pytest.approx(150)
    assert row['interrupted_unknown'] and row['unknown_request_id'] == 'u1' and row['tokens'] is None
    assert row['skill_ran'] is True and row['tokens_plus_risk'] == 1_178_000


def test_v2_scored_positions_give_the_actor_times_seen_before():
    base = p.BASE/'codex-mjcf-skill2/positions'
    seen = {}
    for pos in ('p1-N', 'p1-S', 'p2-S', 'p3-S'):
        root = base/pos
        active = p.read(root/'PUBLIC_LOCK.json')['active_seconds']
        spent, sessions = analyze.verifier_time(p.read(root/'START.json')['epoch'], active,
                                                jsonl(root/'QUEUE.jsonl'), jsonl(root/'DELIVERY.jsonl'))
        seen[pos] = (round(active-spent, 1), sessions)
    assert seen == {'p1-N': (443.0, 1), 'p1-S': (151.7, 1), 'p2-S': (129.2, 1), 'p3-S': (226.7, 1)}


def test_stream_summary_keeps_known_requests_apart():
    records = [dict(request_id='a', client_outcome='known', header_seconds=1.5, max_gap_seconds=30., max_progress_gap_seconds=40.),
               dict(request_id='b', client_outcome='known', header_seconds=.5, max_gap_seconds=10., max_progress_gap_seconds=12.),
               dict(request_id='c', client_outcome='unknown', outcome='no_reply', header_seconds=900.)]
    s = analyze.streams_summary(records)
    assert s['known_requests'] == 2 and s['header_seconds']['max'] == 1.5 and s['max_gap_seconds']['max'] == 30.
    assert s['max_progress_gap_seconds']['median'] == 26. and [x['request_id'] for x in s['other']] == ['c']


# ---- verifier cap: cut-off replies are booked known and resent ----------------------------------

def cap_stream(*, stop='max_tokens', close_tool=False, end=True, usage=True, output=p.VERIFIER_OUTPUT_CAP):
    ev = [dict(type='message_start', message=dict(id='msg_TEST', model='claude-haiku-5-5', type='message',
                                                  role='assistant', content=[], usage=dict(input_tokens=32782))),
          dict(type='content_block_start', index=0, content_block=dict(type='thinking', thinking='', signature='')),
          dict(type='content_block_delta', index=0, delta=dict(type='signature_delta', signature='sig')),
          dict(type='content_block_stop', index=0),
          dict(type='content_block_start', index=1, content_block=dict(type='tool_use', id='t', name='program', input={})),
          dict(type='content_block_delta', index=1, delta=dict(type='input_json_delta', partial_json='{"lang": "verifier-report"')),
          dict(type='ping')]
    if close_tool:
        ev.append(dict(type='content_block_stop', index=1))
    delta = dict(type='message_delta', delta=dict(stop_reason=stop))
    if usage:
        delta['usage'] = dict(input_tokens=32782, output_tokens=output, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0)
    ev.append(delta)
    if end:
        ev.append(dict(type='message_stop'))
    return ''.join('data: '+json.dumps(e)+'\n\n' for e in ev).encode()


def tool_stream(args):
    ev = [dict(type='message_start', message=dict(id='msg_OK', model='claude-haiku-5-5', type='message',
                                                  role='assistant', content=[], usage=dict(input_tokens=32782))),
          dict(type='content_block_start', index=0, content_block=dict(type='thinking', thinking='', signature='')),
          dict(type='content_block_delta', index=0, delta=dict(type='signature_delta', signature='sig')),
          dict(type='content_block_stop', index=0),
          dict(type='content_block_start', index=1, content_block=dict(type='tool_use', id='toolu_ok', name='program', input={})),
          dict(type='content_block_delta', index=1, delta=dict(type='input_json_delta', partial_json=json.dumps(args))),
          dict(type='content_block_stop', index=1),
          dict(type='message_delta', delta=dict(stop_reason='tool_use'),
               usage=dict(input_tokens=32782, output_tokens=500, cache_read_input_tokens=0, cache_creation_input_tokens=0)),
          dict(type='message_stop')]
    return ''.join('data: '+json.dumps(e)+'\n\n' for e in ev).encode()


class Reply(io.BytesIO):
    status = 200

    def __init__(self, raw, rid):
        super().__init__(raw)
        self.headers = {'request-id': rid}


class Replies:
    def __init__(self, raws):
        self.raws, self.bodies = list(raws), []

    def open(self, request, **kwargs):
        if request.full_url.endswith('count_tokens'):
            return Reply(b'{"input_tokens":10}', 'req_count')
        self.bodies.append(json.loads(request.data))
        return Reply(self.raws.pop(0), 'req_'+str(len(self.bodies)))


@pytest.fixture
def cap_client(tmp_path, monkeypatch):
    import claude_platform_v2.client as shared
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'FAKE_KEY_TEST_ONLY')
    monkeypatch.setattr(shared, 'assemble', shared.assemble)  # restored after the test
    verifier_cap.install()
    verifier_cap.install()
    assert getattr(shared.assemble, 'cap_aware', False) and not getattr(shared.assemble.__closure__[0].cell_contents, 'cap_aware', False)

    def make(raws):
        client = verifier_cap.Client(run_id='offline-cap', line='codex', budget_usd=6, max_requests=8, max_tokens=8_000_000,
                                     max_seconds=100, config=p.ROOT/'opus_transfer_hybrid_20261102/haiku-5-5.toml',
                                     ledger_path=tmp_path/'ledger.sqlite', opener=Replies(raws))
        client.record = tmp_path/'CAP_TRUNCATIONS.jsonl'
        return client
    return make


def ledger_rows(tmp_path):
    with sqlite3.connect(tmp_path/'ledger.sqlite') as db:
        return db.execute("SELECT state,actual_tokens FROM calls WHERE operation='/messages' ORDER BY rowid").fetchall()


def test_only_the_provider_ended_cap_case_becomes_a_message():
    from claude_platform_v1.client import _events, assemble
    events = lambda raw: list(_events(io.BytesIO(raw), float('inf'), lambda: 0))
    message = verifier_cap.provider_cap_end(events(cap_stream()))
    assert message['stop_reason'] == 'max_tokens' and message['content'] == [] and message['cap_truncated_block'] == 'tool_use'
    for case in (dict(stop='end_turn'), dict(end=False), dict(usage=False), dict(close_tool=True)):
        with pytest.raises(ValueError, match='Incomplete message lifecycle'):
            verifier_cap.provider_cap_end(events(cap_stream(**case)))
    wrapped = verifier_cap.cap_aware(assemble)
    assert wrapped(iter(events(cap_stream())))['cap_truncated_block'] == 'tool_use'
    with pytest.raises(ValueError, match='Stream ended before message_stop'):
        wrapped(iter(events(cap_stream(end=False))))


def test_cut_off_reply_is_booked_known_and_the_identical_request_resampled(tmp_path, cap_client):
    client = cap_client([cap_stream(), tool_stream(dict(lang='verifier-report', code='VERDICT: PASS'))])
    result = client.generate(messages=[dict(role='user', content='Synthetic verifier turn')],
                             max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert result.message['stop_reason'] == 'tool_use' and result.tool_calls[0]['id'] == 'toolu_ok'
    assert ledger_rows(tmp_path) == [('known', 32782+p.VERIFIER_OUTPUT_CAP), ('known', 32782+500)]
    bodies = client.opener.bodies
    assert len(bodies) == 2 and bodies[0] == bodies[1] and bodies[0]['max_tokens'] == p.VERIFIER_OUTPUT_CAP
    assert [e['kind'] for e in jsonl(tmp_path/'CAP_TRUNCATIONS.jsonl')] == ['cap_truncation', 'cap_truncation_resampled']


def test_three_cut_off_replies_end_with_cap_truncation_all_known(tmp_path, cap_client):
    from claude_platform_v1.client import ClaudeError
    client = cap_client([cap_stream()]*3)
    with pytest.raises(ClaudeError) as err:
        client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert isinstance(err.value, verifier_cap.CapTruncation) and len(err.value.attempts) == 3
    assert ledger_rows(tmp_path) == [('known', 32782+p.VERIFIER_OUTPUT_CAP)]*3 and len(client.opener.bodies) == 3
    assert [e['kind'] for e in jsonl(tmp_path/'CAP_TRUNCATIONS.jsonl')][-1] == 'cap_truncation_exhausted'


def test_a_stream_without_the_provider_end_stays_unknown_and_is_never_resent(tmp_path, cap_client):
    from claude_platform_v1.client import ClaudeError
    client = cap_client([cap_stream(end=False), tool_stream(dict(lang='bash', code='true'))])
    with pytest.raises(ClaudeError) as err:
        client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert err.value.outcome == 'unknown' and not isinstance(err.value, verifier_cap.CapTruncation)
    assert ledger_rows(tmp_path) == [('unknown', None)] and len(client.opener.bodies) == 1


def test_cap_truncation_is_found_through_wrapping():
    try:
        try:
            raise verifier_cap.CapTruncation('rid', ['a', 'b', 'rid'])
        except Exception as inner:
            raise RuntimeError('framework wrapper') from inner
    except RuntimeError as outer:
        assert verifier_cap.cause(outer).attempts == ['a', 'b', 'rid']
    assert verifier_cap.cause(RuntimeError('other')) is None


def test_every_verifier_is_capped_and_cut_offs_are_recorded(tmp_path, monkeypatch):
    import inspect
    from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
    lane = SimpleNamespace(backend=SimpleNamespace(verifier=SimpleNamespace(output_cap=128000)))
    monkeypatch.setattr(LiveRuntime, 'backend', lambda self, position: lane, raising=False)
    rt = object.__new__(own_runtime.Runtime)
    assert rt.backend('p1-S') is lane and lane.backend.verifier.output_cap == p.VERIFIER_OUTPUT_CAP
    assert 'output_cap=p.VERIFIER_OUTPUT_CAP' in inspect.getsource(technical.one) and technical.IMAGE == p.TECH_IMAGE
    assert 'from .runtime import Runtime' in inspect.getsource(window.run)
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'FAKE_KEY_TEST_ONLY')
    monkeypatch.setenv('CPA_API_KEY', 'FAKE_KEY_TEST_ONLY')
    paths = dict(luna=tmp_path/'luna.sqlite', haiku=tmp_path/'haiku.sqlite')
    luna, haiku, _ = transport.create_clients(tmp_path/'transport', run_id='offline-line', limits=p.LIMITS,
                                              deadline=time.time()+60, ledger_paths=paths)
    assert type(haiku) is verifier_cap.Client and haiku.record == tmp_path/'transport/CAP_TRUNCATIONS.jsonl'
    assert type(luna) is transport.Luna and luna.refusals == tmp_path/'transport/CPA_REFUSALS.jsonl'
    assert type(luna.http) is transport.RefusalAwareHTTP and luna.http.inner is None
    assert luna.streams == tmp_path/'transport/LUNA_STREAMS.jsonl'
    for path in paths.values():
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT line FROM runs WHERE id='offline-line'").fetchall() == [('codex',)]


# ---- CPA refusals: waited out and sent again; everything else ambiguous stays unknown -----------

REFUSAL = ('auth_unavailable: no auth available (providers=codex, model=gpt-6-luna; last upstream error: '
           'upstream connect error or disconnect/reset before headers. reset reason: connection termination)')
UPSTREAM = 'upstream connect error or disconnect/reset before headers. reset reason: connection termination'


def cpa_reply(message=REFUSAL, retry_after='59', elapsed=.003, status=503):
    from model_providers_v2.http import Reply as HTTPReply
    headers = {'content-type': 'application/json'} | ({'retry-after': retry_after} if retry_after is not None else {})
    return HTTPReply(status=status, headers=headers, text=None, elapsed=elapsed,
                     body=dict(error=dict(message=message, type='server_error', code='internal_server_error')))


class LunaStream:
    status = 200

    def events(self):
        yield dict(type='response.created', response=dict(id='resp_fake'))
        yield dict(type='response.completed', response=dict(
            id='resp_fake', model='gpt-6-luna', status='completed',
            output=[dict(type='message', role='assistant', content=[dict(type='output_text', text='ok')])],
            usage=dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=0),
                       output_tokens_details=dict(reasoning_tokens=2))))

    def interrupt(self):
        pass

    def close(self):
        pass


class Scripted:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def call(self, *args, **kwargs):
        self.calls += 1
        return self.replies.pop(0)


class Clock:
    def __init__(self):
        self.now, self.slept = 1_000_000., []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def luna(tmp_path):
    def make(replies, *, seconds=3600, guard=lambda: None):
        clock, http = Clock(), Scripted(replies)
        client = transport.Luna(run_id='offline-cpa', line='codex', budget_usd=2, max_requests=20,
                                max_tokens=30_000_000, max_seconds=seconds, ledger_path=tmp_path/'luna.sqlite',
                                profile=p.ROOT/'opus_transfer_hybrid_20261102/luna-cpa.toml', http=http,
                                clock=clock, sleep=clock.sleep, guard=guard, refusals=tmp_path/'CPA_REFUSALS.jsonl',
                                streams=tmp_path/'LUNA_STREAMS.jsonl')
        return client, http, clock
    return make


def luna_rows(tmp_path):
    with sqlite3.connect(tmp_path/'luna.sqlite') as db:
        return [(state, tokens, usd, json.loads(receipt)) for state, tokens, usd, receipt in
                db.execute('SELECT state,actual_tokens,estimated_usd,receipt FROM calls ORDER BY rowid')]


def ask(client):
    return client.generate(system='s', items=[dict(role='user', content='hi')])


def test_a_cpa_refusal_is_booked_rejected_and_sent_again_after_retry_after(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after='59'), cpa_reply(retry_after='52'), LunaStream()])
    assert ask(client).text == 'ok' and http.calls == 3
    assert sum(clock.slept) == 60+53
    rows = luna_rows(tmp_path)
    assert [r[0] for r in rows] == ['rejected', 'rejected', 'known']
    assert all(r[1] == 0 and r[2] == 0 and r[3]['failure_type'] == 'CPARefused' for r in rows[:2])
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert [(x['attempt'], x['retry_after'], x['wait_seconds'], x['final']) for x in log] == [(1, 59, 60, False),
                                                                                           (2, 52, 53, False)]
    assert [x['request_id'] for x in log] == [r[3]['request_id'] for r in rows[:2]]


@pytest.mark.parametrize('reply', [
    cpa_reply(UPSTREAM, retry_after=None, elapsed=64.4),   # forwarded, cut upstream (opus-hard-screen2)
    cpa_reply(retry_after=None), cpa_reply(elapsed=6.), cpa_reply(retry_after='soon'), cpa_reply(retry_after='0'),
    cpa_reply(status=502), cpa_reply(UPSTREAM)])
def test_every_other_ambiguous_reply_stays_unknown_and_is_never_resent(tmp_path, luna, reply):
    from rsi_share_v33.client import CPAError
    client, http, clock = luna([reply, LunaStream()])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'unknown' and http.calls == 1 and not clock.slept
    assert [r[0] for r in luna_rows(tmp_path)] == ['unknown'] and not (tmp_path/'CPA_REFUSALS.jsonl').exists()
    assert transport.lost(caught.value) == caught.value.request_id


def test_refusals_end_known_after_the_last_attempt(tmp_path, luna):
    from rsi_share_v33.client import CPAError
    n = p.CPA_REFUSALS_PER_REQUEST+1
    client, http, clock = luna([cpa_reply() for _ in range(n)])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == n
    assert [r[0] for r in luna_rows(tmp_path)] == ['rejected']*n
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert len(log) == n and log[-1]['final'] and log[-1]['wait_seconds'] == 0 and not any(x['final'] for x in log[:-1])


def test_a_wait_past_the_run_deadline_ends_without_another_attempt(tmp_path, luna):
    from rsi_share_v33.client import CPAError
    client, http, clock = luna([cpa_reply(retry_after='59'), LunaStream()], seconds=30)
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == 1 and not clock.slept
    assert jsonl(tmp_path/'CPA_REFUSALS.jsonl')[0]['final'] is True


def test_a_stop_during_the_wait_ends_it_before_another_attempt(tmp_path, luna):
    class Stop(Exception):
        pass
    start = []

    def guard():
        if start and clock.now-start[0] > 5:
            raise Stop()
    client, http, clock = luna([cpa_reply(), LunaStream()], guard=guard)
    start.append(clock.now)
    with pytest.raises(Stop):
        ask(client)
    assert http.calls == 1 and 5 < sum(clock.slept) <= 7 and [r[0] for r in luna_rows(tmp_path)] == ['rejected']


def test_a_long_retry_after_is_a_known_refusal_that_is_not_waited_out(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after=str(p.CPA_RETRY_AFTER_MAX+1)), LunaStream()])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and http.calls == 1 and not clock.slept
    assert [r[0] for r in luna_rows(tmp_path)] == ['rejected'] and transport.lost(caught.value) is None
    log = jsonl(tmp_path/'CPA_REFUSALS.jsonl')
    assert len(log) == 1 and log[0]['final'] is True and log[0]['wait_seconds'] == 0 and log[0]['retry_after'] == 301
    # days without a usable account (a weekly quota) are refused the same way
    client, http, clock = luna([cpa_reply(retry_after='530169')])
    with pytest.raises(CPAError) as caught:
        ask(client)
    assert caught.value.outcome == 'not_sent' and not clock.slept


def test_each_luna_request_records_its_timing_under_its_ledger_id(tmp_path, luna):
    client, http, clock = luna([cpa_reply(retry_after='59'), LunaStream()])
    assert ask(client).text == 'ok'
    rows, log = luna_rows(tmp_path), jsonl(tmp_path/'LUNA_STREAMS.jsonl')
    assert [x['request_id'] for x in log] == [r[3]['request_id'] for r in rows]
    assert [(x['client_outcome'], x['outcome']) for x in log] == [('not_sent', 'cpa_refusal'), ('known', 'stream')]
    assert all(isinstance(x['header_seconds'], float) and x['timeout_seconds'] > 0 for x in log)
    assert log[1]['events'] == 2 and log[1]['keepalives'] == 0 and log[1]['stream_error'] is None


def test_a_request_without_a_reply_records_how_long_it_waited_and_stays_unknown(tmp_path, luna):
    from model_providers_v2.http import Broken

    class Hung(Scripted):
        def call(self, *args, **kwargs):
            self.calls += 1
            raise Broken('stream read failed: timeout')
    client, http, clock = luna([])
    client.http.inner = Hung([])
    with pytest.raises(CPAError) as caught:
        ask(client)
    log = jsonl(tmp_path/'LUNA_STREAMS.jsonl')
    assert caught.value.outcome == 'unknown' and transport.lost(caught.value) == caught.value.request_id
    assert [r[0] for r in luna_rows(tmp_path)] == ['unknown'] and client.http.inner.calls == 1
    assert len(log) == 1 and (log[0]['outcome'], log[0]['error'], log[0]['client_outcome']) == ('no_reply', 'Broken', 'unknown')


def test_a_timed_stream_passes_every_event_through_and_records_its_silences():
    from model_providers_v2.http import Broken
    ticks = iter([0., 1., 31., 61., 62., 63.])

    class Inner:
        status = 200

        def events(self):
            for kind in ('response.created', 'keepalive', 'keepalive', 'response.completed'):
                yield dict(type=kind)

        def interrupt(self):
            self.interrupted = True
    timing = {}
    stream = transport.TimedStream(Inner(), lambda: next(ticks), timing)
    assert [e['type'] for e in stream.events()] == ['response.created', 'keepalive', 'keepalive', 'response.completed']
    stream.interrupt()
    assert stream.inner.interrupted and stream.status == 200
    assert timing == dict(max_gap_seconds=30., max_progress_gap_seconds=61., events=2, keepalives=2, stream_error=None)

    class Cut(Inner):
        def events(self):
            yield dict(type='response.created')
            raise Broken('stream read failed')
    timing, ticks = {}, iter([0., 1., 2.])
    with pytest.raises(Broken):
        list(transport.TimedStream(Cut(), lambda: next(ticks), timing).events())
    assert timing['stream_error'] == 'Broken' and timing['events'] == 1


# ---- technical gate ---------------------------------------------------------------------------

def test_the_technical_gate_allows_six_generations(monkeypatch):
    import inspect
    sent = []
    reply = SimpleNamespace(message=dict(stop_reason='tool_use'))
    monkeypatch.setattr(technical.NativeGenerate, 'generate', lambda self, **kw: (sent.append(self.n), reply)[1])
    gate = technical.GateClient(SimpleNamespace(cfg=None))
    for _ in range(p.TECHNICAL_GENERATIONS):
        assert gate.generate(tools=[dict(name='program')]) is reply
    with pytest.raises(RuntimeError, match='cap reached'):
        gate.generate(tools=[dict(name='program')])
    with pytest.raises(ValueError, match='Technical tools'):
        technical.GateClient(SimpleNamespace(cfg=None)).generate(tools=[])
    assert sent == list(range(1, 7)) and isinstance(gate, technical.TechnicalClient)
    source = inspect.getsource(technical.one)
    assert 'proxy=GateClient(client)' in source and 'generation_cap=p.TECHNICAL_GENERATIONS' in source


# ---- preflight --------------------------------------------------------------------------------

def preflight_setup(tmp_path, *, image=None, fail=(), label='run'):
    made = []

    class VM:
        def run_script(self, lang, code, timeout=0):
            bad = any(f in code for f in fail)
            out = '' if bad else 'SYNTAX_OK\n'+p.LIBRARY_SHA256+'  '+p.LIBRARY_PATH+'\n'
            return SimpleNamespace(exit_code=1 if bad else 0, stdout=out)

    class Factory:
        def __init__(self, name, task):
            self.name, self.task, self.output = name, task, tmp_path/label/name
            self.docker = SimpleNamespace(call=lambda *a, **k: SimpleNamespace(stdout=((image or p.IMAGES[task])+'\n').encode()))

        def create(self, found, role):
            made.append((self.name, self.task, found, role))
            return VM()

        def close(self):
            pass
    return SimpleNamespace(root=tmp_path/label, factory=lambda name, task=None: Factory(name, task)), made


def test_preflight_checks_the_pinned_image_public_file_library_and_skill_syntax(tmp_path, monkeypatch):
    monkeypatch.setattr(skill, 'install', lambda vm, files: dict(path=p.SKILL_DIR, files={}, skill_sha256=skill.digest(files)))
    _, peer = peer_material(tmp_path)
    rt, made = preflight_setup(tmp_path)
    preflight.run(rt, peer)
    assert p.read(tmp_path/'run/PREFLIGHT.json')['passed'] and all(m[1] == p.TASK and m[2] == p.TASK_IMAGE for m in made)
    for n, (kwargs, message) in enumerate(((dict(image='sha256:other'), 'Pinned task image'), (dict(fail=('/solution',)), 'Nonpublic'),
                            (dict(fail=('/app/alpine.iso',)), 'public instruction'), (dict(fail=('ld.so.preload',)), 'library or apt'),
                            (dict(fail=('bash -n',)), 'install or parse'))):
        rt, _ = preflight_setup(tmp_path, label=f'bad{n}', **kwargs)
        with pytest.raises(RuntimeError, match=message):
            preflight.run(rt, peer)


def test_stage_one_preflight_checks_both_images_and_needs_the_controls(tmp_path):
    rt, made = preflight_setup(tmp_path)
    (tmp_path/'run').mkdir()
    preflight.run_source(rt, control=lambda r: dict(passed=True))
    value = p.read(tmp_path/'run/PREFLIGHT.json')
    assert value['controls_passed'] is True and [i['task'] for i in value['images']] == [p.SOURCE_TASK, p.TASK]
    assert {m[2] for m in made} == {p.SOURCE_IMAGE, p.TASK_IMAGE}
    rt, _ = preflight_setup(tmp_path, label='other')

    def failing(r):
        raise RuntimeError('A native-score control failed; no model request is sent')
    with pytest.raises(RuntimeError, match='no model request'):
        preflight.run_source(rt, control=failing)
    assert not (tmp_path/'other/PREFLIGHT.json').exists()


# ---- owner window -------------------------------------------------------------------------------

def owner_setup(monkeypatch, tmp_path, *, admission_ok=True, vm_memory=8, failure='none'):
    import opus_resource_admission_v2_20261103.admission as pressure
    from opus_git_static_v6_20261103 import diagnostics
    monkeypatch.setattr(p, 'OUTPUT', tmp_path/'output')
    monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'lock1', tmp_path/'lock2']
    for f in locks:
        f.write_text('')
    monkeypatch.setattr(window, 'LOCKS', locks)
    monkeypatch.setattr(window, 'verify_freeze', lambda: 'frozen')
    monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    state = {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS}
    monkeypatch.setattr(window, 'ledger_state', lambda run_id: state)
    auth = tmp_path/'approved.json'
    auth.write_text(json.dumps(approved()))

    def baseline(*a, **k):
        if not admission_ok:
            raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
        return {'passed': True}
    monkeypatch.setattr(pressure, 'host_baseline', baseline)
    calls, constructed, scientific = [], [], []

    def shell(args, **kwargs):
        calls.append(tuple(args))
        if args[1] == 'status':
            return SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running')
        if args[1] == 'list':
            return SimpleNamespace(returncode=0, stdout=json.dumps(dict(name='tb2', status='Running',
                                   memory=vm_memory*1024**3, cpus=6)), stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(window.subprocess, 'run', shell)
    monkeypatch.setattr(window.subprocess, 'Popen', lambda *a, **k: SimpleNamespace(terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(window.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(qemu, 'Monitor', lambda *a: SimpleNamespace(start=lambda: None, close=lambda: None,
                                                                    settle=lambda *a: {'passed': True}))

    def make(*args, **kw):
        rt = FixtureRuntime(args[0])
        rt.finish('background-settlement', 'known')
        return rt
    monkeypatch.setattr(own_runtime, 'Runtime', make)
    path, _ = peer_material(tmp_path/'material')
    monkeypatch.setattr(p, 'SKILL_MATERIAL', path)

    def qualify(rt, peer):
        if failure == 'preflight':
            raise RuntimeError('synthetic preflight failure')
        claim(rt.root/'PREFLIGHT.json', dict(passed=True, synthetic=True))
    monkeypatch.setattr(preflight, 'run', qualify)
    monkeypatch.setattr(transport, 'create_clients', lambda *a, **k: (constructed.append(k['run_id']),
                        SimpleNamespace(opener=None), None))
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)

    def gate(rt):
        if failure == 'technical':
            raise RuntimeError('synthetic transport failure')
    monkeypatch.setattr(technical, 'run', gate)

    def run(rt):
        scientific.append(True)
        ids = [x['id'] for x in p.remaining_positions()]
        if failure == 'truncated':
            return dict(completed=ids[1:], interrupted_known=ids[:1], interrupted_unknown=[])
        if failure == 'unknown':
            return dict(completed=ids[2:], interrupted_known=[], interrupted_unknown=ids[:2])
        return dict(completed=ids if failure != 'missing' else ids[1:], interrupted_known=[], interrupted_unknown=[])
    monkeypatch.setattr(campaign, 'run', run)
    return auth, calls, constructed, scientific


def test_noisy_host_leaves_run_identity_unused(monkeypatch, tmp_path):
    auth, calls, constructed, scientific = owner_setup(monkeypatch, tmp_path, admission_ok=False)
    assert runner.main(auth) == 1
    assert not p.OUTPUT.exists() and not constructed and not scientific
    assert all(c[1] == 'status' for c in calls)
    failures = list((tmp_path/'admission').glob('*/FAILURE.json'))
    assert len(failures) == 1 and p.read(failures[0])['run_identity_unused'] is True


@pytest.mark.parametrize('failure,vm_memory', [('none', 8), ('truncated', 8), ('unknown', 8), ('missing', 8),
                                               ('preflight', 8), ('technical', 8), ('vm', 6)])
def test_main_owner_cleanup_and_model_boundary(monkeypatch, tmp_path, failure, vm_memory):
    auth, calls, constructed, scientific = owner_setup(monkeypatch, tmp_path, vm_memory=vm_memory, failure=failure)
    code = runner.main(auth)
    ok = failure in ('none', 'truncated', 'unknown')
    assert code == (0 if ok else 1)
    assert bool(constructed) == (failure not in ('preflight', 'vm')) and constructed[:1] in ([], [p.RUN_ID])
    assert bool(scientific) == (failure in ('none', 'truncated', 'unknown', 'missing'))
    assert any(x[1] == 'stop' for x in calls) and p.read(p.OUTPUT/'CLEANUP.json')['passed'] is True
    assert p.read(p.OUTPUT/'STATUS.json')['stage'] == ('completed' if ok else 'stopped_requires_review')
    starts = [c for c in calls if c[1] == 'start']
    assert starts and starts[0][-4:] == ('--cpu', '6', '--memory', '8')


def test_freeze_holds_the_tasks_library_and_inputs_and_never_task_tests():
    from . import freeze
    files = [str(x) for x in freeze.data_files()]
    assert not any('/tests/' in f for f in files)
    for path in (p.LIBRARY, p.LIBRARY_SOURCE, p.PROBE_EVIDENCE, p.TASK_MANIFEST, p.EXCLUSIONS):
        assert str(path) in files
    for folder in p.TASK_DIRS.values():
        assert str(folder/'instruction.md') in files and str(folder/'task.toml') in files
    assert str(p.SKILL_MATERIAL) in files and str(p.BUILD_OUTPUT/'SKILL_RESULT.json') in files
    assert str(p.STOPPED_OUTPUT/'FAILURE.json') in files and str(p.SECOND_STOPPED_OUTPUT/'FAILURE.json') in files
    assert not any('/positions/' in f for f in files)
    assert any(m.endswith('skillbuild') for m in freeze.ENTRY) and any(m.endswith('controls') for m in freeze.ENTRY)


# ---- first submission: the moment only ------------------------------------------------------------

def test_the_first_verifier_call_records_its_moment_once_before_the_verifier(tmp_path, monkeypatch):
    import core.loop as loop
    from opus_transfer_live_20261102.mechanism import CURRENT
    order = []

    def verify(instruction, vm, cfg, sink=None, turn_no=0, **kwargs):
        order.append(('verify', turn_no, (tmp_path/'d/FIRST_SUBMISSION.json').exists()))
        return 'pass', None
    monkeypatch.setattr(loop, 'verify_independent', verify)
    wrapped = position.install_first_submission_hook()
    assert loop.verify_independent is wrapped and position.install_first_submission_hook() is wrapped
    assert wrapped.original is verify
    # no Delivery in this context: a pass-through, nothing recorded
    assert loop.verify_independent('task', object(), None, None, 1) == ('pass', None) and not (tmp_path/'d').exists()
    delivery = position.Delivery(dict(id='p1-N', arm='N'), tmp_path/'d', None)
    token = CURRENT.set(delivery)
    try:
        delivery.inject('public task')
        loop.verify_independent('task', object(), None, None, 4, wall_budget=10)
        loop.verify_independent('task', object(), None, None, 9)
    finally:
        CURRENT.reset(token)
    assert order == [('verify', 1, False), ('verify', 4, True), ('verify', 9, True)]
    sub = p.read(tmp_path/'d/FIRST_SUBMISSION.json')
    assert sub['turn'] == 4 and sub['actor_requests'] == 1 and sub['before_verifier'] and 'archive' not in sub
    assert delivery.first_submission == dict(epoch=sub['epoch'], turn=4, actor_requests=1)
    assert [x['kind'] for x in jsonl(tmp_path/'d/DELIVERY.jsonl')] == ['request_input', 'first_submission']


def scored_position(tmp_path, pos_id, *, submitted):
    root = tmp_path/'positions'/pos_id
    claim(root/'START.json', dict(epoch=1000.))
    lock_value = dict(active_seconds=600., scores_read=False, first_submission=None, first_submission_sha256=None)
    if submitted:
        claim(root/'FIRST_SUBMISSION.json', dict(epoch=1180., turn=2, actor_requests=2, before_verifier=True, scores_read=False))
        lock_value.update(first_submission=dict(epoch=1180., turn=2, actor_requests=2), first_submission_sha256=p.sha(root/'FIRST_SUBMISSION.json'))
    claim(root/'PUBLIC_LOCK.json', lock_value)
    claim(root/'SKILL_USE.json', dict(ran=False, read=False, copied=False, scores_read=False))
    lock = tmp_path/'position_locks'/pos_id/'PUBLIC_LOCK.json'
    claim(lock, dict(scores_read=False, first_submission_sha256=lock_value['first_submission_sha256'], skill_use_sha256=p.sha(root/'SKILL_USE.json')))
    claim(root/'RESULT.json', dict(reward=1, native_original_candidate=True, position_pregrade_lock_sha256=p.sha(lock)))
    claim(root/'actor/result.json', dict(status='done', inspections=[[3, 'witnessgate'], [4, 'pass']]))
    return root


def test_position_row_reads_the_first_submission_or_the_time_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path)
    monkeypatch.setattr(analyze, 'position_cost', lambda calls: {})
    scored_position(tmp_path, 'p1-N', submitted=True)
    row = analyze.position_row(next(r for r in p.positions() if r['id'] == 'p1-N'), [])
    assert row['submitted'] and row['first_submission_seconds'] == pytest.approx(180.) and row['reward'] == 1
    assert row['actor_seconds'] == pytest.approx(600.) and row['inspection_log'] == [[3, 'witnessgate'], [4, 'pass']]
    scored_position(tmp_path, 'p1-S', submitted=False)
    row = analyze.position_row(next(r for r in p.positions() if r['id'] == 'p1-S'), [])
    assert not row['submitted'] and row['first_submission_seconds'] == float(p.ACTOR_SECONDS)
    # a changed record after the lock stops the analysis
    root = tmp_path/'positions/p1-N'
    (root/'FIRST_SUBMISSION.json').write_text(json.dumps(dict(epoch=1.)))
    with pytest.raises(RuntimeError, match='changed after'):
        analyze.position_row(next(r for r in p.positions() if r['id'] == 'p1-N'), [])


def test_position_row_reads_a_source_position_from_its_own_run(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path/'other')
    monkeypatch.setattr(analyze, 'position_cost', lambda calls: {})
    scored_position(tmp_path, 'source-1', submitted=True)
    row = analyze.position_row(p.source_positions()[0], [], (), tmp_path)
    assert row['reward'] == 1 and row['task'] == p.SOURCE_TASK and row['first_submission_seconds'] == pytest.approx(180.)


def test_stage_one_summary_separates_writer_sources_and_gate(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path)
    claim(tmp_path/'CONTROLS.json', dict(passed=True))
    claim(tmp_path/'SKILL_RESULT.json', dict(passed=True, attempts=[dict(attempt=1)]))
    (tmp_path/'PRESSURE_EVENTS.jsonl').write_text(json.dumps(dict(frame=dict(guest=dict(meminfo_kB=dict(MemAvailable=4*1024**2),
        containers=[{'memory.peak': 2*1024**3}])), state={}))+'\n')
    rows = [dict(id='a', state='known', actual_tokens=100, estimated_usd=.1, reserved_tokens=1, reserved_usd=.1, position='skill-writer'),
            dict(id='b', state='known', actual_tokens=7000, estimated_usd=.1, reserved_tokens=1, reserved_usd=.1, position='source-1'),
            dict(id='c', state='known', actual_tokens=50, estimated_usd=.1, reserved_tokens=1, reserved_usd=.1, position='technical')]
    monkeypatch.setattr(analyze, 'audit', lambda run: dict(run_id=run, providers=dict(luna=dict(rows=rows))))
    value = analyze.source_stage()
    assert value['finance']['run_id'] == p.BUILD_RUN_ID and value['writer_tokens'] == 100 and value['source_tokens'] == 7000
    assert value['technical_tokens'] == 50 and value['controls'] == dict(passed=True) and value['skill'] == [dict(attempt=1)]
    assert value['memory'] == dict(vm_available_lowest_bytes=4*1024**3, container_peak_bytes_highest=2*1024**3)
    assert [r['id'] for r in value['rows']] == [r['id'] for r in p.source_positions()] and not value['rows'][0]['started']


# ---- stage 1: the writer sees only the source task's public records -------------------------------

def source_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path)
    for row in p.source_positions():
        folder = tmp_path/'positions'/row['id']/'actor/iter_01'
        folder.mkdir(parents=True)
        (folder/'program.sh').write_text(f'echo public program of {row["id"]}\n')
        (folder/'trace.txt').write_text('public output\n')
        (folder/'transcript.json').write_text('private reasoning must not be read')
        (tmp_path/'positions'/row['id']/'RESULT.json').write_text(json.dumps(dict(reward=1, secret='native score must not be read')))
        grading = tmp_path/'positions'/row['id']/'grading'
        grading.mkdir()
        (grading/'SCORE.json').write_text('native score must not be read')


def test_the_writer_sees_public_files_of_all_sources_and_nothing_about_scores_or_the_receiver(tmp_path, monkeypatch):
    source_fixture(tmp_path, monkeypatch)
    value = skillbuild.evidence()
    assert value['task_instruction'] == p.task(p.SOURCE_TASK)['instruction'] and 'previous_attempt' not in value
    assert [s['position'] for s in value['earlier_attempts']] == [f'source-{i}' for i in range(1, 5)]
    for s in value['earlier_attempts']:
        assert s['public_files'] and s['text'] and len(s['text']) <= p.SOURCE_CHARS
        assert set(Path(k).name for k in s['public_files']) == {'program.sh', 'trace.txt'}
    text = json.dumps(value)
    for word in ('native score', 'private reasoning', 'reward', p.TASK):
        assert word not in text
    assert skillbuild.evidence(dict(attempt=1, problem='x'))['previous_attempt'] == dict(attempt=1, problem='x')
    # neither the writer's prompt nor the receiver's task appears in what the writer is told
    for word in ('ssh', 'SSH', '2222', p.TASK):
        assert word not in skill.WRITER_SYSTEM
    assert 'different task' in skill.WRITER_SYSTEM and 'options' in skill.WRITER_SYSTEM


class BuildRuntime:
    def __init__(self, root):
        self.root = root

    def guard(self):
        pass


def test_build_feeds_back_format_and_selftest_failures_and_passes_on_the_third(tmp_path, monkeypatch):
    source_fixture(tmp_path, monkeypatch)
    broken = dict(FILES, **{'run.sh': '#!/bin/bash\nexit 3\n'})
    replies = iter(['{"files": {}}', blocks(broken), 'Files:\n'+blocks(FILES)])
    seen = []

    def generate(runtime, value):
        seen.append(value)
        return next(replies), f'req-{len(seen)}'

    def selftest(runtime, image, files, attempt):
        assert image == p.SOURCE_IMAGE
        ok = files == FILES
        return dict(passed=ok, exit_code=0 if ok else 3, timed_out=False,
                    output_tail='SELFTEST_PASS' if ok else '+ bash /opt/peer-skill/run.sh\nexit 3')
    result = skillbuild.build(BuildRuntime(tmp_path), generate=generate, selftest=selftest)
    assert result['passed'] and result['attempt'] == 3 and result['files'] == FILES and result['human_edits'] == 0
    assert 'previous_attempt' not in seen[0] and 'file blocks' in seen[1]['previous_attempt']['problem']
    assert seen[2]['previous_attempt']['files'] == broken and seen[2]['previous_attempt']['selftest_exit_code'] == 3
    assert 'exit 3' in seen[2]['previous_attempt']['selftest_output_tail']
    assert p.read(tmp_path/'SKILL_RESULT.json')['skill_sha256'] == skill.digest(FILES)
    assert (tmp_path/'skill/1/REJECTED.json').exists() and p.read(tmp_path/'skill/3/OUTSIDE_IGNORED.json')['characters'] == 6
    assert set(result['source_public_files']) == {r['id'] for r in p.source_positions()}
    assert result['source_task'] == p.SOURCE_TASK and result['source_image'] == p.SOURCE_IMAGE


def test_the_largest_writer_retry_fits_the_client_input_bound(tmp_path, monkeypatch):
    from model_providers_v2 import responses
    from model_providers_v2.profile import load_profile
    from rsi_share_v33.client import estimate
    source_fixture(tmp_path, monkeypatch)
    for row in p.source_positions():
        (tmp_path/'positions'/row['id']/'actor/iter_01/trace.txt').write_text('x y z "q"\n'*20000)
    cap = load_profile(p.ROOT/'opus_transfer_hybrid_20261102/luna-cpa.toml').input_hard_cap

    def bound(value):
        return estimate(dict(model='gpt-6-luna', instructions=skill.WRITER_SYSTEM,
                             input=[responses.message('user', json.dumps(value, ensure_ascii=False))]))
    files = {n: ('echo "a\\\\b" \'x\'\n'*2000)[:p.SKILL_FILE_CAP] for n in p.SKILL_FILES}
    previous = dict(attempt=2, files=files, selftest_exit_code=1, selftest_timed_out=False,
                    selftest_output_tail=('+ printf "%s\\\\n" "$x"\n'*2000)[:p.SELFTEST_TAIL_CHARS])
    assert bound(skillbuild.evidence()) < bound(skillbuild.evidence(previous)) < cap


def test_build_with_no_passing_skill_stops_the_round(tmp_path, monkeypatch):
    source_fixture(tmp_path, monkeypatch)
    result = skillbuild.build(BuildRuntime(tmp_path), generate=lambda rt, v: (blocks(FILES), 'req'),
                              selftest=lambda rt, image, files, attempt: dict(passed=False, exit_code=1, timed_out=False, output_tail='no'))
    assert result['passed'] is False and result['stage2_must_not_start'] and len(result['attempts']) == p.WRITER_ATTEMPTS


def test_selftest_runs_traced_in_a_fresh_container_of_the_source_task(tmp_path, monkeypatch):
    monkeypatch.setattr(skill, 'install', lambda vm, files: dict(path=p.SKILL_DIR, files={}, skill_sha256=skill.digest(files)))
    made = []

    class VM:
        def __init__(self, stdout, code):
            self.stdout, self.code, self.scripts = stdout, code, []

        def run_script(self, lang, code, timeout=0):
            self.scripts.append((code, timeout))
            if 'selftest.sh' in code:
                return SimpleNamespace(exit_code=self.code, stdout=self.stdout)
            return SimpleNamespace(exit_code=0, stdout='')

    class Factory:
        def __init__(self, name, task, vm):
            self.name, self.task, self.vm, self.output = name, task, vm, tmp_path/name

        def create(self, image, role):
            made.append((self.name, self.task, image, role))
            return self.vm

        def close(self):
            pass

    for stdout, code, passed in (('+ bash run.sh\nSELFTEST_PASS\n', 0, True), ('SELFTEST_PASS later\n', 0, False),
                                 ('SELFTEST_PASS\n', 1, False)):
        vm = VM(stdout, code)
        rt = SimpleNamespace(factory=lambda name, task=None: Factory(name, task, vm))
        result = skillbuild.selftest(rt, p.SOURCE_IMAGE, FILES, len(made)+1)
        assert result['passed'] is passed and result['model_calls'] == 0
        assert any('SHELLOPTS=xtrace' in s and p.SKILL_DIR+'/selftest.sh' in s and t == p.SELFTEST_SECONDS for s, t in vm.scripts)
    assert all(m[1] == p.SOURCE_TASK and m[2] == p.SOURCE_IMAGE and m[3] == 'preflight' for m in made)


def test_material_requires_a_cleanly_completed_passed_build(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path/'build')
    monkeypatch.setattr(p, 'SKILL_MATERIAL', tmp_path/'SKILL_MATERIAL.json')
    (tmp_path/'build').mkdir()
    claim(tmp_path/'build/SKILL_RESULT.json', dict(passed=True, files=FILES, skill_sha256=skill.digest(FILES), attempt=2))
    (tmp_path/'build/STATUS.json').write_text(json.dumps(dict(stage='stopped_requires_review')))
    with pytest.raises(RuntimeError, match='cleanly completed'):
        skillbuild.material()
    (tmp_path/'build/STATUS.json').write_text(json.dumps(dict(stage='completed')))
    skillbuild.material()
    value = p.read(tmp_path/'SKILL_MATERIAL.json')
    assert value['files'] == FILES and value['build_result_sha256'] == p.sha(tmp_path/'build/SKILL_RESULT.json')
    assert value['build_run_id'] == p.BUILD_RUN_ID and value['human_edits'] == 0
    with pytest.raises(FileExistsError):
        skillbuild.material()


def stage_one_setup(monkeypatch, tmp_path, failure=None):
    from opus_git_static_v6_20261103 import diagnostics
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path)
    order = []

    def qualify(rt):
        order.append('preflight')
        if failure == 'controls':
            raise RuntimeError('A native-score control failed; no model request is sent')
        claim(tmp_path/'PREFLIGHT.json', dict(passed=True))
        claim(tmp_path/'CONTROLS.json', dict(passed=True))
    monkeypatch.setattr(preflight, 'run_source', qualify)
    monkeypatch.setattr(transport, 'create_clients', lambda *a, **k: (order.append(('clients', k['run_id'])),
                        (SimpleNamespace(), SimpleNamespace(opener=None), None))[1])
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)
    monkeypatch.setattr(technical, 'run', lambda rt: order.append('technical'))
    ids = [r['id'] for r in p.source_positions()]

    def positions_run(rt, rows=None):
        order.append(('positions', [r['id'] for r in rows]))
        return dict(completed=ids, interrupted_known=[], interrupted_unknown=[])
    monkeypatch.setattr(campaign, 'run', positions_run)
    monkeypatch.setattr(skillbuild, 'build', lambda rt: (order.append('writer'), dict(passed=failure != 'writer'))[1])
    return order, ids, SimpleNamespace(guard=lambda: None, root=tmp_path)


def test_stage_one_runs_controls_gate_sources_writer_in_that_order(tmp_path, monkeypatch):
    order, ids, rt = stage_one_setup(monkeypatch, tmp_path)
    stages = []
    result = skillbuild.body(rt, time.time()+100, stages.append)
    assert order == ['preflight', ('clients', p.BUILD_RUN_ID), 'technical', ('positions', ids), 'writer']
    assert stages == ['zero_model_preflight_and_controls', 'technical_preflight', 'four_source_positions_two_at_once', 'skill_packaging']
    assert p.read(tmp_path/'MODEL_GATE.json')['first_model_not_yet_sent'] and p.read(tmp_path/'SOURCE_RESULT.json')['completed'] == ids
    assert skillbuild.accounted(result) is True


def test_stage_one_sends_no_model_request_when_a_control_fails(tmp_path, monkeypatch):
    order, _, rt = stage_one_setup(monkeypatch, tmp_path, failure='controls')
    with pytest.raises(RuntimeError, match='no model request'):
        skillbuild.body(rt, time.time()+100, lambda s: None)
    assert order == ['preflight'] and not (tmp_path/'MODEL_GATE.json').exists()


def test_stage_one_is_not_accounted_without_a_passed_skill_or_every_source(tmp_path, monkeypatch):
    ids = [r['id'] for r in p.source_positions()]
    good = dict(completed=ids, interrupted_known=[], interrupted_unknown=[])
    assert skillbuild.accounted(dict(passed=True, sources=good))
    assert not skillbuild.accounted(dict(passed=False, sources=good)) and not skillbuild.accounted(None)
    assert not skillbuild.accounted(dict(passed=True, sources=dict(good, completed=ids[1:])))
    assert skillbuild.accounted(dict(passed=True, sources=dict(completed=ids[1:], interrupted_known=[], interrupted_unknown=ids[:1])))


def test_source_positions_run_with_nothing_added_and_are_scored_after_their_lock(tmp_path, monkeypatch):
    installs = []
    monkeypatch.setattr(skill, 'install', lambda vm, files: installs.append(files))
    rt = ScreenFixtureRuntime(tmp_path)
    rows = p.source_positions()
    actor = position.Positions(rt, {p.SOURCE_TASK: dict(instruction='Run a public process check.', actor_seconds=10)},
                               {p.SOURCE_TASK: 'synthetic-image'}, peer=None, archive=tar_archive)
    observed = []
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.01, rows=rows)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=ids, interrupted_known=[], interrupted_unknown=[]) and sorted(observed) == sorted(ids)
        assert not installs and all(rt.made[i] == p.SOURCE_TASK for i in ids)
        wire = jsonl(tmp_path/'FIXTURE_WIRE.jsonl')
        assert not any(p.SKILL_DIR in x['user'] for x in wire)
        assert all(p.read(tmp_path/'position_locks'/i/'PUBLIC_LOCK.json')['skill_hashes'] == [] for i in ids)
    finally:
        rt.close()
        install_transport(None)


def test_campaign_needs_the_skill_only_when_a_row_is_S(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'SKILL_MATERIAL', tmp_path/'missing.json')
    rt = ScreenFixtureRuntime(tmp_path)
    try:
        with pytest.raises(FileNotFoundError):
            campaign.run(rt, stagger=.01, rows=p.positions()[:2])
    finally:
        rt.close()


# ---- what this machine forces: 4 GiB containers, the library -------------------------------------

class RecordingDocker(qemu.TaskDocker):
    """TaskDocker with the parent's subprocess call replaced by a record and a canned reply."""
    def __init__(self, memory=None):
        self.journal = None
        self.sized = set()
        self.calls = []
        self.memory = memory


@pytest.fixture
def task_docker(monkeypatch):
    from opus_transfer_hybrid_20261102.runtime import Docker

    def parent(self, *args, data=None, timeout=180, check=True):
        self.calls.append(tuple(args))
        stdout = json.dumps(dict(Memory=self.memory or p.CONTAINER_MEMORY_BYTES, NanoCpus=10**9)).encode() if args[0] == 'inspect' else b''
        return subprocess.CompletedProcess(args, 0, stdout, b'')
    monkeypatch.setattr(Docker, 'call', parent)
    return RecordingDocker


def run_args(image, *extra):
    return ('run', '-d', '--name', 'rsi-codex-cross-skill1-target-1', '--memory', '2147483648', '--cpus', '1', *extra, image, '-c', 'sleep')


@pytest.mark.parametrize('image', [p.SOURCE_IMAGE, p.TASK_IMAGE])
def test_task_containers_get_their_memory_and_the_library(task_docker, image):
    docker = task_docker()
    docker.call(*run_args(image))
    name = 'rsi-codex-cross-skill1-target-1'
    assert docker.calls[0][docker.calls[0].index('--memory')+1] == str(4*1024**3)
    assert docker.calls[1] == ('cp', str(p.LIBRARY), f'{name}:{p.LIBRARY_PATH}')
    assert docker.calls[2][:3] == ('exec', name, 'sh') and '/etc/ld.so.preload' in docker.calls[2][-1]
    assert "sed -i '/debian-security/d' /etc/apt/sources.list" in docker.calls[2][-1]
    # the frozen factory's own check keeps its literal; the real limit was checked here
    answer = docker.call('inspect', name, '--format', '{{json .HostConfig}}')
    assert json.loads(answer.stdout)['Memory'] == p.FRAMEWORK_MEMORY_BYTES


def test_a_task_container_without_its_real_limit_stops(task_docker):
    from rsiagent_return_v3.transport import InfrastructureFailure
    docker = task_docker(memory=p.FRAMEWORK_MEMORY_BYTES)
    docker.call(*run_args(p.TASK_IMAGE))
    with pytest.raises(InfrastructureFailure, match='not enforced'):
        docker.call('inspect', 'rsi-codex-cross-skill1-target-1', '--format', '{{json .HostConfig}}')


def test_other_images_and_verifier_snapshots_pass_through(task_docker):
    docker = task_docker()
    args = run_args(p.TECH_IMAGE)
    docker.call(*args)
    assert docker.calls == [args]
    docker = task_docker()
    args = run_args('rsi-snapshot:x', '--read-only', '--network', 'none')
    docker.call(*args)
    assert docker.calls == [args]
    docker = task_docker()
    args = run_args(p.TASK_IMAGE, '--read-only')
    docker.call(*args)
    assert docker.calls == [args]
    answer = docker.call('inspect', 'other', '--format', '{{json .HostConfig}}')
    assert json.loads(answer.stdout)['Memory'] == p.CONTAINER_MEMORY_BYTES


def test_an_unexpected_framework_limit_is_refused(task_docker):
    from rsiagent_return_v3.transport import InfrastructureFailure
    args = list(run_args(p.TASK_IMAGE))
    args[args.index('--memory')+1] = '1'
    with pytest.raises(InfrastructureFailure, match='Unexpected'):
        task_docker().call(*args)


# ---- what this machine forces: the verifier's terminal probes ---------------------------------------

def probe_code(**data):
    return "rsi-probe '"+json.dumps(data)+"'"


def test_terminal_probes_are_fixed_scripts_with_only_a_port_and_a_password_as_data():
    argv = qemu.command(probe_code(op='telnet', port=6665))
    assert argv[:3] == ['timeout', '--kill-after=5s', '60s'] and argv[3:5] == ['expect', '-c']
    assert 'spawn telnet 127.0.0.1 6665' in argv[5] and 'send "\\r"' in argv[5] and 'root' not in argv[5]
    argv = qemu.command(probe_code(op='ssh', port=2222, password='password123'))
    assert '-p 2222 root@localhost {echo SSH_$((40+2))_OK}' in argv[5] and 'send "password123\\r"' in argv[5]
    assert 'puts "SSH_LOGIN_OK"' in argv[5] and 'log_user 0' in argv[5]
    # the probe's own text cannot read as success: the marker needs the remote shell's arithmetic
    assert 'SSH_42_OK' not in argv[5].split('expect {')[0]


@pytest.mark.parametrize('data,message', [
    (dict(op='telnet', port='6665'), 'Port'), (dict(op='telnet', port=0), 'Port'), (dict(op='telnet', port=70000), 'Port'),
    (dict(op='telnet', port=6665, extra=1), 'Unexpected'), (dict(op='ssh', port=2222), 'takes op'),
    (dict(op='ssh', port=2222, password=5), 'takes op'), (dict(op='ssh', port=2222, password='a"; exec rm'), 'characters'),
    (dict(op='ssh', port=2222, password='$(x)'), 'characters'), (dict(op='ssh', port=2222, password='x', user='a'), 'takes op')])
def test_invalid_terminal_probes_are_refused(data, message):
    with pytest.raises(ValueError, match=message):
        qemu.command(probe_code(**data))


@pytest.mark.parametrize('code', ['echo hi', probe_code(op='http', port=80, path='/'), probe_code(op='processes'), "rsi-probe 'not json'", None])
def test_anything_else_is_left_to_the_shared_probe(code):
    assert qemu.command(code) is None


def test_terminal_probes_pass_the_program_guards():
    from rsi_share_v33.tb2 import refused
    from rsiagent_return_v3.boundary import guard_program
    for code in (probe_code(op='telnet', port=6665), probe_code(op='ssh', port=2222, password='password123')):
        assert refused(code) is None
        guard_program(code)


class ProbeVM:
    closed = False
    name = 'actor-1'

    def __init__(self, returncode=0, stdout=b'SSH_LOGIN_OK\n'):
        self.calls = []

        def call(*args, **kwargs):
            self.calls.append((args, kwargs))
            return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=b'')
        self.factory = SimpleNamespace(guard=lambda: self.calls.append('guard'), docker=SimpleNamespace(call=call))


@pytest.fixture
def probes(monkeypatch):
    from rsi_share_v33 import services
    original = []
    monkeypatch.setattr(services, 'probe', lambda vm, code, timeout: (original.append(code), 'shared')[1])
    monkeypatch.setattr(services, 'SERVICE_PROMPT', 'BASE')
    qemu.install()
    qemu.install()
    return services, original


def test_install_extends_the_shared_probe_and_prompt_once(probes):
    services, original = probes
    assert services.SERVICE_PROMPT == 'BASE'+qemu.PROBE_PROMPT
    assert services.probe.qemu_probes is True
    assert services.probe(ProbeVM(), 'echo hi', 5) == 'shared' and original == ['echo hi']
    assert '"op":"telnet"' in qemu.PROBE_PROMPT and '"op":"ssh"' in qemu.PROBE_PROMPT


def test_a_terminal_probe_runs_in_the_actor_container_through_the_harness(probes):
    services, original = probes
    vm = ProbeVM()
    trace = services.probe(vm, probe_code(op='ssh', port=2222, password='password123'), 5)
    assert trace.exit_code == 0 and 'SSH_LOGIN_OK' in trace.stdout and not original
    assert vm.calls[0] == 'guard'
    args, kwargs = vm.calls[1]
    assert args[:4] == ('exec', '--workdir', '/', 'actor-1') and 'expect' in args and kwargs['timeout'] == qemu.PROBE_BOUND_SECONDS+20
    bad = services.probe(ProbeVM(), probe_code(op='telnet', port=-1), 5)
    assert bad.exit_code == 126 and 'Invalid service probe' in bad.stdout
    gone = ProbeVM()
    gone.closed = True
    closed = services.probe(gone, probe_code(op='telnet', port=6665), 5)
    assert closed.exit_code == 125 and closed.infra_fail and gone.calls == []
    failed = services.probe(ProbeVM(returncode=4, stdout=b'SSH_LOGIN_FAILED: connection ended\n'), probe_code(op='ssh', port=2222, password='x'), 5)
    assert failed.exit_code == 4 and 'SSH_LOGIN_FAILED' in failed.stdout


def test_the_verifier_prompt_gets_the_terminal_probes_at_call_time(probes):
    from rsi_share_v33 import framework_patch
    text = framework_patch.tool_system('Verify. You can read files but cannot reach the Actor\'s service or any external endpoint.',
                                       'agentic_verifier')
    assert '"op":"ssh"' in text and 'BASE' in text


# ---- what this machine forces: the pressure lines ---------------------------------------------------

def frame(available=5*1024**3, containers=(), oom=0, pressure=1, psi=0.):
    return dict(monotonic=time.monotonic(), host=dict(valid=True, pressure_level=pressure, page_size=16384,
                pages=dict(Swapins=0, Swapouts=0)), guest=dict(valid=True, meminfo_kB=dict(MemAvailable=available//1024),
                memory_psi=dict(full=dict(avg10=psi)), vmstat=dict(oom_kill=oom), containers=list(containers)))


def container(name='rsi-codex-cross-skill1-target-1', limit=p.CONTAINER_MEMORY_BYTES, peak=2*1024**3, ooms=0):
    return {'id': name, 'name': name, 'memory.max': limit, 'memory.peak': peak, 'memory.events': dict(oom=ooms, oom_kill=ooms)}


def test_an_oom_inside_a_task_container_at_its_own_limit_is_that_positions_event():
    policy = qemu.Policy()
    assert policy.update(frame(containers=[container()]))['mode'] == 'ok'
    raw = frame(containers=[container(peak=p.CONTAINER_MEMORY_BYTES, ooms=1)], oom=1)
    state = policy.update(raw)
    assert state['mode'] == 'ok' and raw['task_cgroup_oom']['local_only'] is True
    assert raw['guest']['containers'][0]['memory.max'] == p.CONTAINER_MEMORY_BYTES  # the record keeps the real values


def test_an_oom_in_a_verifier_snapshot_at_its_2_gib_limit_is_local_too():
    policy = qemu.Policy()
    clone = dict(limit=p.FRAMEWORK_MEMORY_BYTES, name='rsi-codex-cross-skill1-verifier-2')
    policy.update(frame(containers=[container(**clone)]))
    state = policy.update(frame(containers=[container(peak=p.FRAMEWORK_MEMORY_BYTES, ooms=1, **clone)], oom=1))
    assert state['mode'] == 'ok'


@pytest.mark.parametrize('case', ['below_limit', 'foreign', 'vm_oom', 'low_memory'])
def test_every_other_oom_still_stops_the_run(case):
    policy = qemu.Policy()
    policy.update(frame(containers=[container()]))
    if case == 'below_limit':  # killed without reaching its own limit: not explained by it
        next_frame = frame(containers=[container(peak=3*1024**3, ooms=1)], oom=1)
    elif case == 'foreign':
        next_frame = frame(containers=[container(name='other-container', peak=p.CONTAINER_MEMORY_BYTES, ooms=1)], oom=1)
    elif case == 'vm_oom':  # a kill no container explains
        next_frame = frame(containers=[container()], oom=1)
    else:  # explained, but the VM is not healthy
        next_frame = frame(available=int(1.2*1024**3), containers=[container(peak=p.CONTAINER_MEMORY_BYTES, ooms=1)], oom=1)
    assert policy.update(next_frame)['mode'] == 'hard'


@pytest.mark.parametrize('available,mode,reason', [(int(1.4*1024**3), 'pause', 'guest_available_below_1.5GiB'),
                                                   (int(.9*1024**3), 'hard', 'guest_available_below_1GiB')])
def test_the_pressure_lines_are_unchanged(available, mode, reason):
    policy = qemu.Policy()
    policy.update(frame())
    state = policy.update(frame(available=available))
    assert state['mode'] == mode and reason in state['reason']


def test_the_monitor_uses_this_policy(tmp_path):
    assert isinstance(qemu.Monitor(tmp_path, 'run', sampler=lambda: frame()).policy, qemu.Policy)


# ---- native-score controls -----------------------------------------------------------------------------

class ControlDocker:
    def __init__(self, script):
        self.script, self.calls = script, []

    def call(self, *args, timeout=180, check=True, data=None):
        self.calls.append(args)
        tool = next((a for a in args if a in ('qemu-system-x86_64', 'expect')), None)
        code = args[-1] if tool == 'expect' else ''
        kind = 'qemu' if tool == 'qemu-system-x86_64' else ('ssh' if 'spawn ssh' in code else ('setup' if 'step {' in code else 'login'))
        rc, out = self.script.get(kind, (0, {'ssh': 'SSH_LOGIN_OK\n'}.get(kind, 'done')))
        return SimpleNamespace(returncode=rc, stdout=out.encode(), stderr=b'failed' if rc else b'')


class ControlRuntime:
    def __init__(self, root, scripts=None):
        self.root, self.scripts, self.made, self.closed = Path(root), scripts or {}, [], []
        self.lock = threading.Lock()

    def guard(self):
        pass

    def factory(self, position_, task=None):
        runtime = self
        name = position_.replace('control-', '')

        class Factory:
            docker = ControlDocker(runtime.scripts.get(name, {}))

            def create(self, image, role):
                runtime.made.append((position_, task, image, role))
                return SimpleNamespace(name='rsi-codex-cross-source3-preflight-'+name)

            def close(self):
                runtime.closed.append(position_)
        return Factory()


def pressure_samples(root, *, available=3*1024**3, peak=2*1024**3):
    rows = [dict(state=dict(epoch=time.time()+60), frame=dict(guest=dict(meminfo_kB=dict(MemAvailable=available//1024), containers=[
        {'name': 'rsi-codex-cross-source3-preflight-source', 'memory.peak': peak},
        {'name': 'rsi-codex-cross-source3-preflight-target', 'memory.peak': peak}]))),
        dict(state=dict(epoch=1.), frame=dict(guest=dict(meminfo_kB=dict(MemAvailable=1), containers=[])))]
    Path(root).mkdir(parents=True, exist_ok=True)
    (Path(root)/'PRESSURE_EVENTS.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))


def grader(reward=1, seen=None):
    def grade(vm, root, lock, task):
        assert Path(lock).exists() and p.read(lock)['control'] is True and p.read(lock)['scores_read'] is False
        if seen is not None:
            seen.append(task['task'])
        return dict(rewards=dict(reward=reward))
    return grade


def test_controls_pass_two_at_once_and_record_what_they_measured(tmp_path):
    rt = ControlRuntime(tmp_path)
    pressure_samples(tmp_path)
    seen = []
    value = controls.run(rt, grader=grader(seen=seen))
    assert value['passed'] is True and all(value['checks'].values()) and value['model_calls'] == 0
    assert sorted(seen) == sorted([p.SOURCE_TASK, p.TASK])
    assert {m[1:3] for m in rt.made} == {(p.SOURCE_TASK, p.SOURCE_IMAGE), (p.TASK, p.TASK_IMAGE)} and sorted(rt.closed) == ['control-source', 'control-target']
    saved = p.read(tmp_path/'CONTROLS.json')
    assert saved['source']['reward'] == 1 and saved['target']['reward'] == 1 and saved['target']['ssh_exit'] == 0
    assert saved['memory']['vm_available_lowest_bytes'] == 3*1024**3  # the sample from before this control is left out
    assert set(saved['memory']['container_peak_bytes'].values()) == {2*1024**3}


@pytest.mark.parametrize('scripts,reward,failed', [
    (dict(source=dict(qemu=(1, ''))), 1, 'source_login_within_limit'),
    (dict(target=dict(setup=(7, 'CONTROL_STEP_FAILED'))), 1, 'target_ssh_within_limit'),
    (dict(target=dict(ssh=(4, 'SSH_LOGIN_FAILED: connection ended'))), 1, 'target_ssh_within_limit'),
    (dict(source=dict(login=(3, 'CONTROL_NO_LOGIN'))), 1, 'source_login_within_limit'),
    ({}, 0, 'target_native_reward_1')])
def test_a_failed_control_stops_before_any_model_request(tmp_path, scripts, reward, failed):
    rt = ControlRuntime(tmp_path, scripts)
    pressure_samples(tmp_path)
    with pytest.raises(RuntimeError, match='no model request'):
        controls.run(rt, grader=grader(reward))
    saved = p.read(tmp_path/'CONTROLS.json')
    assert saved['passed'] is False and saved['checks'][failed] is False and sorted(rt.closed) == ['control-source', 'control-target']


def test_a_control_that_never_reached_its_state_is_not_graded(tmp_path):
    rt = ControlRuntime(tmp_path, dict(target=dict(ssh=(4, 'SSH_LOGIN_FAILED'))))
    pressure_samples(tmp_path)
    seen = []
    with pytest.raises(RuntimeError):
        controls.run(rt, grader=grader(seen=seen))
    assert seen == [p.SOURCE_TASK] and p.read(tmp_path/'CONTROLS.json')['target']['reward'] is None


@pytest.mark.parametrize('samples,failed', [(dict(peak=3*1024**3), 'memory_within_limit'),
                                            (dict(available=1024**3), 'vm_available_above_limit')])
def test_controls_stop_when_two_at_once_do_not_fit(tmp_path, samples, failed):
    rt = ControlRuntime(tmp_path)
    pressure_samples(tmp_path, **samples)
    with pytest.raises(RuntimeError, match='no model request'):
        controls.run(rt, grader=grader())
    assert p.read(tmp_path/'CONTROLS.json')['checks'][failed] is False


def test_controls_fail_without_memory_evidence(tmp_path):
    rt = ControlRuntime(tmp_path)
    (tmp_path/'PRESSURE_EVENTS.jsonl').write_text('')
    with pytest.raises(RuntimeError, match='no model request'):
        controls.run(rt, grader=grader())
    checks = p.read(tmp_path/'CONTROLS.json')['checks']
    assert checks['memory_within_limit'] is False and checks['vm_available_above_limit'] is False


def test_control_time_limits_are_enforced():
    row = dict(reached=True, seconds=p.CONTROL_LOGIN_MAX_SECONDS+1, reward=1)
    other = dict(reached=True, seconds=p.CONTROL_SSH_MAX_SECONDS+1, reward=1)
    used = dict(vm_available_lowest_bytes=3*1024**3, container_peak_bytes=dict(a=1))
    checks = controls.judge(row, other, used)
    assert checks['source_login_within_limit'] is False and checks['target_ssh_within_limit'] is False
    assert checks['source_native_reward_1'] and checks['target_native_reward_1']


def test_control_scripts_are_fixed_and_reach_the_public_target_state():
    setup = controls.ssh_setup_script(660)
    assert 'set timeout 660' in setup and 'spawn telnet 127.0.0.1 6665' in setup and 'send "root\\r"' in setup
    assert f'echo root:{p.CONTROL_PASSWORD} | chpasswd' in setup and 'PermitRootLogin yes' in setup and 'CONTROL_SETUP_DONE' in setup
    # Alpine's shell sends a terminal query right after the prompt (codex-cross-source1 waited 660 s for "# " at the very end)
    assert '-re {~# } {}' in setup and '# $' not in setup
    # the terminal echo of a command must not read as its result: $? stays unexpanded in the echo
    assert 'CONTROL_STEP_\\$?' in setup and 'CONTROL_STEP_([0-9]+)' in setup
    assert 'hostfwd=tcp:127.0.0.1:2222-:22' in ' '.join(controls.TARGET_QEMU) and '-daemonize' in controls.SOURCE_QEMU
    assert 'telnet:127.0.0.1:6665,server,nowait' in controls.SOURCE_QEMU
    assert p.CONTROL_PASSWORD in p.task(p.TASK)['instruction']
    assert all(word not in Path(skill.__file__).read_text() for word in ('chpasswd', 'hostfwd'))


def test_control_records_stay_out_of_what_the_writer_reads(tmp_path, monkeypatch):
    source_fixture(tmp_path, monkeypatch)
    rt = ControlRuntime(tmp_path)
    pressure_samples(tmp_path)
    controls.run(rt, grader=grader())
    assert 'chpasswd' not in json.dumps(skillbuild.evidence())
    assert skillbuild.source_roots() == [tmp_path/'positions'/r['id'] for r in p.source_positions()]


def test_a_control_script_cannot_outlast_its_docker_call(tmp_path):
    rt = ControlRuntime(tmp_path)
    factories = []
    original = rt.factory

    def tracked_factory(position_, task=None):
        made = original(position_, task)
        factories.append(made)
        return made
    rt.factory = tracked_factory
    pressure_samples(tmp_path)
    controls.run(rt, grader=grader())
    scripts = [c for f in factories for c in f.docker.calls if c[0] == 'exec' and 'timeout' in c and c[c.index('timeout')+2].endswith('s')]
    assert scripts and all(c[c.index('timeout')+2] in (f'{p.CONTROL_LOGIN_MAX_SECONDS+60}s', f'{p.CONTROL_SSH_MAX_SECONDS+60}s', f'{qemu.PROBE_BOUND_SECONDS}s') for c in scripts)


# ---- the real class chain, with only the Docker CLI replaced ----------------------------------------------

def real_runtime(tmp_path):
    return own_runtime.Runtime(tmp_path, 'codex-cross-skill1', limits=p.LIMITS, deadline=time.time()+3600,
                               clients=(None, None), pressure_guard=lambda: None)


def test_the_real_factory_chain_creates_a_task_container_with_its_memory_and_the_library(tmp_path, task_docker):
    rt = real_runtime(tmp_path)
    docker = task_docker()
    try:
        factory = rt.factory('p1-N', task=p.TASK, docker=docker)
        vm = factory.create(p.TASK_IMAGE, role='target')
        run = next(c for c in docker.calls if c[0] == 'run')
        assert run[run.index('--memory')+1] == str(4*1024**3) and p.TASK_IMAGE in run
        assert [c[0] for c in docker.calls[:4]] == ['run', 'cp', 'exec', 'inspect']
        assert factory.task == p.TASK and vm.make_verifier_executor is not None
        snapshot = rt.resources.snapshot()
        assert snapshot['vm_memory_gib'] == 8 and snapshot['container_limit_mb'] == 4096 and len(snapshot['leases']) == 1
        vm.close()
        assert rt.resources.snapshot()['leases'] == []
    finally:
        rt.close()


def test_the_runtime_gives_every_factory_the_task_docker_and_installs_the_probes(tmp_path, monkeypatch):
    from rsi_share_v33 import services
    monkeypatch.setattr(services, 'probe', services.probe)
    monkeypatch.setattr(services, 'SERVICE_PROMPT', services.SERVICE_PROMPT)
    rt = real_runtime(tmp_path)
    try:
        assert isinstance(rt.factory('technical-file-native').docker, qemu.TaskDocker)
        assert services.probe.qemu_probes is True and '"op":"telnet"' in services.SERVICE_PROMPT
    finally:
        rt.close()


def test_stage_one_window_runs_with_its_own_identity_and_limits(monkeypatch, tmp_path):
    auth, calls, constructed, _ = owner_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(p, 'BUILD_OUTPUT', tmp_path/'build')
    monkeypatch.setattr(p, 'BUILD_ADMISSION_ROOT', tmp_path/'build-admission')
    (tmp_path/'approved.json').write_text(json.dumps(dict(approved(), run_ids=[p.BUILD_RUN_ID, p.RUN_ID])))
    ids = [r['id'] for r in p.source_positions()]
    seen = []

    def body(rt, deadline, status):
        seen.append(rt.root)
        return dict(passed=True, sources=dict(completed=ids, interrupted_known=[], interrupted_unknown=[]))
    monkeypatch.setattr(skillbuild, 'body', body)
    assert skillbuild.main(auth) == 0
    assert seen == [tmp_path/'build'] and p.read(tmp_path/'build/STATUS.json')['stage'] == 'completed'
    start = p.read(tmp_path/'build/WORK_START.json')
    assert start['limits'] == p.BUILD_LIMITS and start['deadline']-start['epoch'] == pytest.approx(p.BUILD_WORK_SECONDS)
    assert [c for c in calls if c[1] == 'start'][0][-2:] == ('--memory', '8') and any(c[1] == 'stop' for c in calls)


def test_the_control_prompt_match_works_on_what_alpine_really_sends():
    import re
    seen = p.read(p.BASE/'codex-cross-source1/CONTROLS.json')['target']['script_tail']
    assert not re.search(r'# $', seen.rstrip('\n')) and re.search(r'~# ', seen)


def test_the_dead_apt_source_is_what_stopped_the_grader():
    log = (p.BASE/'codex-cross-source1/controls/source/grading/native/verifier/test-stdout.txt').read_text()
    assert 'debian-security' in log and '404' in log and 'curl: command not found' in log


def test_the_gate_sends_a_generation_ended_at_the_cap_again_with_the_same_tool_choice(monkeypatch):
    sent = []
    replies = iter(['max_tokens', 'max_tokens', 'end_turn', 'tool_use'])

    def generate(self, **kw):
        sent.append(self.n)
        return SimpleNamespace(message=dict(stop_reason=next(replies)))
    monkeypatch.setattr(technical.NativeGenerate, 'generate', generate)
    gate = technical.GateClient(SimpleNamespace(cfg=None))
    assert gate.generate(tools=[dict(name='program')]).message['stop_reason'] == 'end_turn'
    assert sent == [1, 1, 1]  # self.n stays, so the first turn's tool_choice none goes out each time
    assert gate.generate(tools=[dict(name='program')]).message['stop_reason'] == 'tool_use' and sent[-1] == 2


def test_the_gate_stops_after_three_generations_ended_at_the_cap(monkeypatch):
    sent = []

    def generate(self, **kw):
        sent.append(self.n)
        return SimpleNamespace(message=dict(stop_reason='max_tokens'))
    monkeypatch.setattr(technical.NativeGenerate, 'generate', generate)
    result = technical.GateClient(SimpleNamespace(cfg=None)).generate(tools=[dict(name='program')])
    assert result.message['stop_reason'] == 'max_tokens' and len(sent) == 1+p.CAP_RESAMPLES


def closed_cap_stream():
    """The form codex-cross-source2 saw: a text block the provider closes itself, then stop_reason max_tokens."""
    ev = [dict(type='message_start', message=dict(id='msg_TEST', model='claude-haiku-5-5', type='message', role='assistant', content=[],
                                                  usage=dict(input_tokens=32782))),
          dict(type='content_block_start', index=0, content_block=dict(type='text', text='')),
          dict(type='content_block_delta', index=0, delta=dict(type='text_delta', text='A very long answer')),
          dict(type='content_block_stop', index=0),
          dict(type='message_delta', delta=dict(stop_reason='max_tokens'),
               usage=dict(input_tokens=32782, output_tokens=p.VERIFIER_OUTPUT_CAP, cache_read_input_tokens=0, cache_creation_input_tokens=0)),
          dict(type='message_stop')]
    return ''.join('data: '+json.dumps(e)+'\n\n' for e in ev).encode()


def test_a_verifier_reply_ended_at_the_cap_with_its_block_closed_is_cut_off_too(tmp_path, cap_client):
    client = cap_client([closed_cap_stream(), tool_stream(dict(lang='verifier-report', code='VERDICT: PASS'))])
    result = client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert result.message['stop_reason'] == 'tool_use' and len(client.opener.bodies) == 2
    assert ledger_rows(tmp_path) == [('known', 32782+p.VERIFIER_OUTPUT_CAP), ('known', 32782+500)]
    rows = jsonl(tmp_path/'CAP_TRUNCATIONS.jsonl')
    assert rows[0]['kind'] == 'cap_truncation' and rows[0]['block'] == 'closed' and rows[-1]['kind'] == 'cap_truncation_resampled'


def test_three_closed_replies_at_the_cap_end_only_the_position(tmp_path, cap_client):
    client = cap_client([closed_cap_stream()]*3)
    with pytest.raises(verifier_cap.CapTruncation) as err:
        client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert len(err.value.attempts) == 3 and verifier_cap.cause(RuntimeError('wrapped').with_traceback(None)) is None
    assert verifier_cap.cause(err.value) is err.value


def test_a_normal_reply_is_never_resent(tmp_path, cap_client):
    client = cap_client([tool_stream(dict(lang='bash', code='true'))])
    client.generate(messages=[dict(role='user', content='Synthetic verifier turn')], max_output_tokens=p.VERIFIER_OUTPUT_CAP)
    assert len(client.opener.bodies) == 1 and not (tmp_path/'CAP_TRUNCATIONS.jsonl').exists()


def test_what_stopped_the_second_run_is_the_form_this_covers():
    run = p.BASE/'codex-cross-source2'
    rows = p.read(run/'technical/transport/requests/c4897ab3f8874e948c1272a9b438dca3/OUTCOME.json')
    assert rows['stop_reason'] == 'max_tokens' and rows['usage']['output_tokens'] == p.VERIFIER_OUTPUT_CAP
    assert 'tool_use turn' in p.read(run/'FAILURE.json')['detail']
    assert p.read(run/'CONTROLS.json')['passed'] is True


# ---- continuing the round after the host stop -------------------------------------------------------------

def test_this_run_starts_only_the_positions_that_never_started():
    rows = p.remaining_positions()
    assert [r['id'] for r in rows] == [f'p{i}-{a}' for i in (6, 7, 8) for a in (('N', 'S') if i % 2 else ('S', 'N'))]
    v3 = p.read(p.ROOT/'codex_cross_skill_v3_20261105/PLAN.json')['positions']
    assert [r for r in v3 if r['pair'] >= 6] == rows  # same order, same seeds
    done = {d.name for d in (p.STOPPED_OUTPUT/'positions').iterdir() if (d/'START.json').exists()}
    assert done == {f'p{i}-{a}' for i in (1, 2, 3, 4) for a in 'NS'} and not done & {r['id'] for r in rows}
    assert p.read(p.STOPPED_OUTPUT/'FAILURE.json')['detail'] == 'Pressure hard stop: sustained_swap_IO_above_32MiBps'
    assert p.read(p.STOPPED_OUTPUT/'CLEANUP.json')['passed'] is True
    second = {d.name for d in (p.SECOND_STOPPED_OUTPUT/'positions').iterdir() if (d/'START.json').exists()}
    assert second == {'p5-N', 'p5-S'} and not second & {r['id'] for r in rows} and not second & done
    assert p.read(p.SECOND_STOPPED_OUTPUT/'FAILURE.json')['detail'] == 'Pressure hard stop: new_guest_OOM,new_container_OOM'
    assert p.read(p.SECOND_STOPPED_OUTPUT/'CLEANUP.json')['passed'] is True
    assert p.STOPPED_RUNS == ((p.STOPPED_RUN_ID, (1, 2, 3, 4)), (p.SECOND_STOPPED_RUN_ID, (5,)))
    covered = {i for _, pairs in p.STOPPED_RUNS for i in pairs} | {r['pair'] for r in rows}
    assert covered == set(range(1, p.PAIRS+1))


def test_the_skill_is_the_passed_unchanged_one_and_limits_are_what_is_left():
    peer = campaign.materials()
    assert peer['build_run_id'] == p.BUILD_RUN_ID and peer['human_edits'] == 0
    assert peer['skill_sha256'] == p.read(p.BUILD_OUTPUT/'SKILL_RESULT.json')['skill_sha256']
    v3 = p.read(p.ROOT/'codex_cross_skill_v3_20261105/PLAN.json')['limits']['main']
    # what codex-cross-skill1 (290 / 4,429,499 / $0.3670) and codex-cross-skill2 (41 / 347,949 / $0.0195) used
    assert p.LIMITS['budget_usd'] <= v3['budget_usd']-.3865 and p.LIMITS['max_requests'] <= v3['max_requests']-331
    assert p.LIMITS['max_tokens'] <= v3['max_tokens']-4_777_448


def swap_frame(monotonic, swapped, available=5*1024**3):
    f = frame(available=available)
    f['monotonic'] = monotonic
    f['host']['pages'] = dict(Swapins=0, Swapouts=swapped)
    return f


def run_rates(policy, rates):
    """Feeds frames 5 s apart whose swap-out rate is each given MiB/s; returns the states."""
    pages, states, now = 0, [], 1000.
    states.append(policy.update(swap_frame(now, 0)))
    for rate in rates:
        now += 5
        pages += int(rate*5*1048576/16384)
        states.append(policy.update(swap_frame(now, pages)))
    return states[1:]


def test_a_short_swap_burst_no_longer_stops_the_run():
    states = run_rates(qemu.Policy(), [120, 408, 40, 81, 155, 58, 2, 1])  # what stopped codex-cross-skill1, and its tail
    assert all(s['mode'] != 'hard' for s in states) and states[-1]['mode'] == 'ok'
    assert max(s['swap_streak'] for s in states) == 6


def test_a_swap_burst_of_a_full_minute_still_stops_the_run():
    states = run_rates(qemu.Policy(), [100]*p.SWAP_HARD_SAMPLES)
    assert [s['mode'] for s in states].index('hard') == p.SWAP_HARD_SAMPLES-1
    assert states[-1]['reason'] == 'sustained_swap_IO_above_32MiBps_60s'


def test_the_unchanged_parent_policy_would_have_stopped_on_that_burst():
    from opus_resource_recovery_20261103.admission import PressurePolicy
    states = run_rates(PressurePolicy(), [120, 408, 40])
    assert states[-1]['mode'] == 'hard' and 'sustained_swap_IO_above_32MiBps' in states[-1]['reason']


def test_swap_above_8_for_two_minutes_still_stops_the_run(monkeypatch):
    import opus_resource_recovery_20261103.admission as recovery
    clock = [1_000_000.]
    monkeypatch.setattr(recovery.time, 'time', lambda: clock[0])
    policy = qemu.Policy()
    policy.update(swap_frame(1000., 0))
    pages, state, now = 0, None, 1000.
    for _ in range(30):
        now += 5
        clock[0] += 5
        pages += int(10*5*1048576/16384)
        state = policy.update(swap_frame(now, pages))
    assert state['mode'] == 'hard' and state['reason'] == 'sustained_admission_swap_pause_120s'


def test_gate_counts_the_cut_pair_as_accounted_and_out_of_the_comparison():
    rows = rows_with(ran=6)
    for r in rows:
        r['interrupted_host'] = r['pair'] == 4
        if r['pair'] == 4:
            r.update(reward=None, first_submission_seconds=None, submitted=False)
    gate = analyze.decision(rows, **KW)
    assert gate['checks']['all_sixteen_accounted'] and gate['checks']['complete_pairs'] == 7 and gate['passed'] is True
    assert gate['descriptive']['pairs_left_out'] == [4] and gate['descriptive']['host_stopped'] == dict(N=1, S=1)
    assert gate['success'] == dict(N=7, S=7) and gate['checks']['S_ran_skill_min'] == 4
    rows[0]['reward'] = None  # any other position without a score is not accounted
    assert analyze.decision(rows, **KW)['checks']['all_sixteen_accounted'] is False


def cut_pairs(rows):
    for r in rows:
        r['interrupted_host'] = r['pair'] in p.HOST_STOPPED_PAIRS
        if r['interrupted_host']:
            r.update(reward=None, first_submission_seconds=None, submitted=False)
    return rows


def test_two_cut_pairs_leave_the_six_the_gate_asks_for_and_one_more_fails_it():
    gate = analyze.decision(cut_pairs(rows_with(ran=6)), **KW)
    assert p.HOST_STOPPED_PAIRS == (4, 5) and gate['passed'] is True
    assert gate['checks']['complete_pairs'] == 6 and gate['descriptive']['pairs_left_out'] == [4, 5]
    assert gate['descriptive']['host_stopped'] == dict(N=2, S=2) and gate['success'] == dict(N=6, S=6)
    rows = cut_pairs(rows_with(ran=6))
    row = next(r for r in rows if r['pair'] == 7 and r['arm'] == 'N')
    row.update(interrupted_unknown=True, unknown_request_id='u7', reward=None, tokens=None, first_submission_seconds=None)
    gate = analyze.decision(rows, **KW)
    assert gate['checks']['complete_pairs'] == 5 and gate['checks']['complete_pairs_min_met'] is False and gate['passed'] is False


def test_a_host_stopped_position_row_has_no_first_submission_time(monkeypatch, tmp_path):
    monkeypatch.setattr(analyze, 'position_cost', lambda calls: {})
    root = tmp_path/'positions/p4-N'
    claim(root/'START.json', dict(epoch=1000.))
    claim(root/'PUBLIC_LOCK.json', dict(active_seconds=400., scores_read=False))
    row = analyze.position_row(next(r for r in p.positions() if r['id'] == 'p4-N'), [], (), tmp_path)
    assert row['interrupted_host'] and row['first_submission_seconds'] is None and row['reward'] is None


# ---- continuing the round after the verifier's own out-of-memory kill ------------------------------------------

def replay(run, monkeypatch):
    """Every sample of a stopped run, read again by this policy on that run's own clock; returns state and frame by time."""
    import opus_resource_recovery_20261103.admission as recovery
    clock = [0.]
    monkeypatch.setattr(recovery.time, 'time', lambda: clock[0])
    policy, out = qemu.Policy(), []
    for line in (p.BASE/run/'PRESSURE_EVENTS.jsonl').read_text().splitlines():
        row = json.loads(line)
        clock[0] = row['state']['epoch']
        row['frame'].pop('task_cgroup_oom', None)
        state = policy.update(row['frame'])
        out.append((row['state']['utc'][11:19], state, row['frame'], row['state']))
    return out


def test_the_samples_of_the_run_that_stopped_no_longer_stop_a_run(monkeypatch):
    rows = replay(p.SECOND_STOPPED_RUN_ID, monkeypatch)
    # the record itself: hard from this sample on, under the old reading
    assert [r[3]['mode'] for r in rows if r[0] == '23:22:56'] == ['hard']
    assert rows[-1][3]['reason'] == 'new_guest_OOM,new_container_OOM'
    assert all(r[1]['mode'] != 'hard' for r in rows)
    killed = next(r for r in rows if r[0] == '23:22:56')
    assert killed[2]['task_cgroup_oom']['local_only'] is True and killed[2]['task_cgroup_oom']['guest_kill_delta'] == 1
    assert killed[2]['guest']['meminfo_kB']['MemAvailable']*1024 < 1.5*1024**3  # the record keeps the real figure


def test_the_first_stopped_run_and_stage_1_replay_without_a_hard_stop(monkeypatch):
    for run in (p.STOPPED_RUN_ID, p.BUILD_RUN_ID):
        rows = replay(run, monkeypatch)
        assert len(rows) > 400 and all(r[1]['mode'] != 'hard' for r in rows)


def held_container(name='rsi-codex-cross-skill3-verifier-2', anon=2*1024**2, shmem=2008*1024**2, peak=p.FRAMEWORK_MEMORY_BYTES, ooms=1):
    row = container(name=name, limit=p.FRAMEWORK_MEMORY_BYTES, peak=peak, ooms=ooms)
    row['memory.stat'] = dict(anon=anon, shmem=shmem, file=shmem)
    return row


def test_a_verifier_that_fills_its_own_limit_with_tmpfs_is_that_positions_event():
    policy = qemu.Policy()
    policy.update(frame(available=int(1.9*1024**3), containers=[held_container(shmem=1000*1024**2, peak=1100*1024**2, ooms=0)]))
    raw = frame(available=int(1.06*1024**3), containers=[held_container()], oom=1)
    state = policy.update(raw)
    assert state['mode'] == 'ok' and raw['task_cgroup_oom']['local_only'] is True
    assert raw['guest']['meminfo_kB']['MemAvailable'] == int(1.06*1024**3)//1024  # the record keeps the real figure
    assert raw['guest']['containers'][0]['name'] == 'rsi-codex-cross-skill3-verifier-2'


def test_the_same_kill_stopped_the_run_under_the_old_reading():
    from opus_resource_recovery_20261103.admission import PressurePolicy
    policy = PressurePolicy()
    rename = lambda row: dict(row, name='rsi-opus-'+row['name'])
    policy.update(frame(available=int(1.9*1024**3), containers=[rename(held_container(shmem=1000*1024**2, peak=1100*1024**2, ooms=0))]))
    state = policy.update(frame(available=int(1.06*1024**3), containers=[rename(held_container())], oom=1))
    assert state['mode'] == 'hard' and state['reason'] == 'new_guest_OOM,new_container_OOM'


def test_a_verifier_at_its_limit_with_big_qemus_beside_it_stays_above_the_line():
    # 830 MiB real, as when both targets hold 2.3 GiB of programs: the old 1 GiB line would stop here
    policy = qemu.Policy()
    policy.update(frame())
    state = policy.update(frame(available=830*1024**2, containers=[held_container(ooms=0)]))
    assert state['mode'] == 'ok'


def test_the_real_figure_below_the_floor_still_stops_the_run():
    policy = qemu.Policy()
    policy.update(frame())
    state = policy.update(frame(available=500*1024**2, containers=[held_container(ooms=0)]))
    assert state['mode'] == 'hard' and state['reason'] == 'guest_available_below_512MiB'
    assert policy.update(frame())['mode'] == 'hard'  # and it stays


def test_only_what_a_verifier_holds_is_added_back():
    target = container(name='rsi-codex-cross-skill3-target-1')
    target['memory.stat'] = dict(anon=2300*1024**2, shmem=0)
    foreign = container(name='other-verifier-1', limit=p.FRAMEWORK_MEMORY_BYTES)
    foreign['memory.stat'] = dict(anon=2000*1024**2, shmem=0)
    cache_only = held_container(anon=0, shmem=0, ooms=0)
    for row in (target, foreign, cache_only):
        view = qemu.local_view(frame(available=900*1024**2, containers=[row]))
        assert view['guest']['meminfo_kB']['MemAvailable']*1024 == 900*1024**2
    for row in (target, foreign):  # so the unchanged 1 GiB line still reads them as before
        policy = qemu.Policy()
        policy.update(frame())
        state = policy.update(frame(available=900*1024**2, containers=[row]))
        assert state['mode'] == 'hard' and state['reason'] == 'guest_available_below_1GiB'
    no_stat = container(name='rsi-codex-cross-skill3-verifier-3', limit=p.FRAMEWORK_MEMORY_BYTES)
    assert qemu.verifier_held(no_stat) == 0
    assert qemu.verifier_held(held_container(anon=3, shmem=4)) == 7
    both = frame(available=900*1024**2, containers=[held_container(anon=100*1024**2, shmem=0, ooms=0),
                                                    held_container(name='rsi-codex-cross-skill3-verifier-9', anon=0, shmem=200*1024**2, ooms=0)])
    assert qemu.local_view(both)['guest']['meminfo_kB']['MemAvailable']*1024 == 1200*1024**2


def test_a_kill_outside_the_limit_or_unexplained_still_stops_with_a_verifier_present():
    for raw in (frame(containers=[held_container(peak=1900*1024**2)], oom=1),  # killed below its own limit
                frame(containers=[held_container(ooms=0)], oom=1),  # a VM kill no container explains
                frame(containers=[held_container()], oom=2)):  # more kills than the container explains
        policy = qemu.Policy()
        policy.update(frame())
        assert policy.update(raw)['mode'] == 'hard'


def test_an_invalid_sample_is_not_read_by_the_floor():
    policy = qemu.Policy()
    policy.update(frame())
    assert policy.update(dict(monotonic=time.monotonic(), host=dict(valid=False), guest=dict(valid=False)))['mode'] == 'pause'


def test_the_analysis_merges_the_three_runs_in_their_frozen_order(monkeypatch, tmp_path):
    seen = {}

    def part(run_id, output, rows):
        seen[run_id] = (output, [r['pair'] for r in rows])
        return dict(run_id=run_id, complete=True, cleanup=dict(passed=True, elapsed_seconds=10.), terminal=dict(locks_released=True),
                    rows=[dict(r, started=True, interrupted_host=r['pair'] in p.HOST_STOPPED_PAIRS, interrupted_known=False, interrupted_unknown=False) for r in rows])
    monkeypatch.setattr(analyze, 'run_part', part)
    monkeypatch.setattr(analyze, 'source_stage', lambda: dict(writer_tokens=1, source_tokens=2))
    monkeypatch.setattr(analyze, 'decision', lambda rows, **kw: dict(rows=[r['id'] for r in rows], **kw))
    monkeypatch.setattr(p, 'OUTPUT', tmp_path)
    claim(tmp_path/'STATUS.json', dict(stage='completed'))
    analyze.main()
    assert seen[p.STOPPED_RUN_ID] == (p.STOPPED_OUTPUT, [1, 1, 2, 2, 3, 3, 4, 4])
    assert seen[p.SECOND_STOPPED_RUN_ID] == (p.SECOND_STOPPED_OUTPUT, [5, 5])
    assert seen[p.RUN_ID] == (tmp_path, [6, 6, 7, 7, 8, 8])
    result = p.read(tmp_path/'ANALYSIS.json')
    assert result['decision']['rows'] == [r['id'] for r in p.positions()]
    assert result['decision']['run_completed'] is True and result['decision']['accounting_complete'] is True
    assert result['interrupted_host'] == ['p4-S', 'p4-N', 'p5-N', 'p5-S']
    assert [x['run_id'] for x in result['runs']['stopped']] == [p.STOPPED_RUN_ID, p.SECOND_STOPPED_RUN_ID]
    assert result['total_elapsed_seconds'] == 30.


def test_the_stopped_runs_rows_read_from_their_records_without_any_score_shown():
    # Structure only; no score of the earlier runs is compared or printed before the round ends.
    for run_id, pairs in p.STOPPED_RUNS:
        rows = [r for r in p.positions() if r['pair'] in pairs]
        part = analyze.run_part(run_id, p.BASE/run_id, rows)
        assert part['complete'] is True and part['cleanup']['passed'] is True and part['terminal']['locks_released'] is True
        assert [r['id'] for r in part['rows']] == [r['id'] for r in rows]
        for row in part['rows']:
            assert row['started'] is True and row['interrupted_unknown'] is False
            cut = row['pair'] in p.HOST_STOPPED_PAIRS
            assert row['interrupted_host'] is cut
            if cut:
                assert (p.BASE/run_id/'positions'/row['id']/'RESULT.json').exists() is False
            else:
                assert (p.BASE/run_id/'positions'/row['id']/'RESULT.json').exists() is True
