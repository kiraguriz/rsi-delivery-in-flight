"""Fixture-only task retrieval, image and environment checks."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
import json
import subprocess
import pytest
from . import budget, fetch, images, plan, records, stage0 as s


@pytest.mark.parametrize('series,status,calls', [
    ([[1,0]],'fail',1),([['failed:Error',1]],'fail',1),([[0,0]],'pass',1),
    ([[0,'failed:Error'],[0,0]],'pass',2),([s.ContainerStartError(),[1,0]],'fail',2),
    ([s.ContainerStartError(),s.ContainerStartError()],'fail',2),([[None,0]],'fail',1)])
def test_reverse(series,status,calls):
    probe=Mock(side_effect=series)
    assert s.reverse(probe)['status']==status and probe.call_count==calls


def test_reverse_unrelated_failure_is_not_retried():
    probe=Mock(side_effect=RuntimeError('image or cleanup error'))
    with pytest.raises(RuntimeError,match='image or cleanup'):
        s.reverse(probe)
    probe.assert_called_once()


def response(code=0,text=''):
    return subprocess.CompletedProcess([],code,text,'')


@pytest.mark.parametrize('codes,status,why', [([127],'not_in_image','not_in_image'),([2],'fail','version failed'),
                                               ([0,139],'fail','valgrind /bin/true'),
                                               ([0,0],'pass','valgrind /bin/true')])
def test_valgrind(codes,status,why):
    run=Mock(side_effect=[response(c) for c in codes])
    result=s.valgrind(run)
    assert result['status']==status and result['reason']==why
    assert [call.args[0] for call in run.call_args_list] == [s.VG_VERSION, s.VG_RUN][:len(codes)]


def test_missing_valgrind_allows_screening(monkeypatch):
    monkeypatch.setattr(images, 'disk', lambda: images.MIN_FREE)
    ops = SimpleNamespace(reverse=lambda _: [0, 0], clone=Mock(), run=Mock(return_value=response(127)))
    row = s.check_task(dict(task='custom-memory-heap-crash', short='cmhc'), ops)
    assert row['checks']['valgrind']['status'] == 'not_in_image' and row['status'] == 'pass'
    ops.run.assert_called_once_with(s.VG_VERSION)


@pytest.mark.parametrize('replies,status', [([response(0,'404')],'pass'),([response(28)],'fail'),
    ([response(127),response(127)],'untestable'),([response(127),response(0,'503')],'pass')])
def test_hosts(replies,status):
    names=s.hosts("see <https://one.test/v> and [http://ONE.test/](https://two.test/x) `http://one.test/q`")
    assert names==['one.test','two.test']
    probe=Mock(side_effect=replies)
    row=s.external(probe,names[:1])
    assert row['status']==status and list(row['hosts'])==names[:1]
    assert probe.call_args_list[0].args[0][-1]=='https://one.test/'


@pytest.mark.parametrize('codes,mode,status', [([0]*4,'ok','pass'),([0,0,137,0],'ok','untestable'),
    ([0]*4,'hard','fail'),([127]*4,'ok','untestable')])
def test_four_imports(codes,mode,status):
    run=Mock(side_effect=[response(c) for c in codes])
    command=s.imports('hfmi','Create a small Flask API')
    assert command==['python3','-B','-c','import flask']
    # The public statement names a 'Hugging Face transformer model'; the singular label resolves first.
    assert s.imports('hfmi','Run a Hugging Face transformer model behind a Flask API')==['python3','-B','-c','import transformers']
    row=s.parallel_probe(run,command,lambda:dict(mode=mode,valid=True),interval=.001)
    assert row['status']==status and run.call_count==4 and row['samples']


def test_disk_and_clone_timeout(monkeypatch):
    ops=SimpleNamespace(reverse=lambda n:[0,0], clone=Mock(side_effect=TimeoutError('clone')))
    monkeypatch.setattr(images,'checked',lambda *args: str(40*1024**3-1))
    row=dict(task='query-optimize',short='ppc')
    with pytest.raises(RuntimeError,match='40 GiB'):
        s.check_task(row,ops)
    ops.clone.assert_not_called()
    monkeypatch.setattr(images,'checked',lambda *args:str(40*1024**3))
    report=s.check_task(row,ops)
    assert report['status']=='fail' and report['checks']['reverse']['status']=='pass'
    assert 'TimeoutError' in report['checks']['clone']['reason']


def test_fetch_without_solution_or_foreign_blobs(monkeypatch,tmp_path):
    task='query-optimize'
    entries=[dict(path=task,type='tree',sha='a')]
    body=b'public offline fixture'
    for name in ['instruction.md','solution/no','tests/synthetic','../wrong']:
        entries.append(dict(path=f'{task}/{name}',type='blob',mode='100644',sha=fetch.blob_sha(body)))
    tree=dict(tree=entries,truncated=False)
    monkeypatch.setattr(fetch,'ROOT',tmp_path)
    get=Mock(return_value=body)
    with pytest.raises(ValueError,match='Unexpected entry'):
        fetch.fetch_task(task,tree,get)
    get.assert_not_called()
    entries.pop()
    row=fetch.fetch_task(task,tree,get)
    assert row['files']==2 and not (tmp_path/task/'solution').exists() and get.call_count==2
    assert fetch.fetch_task(task,tree,get)['reused'] and get.call_count==2
    assert all('/solution/' not in call.args[0] for call in get.call_args_list)
    with pytest.raises(ValueError,match='Forbidden'):
        fetch.fetch_task('not-a-candidate',tree,get)


def test_environment_first_visit_only_and_pull_failure(tmp_path, monkeypatch):
    row = dict(task='query-optimize', short='qopt', image='fixture', workdir='/app')
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(plan, 'STAGE0', tmp_path/'LOCK.screen.json')
    records.once(plan.STAGE0, {})
    task_dir = tmp_path/'task'
    (task_dir/'environment').mkdir(parents=True)
    dockerfile = task_dir/'environment/Dockerfile'
    dockerfile.write_text('WORKDIR /app')
    row['dockerfile_sha256'] = records.digest(dockerfile)
    row['files'] = {'environment/Dockerfile': ['100644', fetch.blob_sha(dockerfile.read_bytes())]}
    monkeypatch.setattr(plan, 'task_spec', lambda _: dict(dir=task_dir, image='fixture'))
    monkeypatch.setattr(budget, 'OUT_ROOT', tmp_path)
    monkeypatch.setattr(images, 'vm', nullcontext)
    monkeypatch.setattr(images, 'ENV', {})
    monkeypatch.setattr(images, 'host_room', lambda _:1)
    monkeypatch.setattr(images, 'disk', lambda:1)
    monkeypatch.setattr(images, 'checked', lambda *a, **k: '')
    monkeypatch.setattr(s, 'clean_containers', lambda:None)
    monkeypatch.setattr(s, 'Probes', lambda *args: SimpleNamespace(runtime=SimpleNamespace(close=lambda:None)))
    pin=Mock(side_effect=RuntimeError('pull failed'))
    monkeypatch.setattr(images, 'pin', pin)
    check=Mock(return_value=dict(task=row['task'], short='qopt', status='pass'))
    monkeypatch.setattr(s, 'check_task', check)
    path = images.directory('qopt')/'ENVIRONMENT.json'
    with pytest.raises(RuntimeError, match='pull failed'):
        s.ensure(row)
    assert not path.exists() and not check.called
    records.once(path.with_name('IMAGE.json'), dict(id='fixture'))
    pin.side_effect=None
    pin.return_value=dict(id='fixture')
    assert s.ensure(row)['status']=='pass'
    frozen=path.read_bytes()
    s.ensure(row)
    assert pin.call_count==2 and check.call_count==1 and path.read_bytes()==frozen
    assert s.snapshot(dict(tasks=[row]))['tasks'][0]['status']=='pass'


def test_cleanup_small_pinned_image_and_changed_tag(tmp_path, monkeypatch):
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(images, 'vm', nullcontext)
    call = Mock(return_value='id')
    monkeypatch.setattr(images, 'checked', call)
    row=dict(task='fixture', ref='tag', id='id', digests=['repo@digest'], bytes=12)
    records.once(images.directory('small')/'IMAGE.json', row)
    monkeypatch.setattr(images, 'inspect', lambda _:dict(row,id='changed'))
    with pytest.raises(ValueError,match='changed'):
        images.cleanup('small')
    monkeypatch.setattr(images, 'inspect', lambda _:row)
    assert images.cleanup('small')['removed'][0]['id']=='id'
    assert sum('rm' in c.args for c in call.call_args_list)==1
    images.cleanup('small')
    assert sum('rm' in c.args for c in call.call_args_list)==1


@pytest.mark.parametrize('kept_by', ['technical', 'protected_id'])
def test_cleanup_keeps_an_image_another_name_still_needs(tmp_path, monkeypatch, kept_by):
    # gitweb, 12/03: its image had the same ID as the scheduler image the technical gate pins by ID.
    from opus_live_round_v1_20261109 import protocol as live
    monkeypatch.setattr(plan, 'HERE', tmp_path)
    monkeypatch.setattr(images, 'vm', nullcontext)
    shared = live.IMAGE if kept_by == 'technical' else 'sha256:' + '1' * 64
    call = Mock(return_value=shared)
    monkeypatch.setattr(images, 'checked', call)
    row = dict(task='fixture', ref='alexgshaw/fixture:1', id=shared, digests=['alexgshaw/fixture@' + shared], bytes=12)
    records.once(images.directory('small')/'IMAGE.json', row)
    monkeypatch.setattr(images, 'inspect', lambda _: row)
    other = [dict(row, task='other', ref='alexgshaw/other:1')] if kept_by == 'protected_id' else []
    value = images.cleanup('small', other)
    assert value == dict(task='fixture', removed=[], retained_shared_ref=True)
    assert not any('rm' in c.args for c in call.call_args_list)


def test_four_containers_exist_before_first_import(monkeypatch):
    running=set()
    commands=[]
    def checked(*args, **kwargs):
        if args[1]=='run':
            assert '--memory=2g' in args and '--cpus=1' in args
            running.add(args[args.index('--name')+1])
        elif args[1]=='inspect':
            return '{"Running":true,"OOMKilled":false}'
        else:
            pytest.fail(str(args))
    def call(*args, **kwargs):
        assert args[1]=='exec' and args[2] in running and len(running)==4
        commands.append(args[-1])
        return response()
    monkeypatch.setattr(images,'checked',checked)
    monkeypatch.setattr(images,'call',call)
    monkeypatch.setattr(s,'clean_containers',lambda:running.clear())
    ops=object.__new__(s.Probes)
    ops.image='fixture'
    ops.sample=lambda:dict(mode='ok',valid=True)
    assert ops.parallel(['python3','-B','-c','import flask'])['status']=='pass'
    assert commands==['import flask']*4 and not running


def test_pinned_stage0_commands(tmp_path,monkeypatch):
    texts={'mteb':'MTEB','caffe':'Caffe','hfmi':'Flask','emv':'https://video.example/v'}
    for n,short,_ in plan.CANDIDATES:
        (tmp_path/n).mkdir()
        (tmp_path/n/'environment').mkdir()
        (tmp_path/n/'environment/Dockerfile').write_text('WORKDIR /app')
        (tmp_path/n/'instruction.md').write_text(texts.get(short,'fixture'))
    monkeypatch.setattr(plan,'task_spec',lambda n:dict(dir=tmp_path/n,image='fixture',instruction=(tmp_path/n/'instruction.md').read_text()))
    monkeypatch.setattr(fetch,'RECEIPT',tmp_path/'fetch')
    monkeypatch.setattr(images,'RECEIPT',tmp_path/'images')
    records.once(fetch.RECEIPT,dict(commit=fetch.COMMIT,tasks=[dict(task=n, tree=n, files=2) for n,_,_ in plan.CANDIDATES]))
    records.once(images.RECEIPT,dict(images=[dict(task=n,digests=['fixture']) for n,_,_ in plan.CANDIDATES]))
    entries = [dict(path=n, type='tree', sha=n) for n,_,_ in plan.CANDIDATES]
    for n,_,_ in plan.CANDIDATES:
        for rel in ('environment/Dockerfile', 'instruction.md'):
            entries.append(dict(path=n+'/'+rel, type='blob', mode='100644', sha=fetch.blob_sha((tmp_path/n/rel).read_bytes())))
    monkeypatch.setattr(fetch, 'read', lambda url: json.dumps(dict(tree=entries, truncated=False)))
    frozen=s.lock()
    assert len(frozen['tasks']) == 39 and {r['workdir'] for r in frozen['tasks']} == {'/app'}
    assert frozen['group_limits']['requests'] == 6250 and frozen['ledger_hard_caps']['haiku'] == 185
    assert frozen['model_configs'][budget.MUSE_CONFIG.name] == records.digest(budget.MUSE_CONFIG)
    assert frozen['formal_caps']['unknown_positions_max'] == 24
    (tmp_path/plan.CANDIDATES[-1][0]/'environment/Dockerfile').write_text('WORKDIR ${BAD}')
    with pytest.raises(ValueError):
        s.lock(frozen)
    assert frozen['rules']['valgrind_missing'] == 'not_in_image, not a failure'
    assert frozen['rules']['import_failed_without_kill_or_alarm'] == frozen['rules']['invalid_pressure_samples'] == 'untestable'
    assert {r['command'][-1] for r in frozen['tasks'] if 'command' in r} == {'import mteb','import caffe','import flask'}
    assert next(r for r in frozen['tasks'] if r['short']=='emv')['hosts']==['video.example'] and frozen['min_free_bytes']==40*1024**3
    assert frozen['formal_split_seeds']==plan.SEEDS and len(frozen['predictions'])==5


@pytest.mark.parametrize('mode,valid,oom,code,expected,reason', [
    ('ok', True, 0, 1, 'untestable', 'import failed without kill or alarm'),
    ('hard', False, 0, 0, 'untestable', 'pressure samples invalid'),
    ('ok', True, 1, 0, 'fail', 'task container oom_kill'),
    ('soft', True, 0, 1, 'fail', 'pressure alarm'),
    ('pause', True, 0, 0, 'fail', 'pressure alarm'),
])
def test_import_evidence_through_task(monkeypatch, mode, valid, oom, code, expected, reason):
    monkeypatch.setattr(images, 'disk', lambda: images.MIN_FREE)
    probes = object.__new__(s.Probes)
    name = s.STAGE_PREFIX + 'fixture'
    frame = dict(guest=dict(containers=[dict(name=name, **{'memory.events': dict(oom_kill=oom)})]))
    probes.monitor = SimpleNamespace(sampler=lambda: frame, policy=SimpleNamespace(
        update=lambda _: dict(mode=mode, valid=valid)))
    sample = probes.sample()
    # Include a valid normal sample too, so a single invalid frame is observable.
    run = lambda _: subprocess.CompletedProcess([], code, '', 'ModuleNotFoundError' if code else '')
    def parallel(command):
        samples = iter([sample])
        return s.parallel_probe(run, command, lambda: next(samples, dict(mode='ok', valid=True)), interval=.001)
    ops = SimpleNamespace(reverse=lambda _: [0, 0], clone=Mock(), parallel=parallel)
    task = s.check_task(dict(task='fixture', short='hfmi', command=['python3', '-c', 'import fixture']), ops)
    check = task['checks']['parallel']
    assert (check['status'], check['reason']) == (expected, reason)
    assert task['status'] == ('fail' if expected == 'fail' else 'pass')


@pytest.mark.parametrize('text,passed', [('FROM fixture\nWORKDIR /app',True), ('WORKDIR /app\nWORKDIR nested',True),
    ('FROM base AS builder\nWORKDIR /app\nFROM builder\nWORKDIR nested',True),
    ('WORKDIR /app\nWORKDIR /workspace',False), ('WORKDIR /application',False), ('WORKDIR /app/../outside',False)])
def test_last_workdir(text,passed,monkeypatch):
    monkeypatch.setattr(images,'disk',lambda:1)
    ops=SimpleNamespace(reverse=lambda _: [0,0],clone=Mock())
    result=s.check_task(dict(task='fixture',short='fixture',workdir=s.workdir(text)),ops)
    assert (result['status']=='pass') == passed
    assert ops.clone.called == passed


def test_checked_preserves_stderr_and_infrastructure_step(monkeypatch):
    monkeypatch.setattr(images.subprocess, 'run', lambda *a, **kw: subprocess.CompletedProcess([],1,'','unexpected EOF'))
    with pytest.raises(images.InfrastructureError, match='unexpected EOF'):
        images.checked(images.DOCKER, 'inspect')
    monkeypatch.setattr(images, 'call', lambda *a, **kw: subprocess.CompletedProcess([],1,'','bad image'))
    with pytest.raises(RuntimeError, match='bad image'):
        images.checked(images.DOCKER, 'inspect')


def test_reused_task_checks_file_content(tmp_path, monkeypatch):
    task = plan.CANDIDATES[0][0]
    data = b'grading fixture'
    tree = dict(tree=[dict(type='tree', path=task, sha='tree'), dict(type='blob', path=task+'/tests/test',
                           sha=fetch.blob_sha(data), mode='100644')])
    monkeypatch.setattr(fetch, 'ROOT', tmp_path)
    fetch.fetch_task(task, tree, lambda _: data)
    (tmp_path/task/'tests/test').write_bytes(b'changed')
    with pytest.raises(ValueError):
        fetch.fetch_task(task, tree, lambda _: pytest.fail())


@pytest.mark.parametrize('error', [OSError('filesystem failed'), images.InfrastructureError('daemon unavailable')])
def test_create_preserves_original_infrastructure_error(error):
    runtime = SimpleNamespace(factory=lambda: SimpleNamespace(create=Mock(side_effect=error)))
    original = runtime.factory
    with pytest.raises(type(error)) as caught, s.observe_container_start(runtime):
        runtime.factory().create()
    assert caught.value is error and 'probe factory.create' in error.__notes__
    assert runtime.factory == original


@pytest.mark.parametrize('text', ['FROM fixture', 'FROM fixture\nWORKDIR relative',
                                  'FROM builder AS one\nWORKDIR /app\nFROM runtime'])
def test_workdir_requires_resolvable_final_stage(text):
    with pytest.raises(ValueError, match='WORKDIR'):
        s.workdir(text)
