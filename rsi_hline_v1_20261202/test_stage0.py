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
    assert command==['python3','-c','import flask']
    # The public statement names a 'Hugging Face transformer model'; the singular label resolves first.
    assert s.imports('hfmi','Run a Hugging Face transformer model behind a Flask API')==['python3','-c','import transformers']
    row=s.parallel_probe(run,command,lambda:dict(mode=mode,valid=True),interval=.001)
    assert row['status']==status and run.call_count==4 and row['samples']


def test_disk_and_clone_timeout(monkeypatch):
    ops=SimpleNamespace(reverse=lambda n:[0,0], clone=Mock(side_effect=TimeoutError('clone')))
    monkeypatch.setattr(images,'checked',lambda *args: str(40*1024**3-1))
    row=dict(task='prove-plus-comm',short='ppc')
    with pytest.raises(RuntimeError,match='40 GiB'):
        s.check_task(row,ops)
    ops.clone.assert_not_called()
    monkeypatch.setattr(images,'checked',lambda *args:str(40*1024**3))
    report=s.check_task(row,ops)
    assert report['status']=='fail' and report['checks']['reverse']['status']=='pass'
    assert 'TimeoutError' in report['checks']['clone']['reason']


def test_fetch_without_solution_or_foreign_blobs(monkeypatch,tmp_path):
    task='prove-plus-comm'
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


def test_stage0_resumes_by_frozen_row_and_publishes_once(tmp_path,monkeypatch):
    monkeypatch.setattr(records,'verify_sources',lambda:None)
    rows=[dict(task=n,short=short,seconds=sec) for n,short,sec in plan.CANDIDATES[:2]]
    frozen=dict(tasks=rows)
    monkeypatch.setattr(plan,'HERE',tmp_path)
    monkeypatch.setattr(plan,'STAGE0',tmp_path/'STAGE0.json')
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path/'runtime')
    monkeypatch.setattr(s,'lock',lambda:frozen)
    monkeypatch.setattr(records,'committed',lambda p:frozen if p.name.startswith('LOCK') else
                        dict(cell_id='stage0',approved_by_user=True,user_approval_text='fixture'))
    monkeypatch.setattr(records,'digest',lambda p:'fixture')
    monkeypatch.setattr(images,'vm',nullcontext)
    monkeypatch.setattr(images,'ENV',{})
    monkeypatch.setattr(s,'clean_containers',lambda:None)
    monkeypatch.setattr(images,'inspect',lambda ref:dict(id=ref))
    receipt=tmp_path/'images'
    records.once(receipt,dict(images=[dict(task=r['task'],id=r['short'],ref=r['short']) for r in rows]))
    monkeypatch.setattr(images,'RECEIPT',receipt)
    monkeypatch.setattr(s,'Probes',lambda *a:SimpleNamespace(runtime=SimpleNamespace(close=lambda:None)))
    ok=dict(status='pass')
    check=Mock(side_effect=[ok,RuntimeError('disk'),ok])
    monkeypatch.setattr(s,'check_task',check)
    import task_limit_stall_v1_20261126 as stall
    adopt = Mock()
    monkeypatch.setattr(stall, 'adopt', adopt)
    with pytest.raises(RuntimeError,match='disk'):
        s.main()
    adopt.assert_called_once()
    assert not plan.STAGE0.exists()
    adopt.reset_mock()
    s.main()
    adopt.assert_called_once()
    assert len(records.read(plan.STAGE0)['tasks'])==2 and check.call_count==3
    with pytest.raises(FileExistsError):
        s.main()


def test_image_pull_disk_after_each_and_selective_cleanup(tmp_path,monkeypatch):
    rows=plan.CANDIDATES[:3]
    monkeypatch.setattr(plan,'CANDIDATES',rows)
    monkeypatch.setattr(plan,'task_spec',lambda n:dict(image=n))
    monkeypatch.setattr(budget,'OUT_ROOT',tmp_path)
    monkeypatch.setattr(images,'RECEIPT',tmp_path/'pull')
    monkeypatch.setattr(plan,'HERE',tmp_path)
    monkeypatch.setattr(images,'vm',nullcontext)
    monkeypatch.setattr(images,'inspect',lambda ref:dict(ref=ref,id=ref,digests=['digest'],bytes=(
        42 if ref==rows[1][0] else 2_000_000_000)))
    disk=Mock(side_effect=[40*1024**3,RuntimeError('disk'),40*1024**3,40*1024**3])
    monkeypatch.setattr(images,'disk',disk)
    call=Mock(side_effect=lambda *a,**k:a[-1] if 'ls' in a else '')
    monkeypatch.setattr(images,'checked',call)
    with pytest.raises(RuntimeError,match='disk'):
        images.main()
    images.main()
    assert disk.call_count==4
    assert len(records.read(images.RECEIPT)['images'])==3
    result=images.cleanup(dict(selected=[dict(task=rows[0][0])]))
    assert [r['task'] for r in result['removed']]==[rows[2][0]]
    assert sum('rm' in c.args for c in call.call_args_list)==1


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
    assert ops.parallel(['python3','-c','import flask'])['status']=='pass'
    assert commands==['import flask']*4 and not running


def test_pinned_stage0_commands(tmp_path,monkeypatch):
    texts={'mteb':'MTEB','caffe':'Caffe','hfmi':'Flask','emv':'https://video.example/v'}
    for n,short,_ in plan.CANDIDATES:
        (tmp_path/n).mkdir()
        (tmp_path/n/'instruction.md').write_text(texts.get(short,'fixture'))
    monkeypatch.setattr(plan,'task_spec',lambda n:dict(dir=tmp_path/n,instruction=(tmp_path/n/'instruction.md').read_text()))
    monkeypatch.setattr(fetch,'RECEIPT',tmp_path/'fetch')
    monkeypatch.setattr(images,'RECEIPT',tmp_path/'images')
    records.once(fetch.RECEIPT,dict(commit=fetch.COMMIT,tasks=[dict(task=n) for n,_,_ in plan.CANDIDATES]))
    records.once(images.RECEIPT,dict(images=[dict(task=n,digests=['fixture']) for n,_,_ in plan.CANDIDATES]))
    frozen=s.lock()
    assert frozen['rules']['valgrind_missing'] == 'not_in_image, not a failure'
    assert frozen['rules']['import_failed_without_kill_or_alarm'] == frozen['rules']['invalid_pressure_samples'] == 'untestable'
    assert [r['command'][-1] for r in frozen['tasks'] if 'command' in r]==['import mteb','import caffe','import flask']
    assert frozen['tasks'][2]['hosts']==['video.example'] and frozen['min_free_bytes']==40*1024**3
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
