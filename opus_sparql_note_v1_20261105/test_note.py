import copy
import hashlib
import json
import threading
import time
import tomllib
from types import SimpleNamespace
import pytest

from rsiagent_return_v3.bootstrap import activate
activate()
from . import protocol as p, runner, campaign, analyze, adoption, preflight, writer, freeze, runtime as note_runtime
from .positions import NotePositions, SameTaskDelivery
from opus_hard_screen_v7_20261104 import cpa_refusal, protocol as v7
from opus_hard_screen_v7_20261104.test_screen import ScreenFixtureRuntime, OwnDrainBackend, jsonl, grade_fixture
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_static_value_20261102.test_lifecycle import FixtureRuntime, fixture_archive
from opus_transfer_live_20261102.mechanism import CURRENT, WRITER_SYSTEM as LIVE_WRITER_SYSTEM
from rsi_share_v33 import lanes
from rsi_share_v33.client import CPAError, KnownIncompleteAssessment, ROUTE
from llm.client import install_transport
from rsiagent_return_v3.records import claim

NOTE = ('There is no python3 in the image; check the saved query with `grep -c FILTER /app/solution.sparql`. Full '
        'professors are the roles that start with "Professor": `STRSTARTS(STR(?role), "Professor")`; the source also '
        'counted delimiters with `braces_balance`.')
TASKS = {p.TASK: dict(instruction='Run a public process check.', actor_seconds=10)}
IMAGES = {p.TASK: 'synthetic-image'}


def material(text=NOTE):
    return dict(text=text, sha256=hashlib.sha256(text.encode()).hexdigest(), frozen_at=time.time()-1)


# ---- plan, task and limits ------------------------------------------------------------------------------------

def test_sixteen_pairs_alternate_which_arm_starts_and_the_caps_cover_the_worst_case():
    rows = p.positions()
    assert len(rows) == 32 and len({r['id'] for r in rows}) == 32 and len({r['seed_label'] for r in rows}) == 32
    assert [r['arm'] for r in rows[:4]] == ['N', 'M', 'M', 'N'] and {r['task'] for r in rows} == {p.TASK}
    assert all(sorted(r['arm'] for r in rows if r['pair'] == i) == ['M', 'N'] for i in range(1, 17))
    assert p.task()['actor_seconds'] == 900 and p.task()['metadata']['verifier']['timeout_sec'] == 900
    with pytest.raises(ValueError, match='One task'):
        p.task('path-tracing')
    haiku_risk = 1.0+p.VERIFIER_OUTPUT_CAP*2.5/1e6
    # Eight done attempts used at most 0.68M tokens; $0.18 a position covers 1.5M at screen2's blended price.
    assert p.LIMITS['budget_usd'] >= 4*(haiku_risk+.306)+32*.18
    for profile in ('luna-cpa.toml', 'haiku-5-5.toml'):
        ceiling = tomllib.loads((p.ROOT/'opus_transfer_hybrid_20261102'/profile).read_text())['budget']['ceiling_usd']
        assert p.LIMITS['budget_usd'] <= ceiling
    assert p.LIMITS['max_tokens'] >= 4*(1_000_000+p.VERIFIER_OUTPUT_CAP+1_178_000)+32*1_500_000
    assert p.LIMITS['max_requests'] >= 32*130+p.WRITER_ATTEMPTS+12
    assert p.WORK_SECONDS >= 32*(900+300)/p.WORKERS+3600
    assert (p.PAIRS_MIN, p.ALPHA, p.N_FAILURES_MIN) == (12, .05, 5)
    assert p.RUN_ID == 'opus-sparql-note1' and not p.OUTPUT.exists() and p.SOURCE_MEAN_TOKENS == 293723


def test_plan_keeps_every_v7_rule_and_the_sched_note2_writer_and_delivery():
    plan = p.plan()
    json.dumps(plan)
    assert json.loads(json.dumps(plan)) == p.read(p.HERE/'PLAN.json')
    v7plan = p.read(p.ROOT/'opus_hard_screen_v7_20261104/PLAN.json')
    h = plan['harness']
    assert h['verifier_cap']['output_cap'] == v7plan['verifier_cap']['output_cap'] == 32000
    assert h['verifier_cap']['resamples'] == v7plan['verifier_cap']['resamples']
    for key in ('status', 'message_prefix', 'retry_after_waited_max_seconds', 'attempts_max'):
        assert h['cpa_local_refusal'][key] == v7plan['cpa_local_refusal'][key]
    assert h['luna_unknown']['positions_max'] == v7plan['luna_unknown']['positions_max'] == p.UNKNOWN_POSITIONS_MAX
    assert h['luna_stall_seconds'] == v7plan['luna_stall']['seconds'] == 300
    assert h['luna_recovery'] == {k: v7plan['luna_recovery'][k] for k in ('per_position', 'note')}
    assert h['actor_stop']['description'] == v7plan['actor_stop']['description']
    assert h['observation_trim'] == {k: v7plan['observation_trim'][k] for k in ('keep_chars', 'note')}
    assert h['technical_gate']['generation_cap'] == v7plan['technical_gate']['generation_cap'] == 6
    assert 'graded as is' in h['change'] and 'still graded' in plan['counted']['graded_as_is']
    previous = p.read(p.PREDECESSOR/'PLAN.json')
    assert plan['writer']['system'] == previous['writer']['system'] and plan['writer']['note_cap'] == 1500
    assert {k: plan['delivery'][k] for k in ('header', 'rule')} == {k: previous['delivery'][k] for k in ('header', 'rule')}
    assert plan['adoption']['table'] == previous['adoption']['table']
    assert [r['arm'] for r in plan['positions']][:16] == [r['arm'] for r in previous['positions']]
    assert plan['layout']['pairs'] == 16 and plan['layout']['actor_seconds'] == 900
    assert plan['no_automatic_additions'] and '按这个准备' in plan['authorization']
    assert plan['primary']['comparison'] == 'M vs N, success (native score)'
    assert plan['primary']['thresholds'] == {str(d): p.threshold(d) for d in range(1, 17)}
    assert [plan['primary']['thresholds'][str(d)] for d in (4, 5, 8, 11, 13, 16)] == [None, 5, 7, 9, 10, 12]
    assert plan['follows']['package'] == 'opus_sched_note_v2_20261104' and plan['follows']['run_id'] == 'opus-sched-note2'
    assert set(plan['interpretation']) == {'passed', 'worse', 'no_room', 'fail_adopted', 'fail_not_adopted',
                                           'fail_unclear', 'incomplete'}
    assert set(plan['adoption']['table']) == {'adopted', 'not_adopted', 'cannot_tell', 'unclear'}
    assert 'note included' in plan['delivery']['client_summary']


def test_sched_note2_stays_unchanged():
    frozen = p.read(p.PREDECESSOR/'FREEZE.json')['files']
    own = {k: v for k, v in frozen.items() if k.startswith(str(p.PREDECESSOR))}
    assert own and all(p.sha(k) == v for k, v in own.items())
    assert p.read(p.BASE/'opus-sched-note2/TERMINAL.json')['failure'] is None


def test_the_source_rule_uses_public_records_only():
    """Every earlier attempt with a public "done" result is a candidate with its ledger total; the fewest wins."""
    found, unfinished = [], []
    for run in p.SCREENS:
        tokens = {r['id']: r['tokens'] for r in p.read(p.BASE/run/'ANALYSIS.json')['rows']}
        for folder in sorted((p.BASE/run/'positions').glob(p.TASK+'-*')):
            result = folder/'actor/result.json'
            if result.exists() and p.read(result).get('status') == 'done':
                found.append((run, folder.name, tokens[folder.name]))
            else:
                unfinished.append((run, folder.name))
    assert sorted(found) == sorted(p.SOURCE_CANDIDATES) and len(found) == 8 and unfinished == list(p.UNFINISHED)
    assert (p.SOURCE_RUN, p.SOURCE_POSITION, p.SOURCE_TOKENS) == min(found, key=lambda c: c[2])
    assert p.SOURCE_ROOT.is_dir() and len(p.BASELINE) == 8 and (p.SOURCE_RUN, p.SOURCE_POSITION) not in p.BASELINE


def test_the_writer_reads_only_the_sources_public_programs_and_traces_in_order():
    text, manifest, chars = writer.source_record()
    assert chars == len(text) <= p.WRITER_SOURCE_CHARS and manifest == p.read(p.HERE/'PLAN.json')['source']['public_files']
    names = list(manifest)
    assert all(n.startswith('actor/iter_') and n.rsplit('/', 1)[1] in p.SOURCE_FILES for n in names)
    order = [int(n.split('/')[1].split('_')[1]) for n in names]
    assert order == sorted(order) and sorted(set(order)) == [1, 2, 3, 4, 5, 7]   # steps 6 and 8 hold only done checks
    assert not any(x in n for n in names for x in ('transcript', 'verif', 'result', 'grading', 'RESULT', 'checks'))
    freeze_inputs = [str(x) for x in freeze.data_files()]
    assert all(str(p.SOURCE_ROOT/n) in freeze_inputs for n in names)
    texts, baseline = writer.baseline_programs()
    assert len(texts) == 8 and baseline == p.read(p.HERE/'PLAN.json')['baseline']['program_files']
    assert all(x in freeze_inputs for x in baseline) and all(x.rsplit('/', 1)[1] in p.PROGRAM_FILES for x in baseline)
    assert not any(x.startswith(str(p.SOURCE_ROOT)+'/') for x in baseline)
    assert not any('/tests/' in x and x.startswith(str(p.TASK_DIR)) for x in freeze_inputs)


def test_the_writer_prompt_is_the_live_one_with_the_larger_cap():
    assert writer.WRITER_SYSTEM == LIVE_WRITER_SYSTEM.replace('at most 600 characters', 'at most 1500 characters')
    assert 'at most 1500 characters' in writer.WRITER_SYSTEM and p.NOTE_CAP == 1500


# ---- the writer -------------------------------------------------------------------------------------------------

def writer_runtime(tmp_path):
    return SimpleNamespace(root=tmp_path, guard=lambda: None)


def scripted(*texts):
    asked = []
    def ask(rt, evidence):
        asked.append(copy.deepcopy(evidence))
        n = len(asked)
        reply = texts[n-1]
        if isinstance(reply, BaseException):
            raise reply
        return reply, dict(synthetic=True), f'writer-{n}'
    return ask, asked


def test_a_valid_note_is_locked_with_its_markers_before_any_position(tmp_path):
    ask, asked = scripted(json.dumps(dict(note=NOTE)))
    note = writer.write_note(writer_runtime(tmp_path), ask=ask)
    assert note['text'] == NOTE and note['sha256'] == hashlib.sha256(NOTE.encode()).hexdigest()
    assert p.read(tmp_path/'NOTE.json') == note and len(asked) == 1
    lock = p.read(tmp_path/'NOTE_LOCK.json')
    assert lock['scores_read'] is False and lock['positions_started'] == 0 and lock['note_sha256'] == note['sha256']
    # The answer file's path is already in the public task text, so only the note's own spans count.
    assert [(m['kind'], m['value'], m['effective']) for m in lock['markers']] == [
        ('text', 'grep-cFILTER/app/solution.sparql', True), ('text', "STRSTARTS(STR(?role),'Professor')", False),
        ('text', 'braces_balance', True)]
    assert all(m['effective'] == (m['baseline_attempts'] <= p.BASELINE_PRESENT_MAX) for m in lock['markers'])
    assert lock['query_overlap'] == dict(source_query_lines=29, lines_in_note=0, keywords_in_note=['FILTER', 'STRSTARTS'])
    assert lock['table']['adopted_m_share'] == .6 and lock['effective_markers'] == 2
    evidence = asked[0]
    assert set(evidence) == {'public_files', 'text', 'prior_notes', 'source_instruction'}
    assert evidence['source_instruction'] == p.task()['instruction'] and evidence['prior_notes'] == ''
    assert p.read(tmp_path/'writer/1/PUBLIC_INPUT.json') == evidence


def test_an_invalid_reply_is_asked_again_with_the_reason_at_most_three_times(tmp_path):
    ask, asked = scripted('not json', json.dumps(dict(note='x'*1501)), json.dumps(dict(note=NOTE)))
    note = writer.write_note(writer_runtime(tmp_path), ask=ask)
    assert note['text'] == NOTE and len(asked) == 3 and note['notes'][0]['attempt'] == 3
    assert 'previous_reply_rejected' not in asked[0] and 'it was not JSON' in asked[1]['previous_reply_rejected']
    assert 'its note had 1501 characters, over the 1500-character limit' in asked[2]['previous_reply_rejected']
    assert p.read(tmp_path/'writer/2/NOTE_REJECTED.json')['reason'].startswith('its note had 1501')
    assert [p.read(tmp_path/f'writer/{i}/NOTE_REJECTED.json')['retry'] for i in (1, 2)] == [True, True]


@pytest.mark.parametrize('replies', [
    ('nope', '{"other": 1}', '[]'),                                         # never the right shape
    (json.dumps(dict(note='read /tests/x first')),)*3])                    # a sealed path every time
def test_no_valid_note_in_three_replies_ends_the_run_before_any_position(tmp_path, replies):
    ask, asked = scripted(*replies)
    with pytest.raises(writer.NoNote, match='No valid note'):
        writer.write_note(writer_runtime(tmp_path), ask=ask)
    assert len(asked) == 3 and not (tmp_path/'NOTE.json').exists() and not (tmp_path/'NOTE_LOCK.json').exists()
    if 'tests' in replies[0]:
        assert '("/tests")' in asked[1]['previous_reply_rejected']


def test_the_answer_file_path_is_not_a_forbidden_path():
    assert writer.problem(json.dumps(dict(note='Save it with cat > /app/solution.sparql'))) is None


def test_an_empty_note_ends_the_run_without_asking_again(tmp_path):
    ask, asked = scripted(json.dumps(dict(note='  ')))
    with pytest.raises(writer.NoNote, match='nothing transferable'):
        writer.write_note(writer_runtime(tmp_path), ask=ask)
    assert len(asked) == 1 and (tmp_path/'writer/1/NOTE_EMPTY.json').exists() and not (tmp_path/'NOTE.json').exists()


def test_an_unknown_writer_request_is_never_resent(tmp_path):
    ask, asked = scripted(CPAError('unknown', 'writer-lost'))
    with pytest.raises(CPAError):
        writer.write_note(writer_runtime(tmp_path), ask=ask)
    assert len(asked) == 1 and not (tmp_path/'NOTE.json').exists()


def test_a_changed_source_record_is_refused(tmp_path):
    ask, asked = scripted(json.dumps(dict(note=NOTE)))
    with pytest.raises(RuntimeError, match='changed after the plan'):
        writer.write_note(writer_runtime(tmp_path), ask=ask, pinned={'actor/iter_01/program.py': 'other'})
    with pytest.raises(RuntimeError, match='baseline programs changed'):
        writer.write_note(writer_runtime(tmp_path), ask=ask, pinned_baseline={'x': 'y'})
    assert asked == []


def test_the_writer_request_goes_out_as_the_writer_without_tools():
    seen = []
    def generate(**kwargs):
        seen.append((kwargs, dict(ROUTE.get())))
        return SimpleNamespace(text='{"note": "n"}', receipt={}, request_id='w1')
    rt = SimpleNamespace(luna=SimpleNamespace(generate=generate))
    assert writer.generate(rt, dict(text='t')) == ('{"note": "n"}', {}, 'w1')
    kwargs, route = seen[0]
    assert kwargs['system'] == writer.WRITER_SYSTEM and kwargs['operation'] == 'source_distillation'
    assert 'tools' not in kwargs and json.loads(kwargs['items'][0]['content']) == dict(text='t')
    assert route == dict(lane='writer', phase='source_distillation', position='writer', framework_role='writer')
    assert not cpa_refusal.actor_turn(route, kwargs.get('tools'))   # no stop tool, no corrective turn


def test_markers_skip_short_repeated_and_public_task_text():
    instruction = 'Use /app/task_file/scripts/cost_model.py to score; thresholds 3.0e11 and 0.055.'
    note = ('Call `python3  /app/task_file/scripts/cost_model.py x` then /app/task_file/scripts/cost_model.py; '
            '`ab`, `dp_split`, `dp_split`, /opt/a/b.py, shapes 64, 128, 256 and 1/2/3; '
            + ' '.join(f'`marker_{i}`' for i in range(12)))
    found = writer.candidates(note, instruction)
    # Integer sets first, so many code spans can never crowd out a parameter set.
    assert [(m['kind'], m['value']) for m in found[:4]] == [
        ('integers', [64, 128, 256]), ('integers', [1, 2, 3]),
        ('text', 'python3/app/task_file/scripts/cost_model.pyx'), ('text', 'dp_split')]
    assert len(found) == p.MARKERS_MAX and found[-1]['value'] == 'marker_7'
    assert not any(m['value'] in ('/app/task_file/scripts/cost_model.py', 'ab') for m in found)
    ints = writer.candidates('Use 64, 128, 256 then 1/2/3 and 7, 8.', instruction)
    assert [(m['kind'], m['value']) for m in ints] == [('integers', [64, 128, 256]), ('integers', [1, 2, 3])]
    assert writer.candidates('the bound 3, 0, 11', '3.0e11 and 0 11 3') == []   # all inside the task text's integers


def test_markers_ignore_spacing_and_quotes_and_integers_are_sets():
    text = writer.candidates('Check `FILTER(STRSTARTS(STR(?role), "Professor"))`.', '')[0]
    assert writer.present(text, "FILTER(STRSTARTS(STR(?role),'Professor'))")
    assert writer.present(text, 'FILTER( STRSTARTS( STR(?role) , "Professor" ) )')
    ints = dict(kind='integers', value=[128, 192, 2048])
    assert writer.present(ints, 'SHAPES = [\n  2048,\n  128, 192]') and not writer.present(ints, 'x = 128.5, 192, 2048')
    assert not writer.present(ints, 'shape_128 = 192; v2048 = 1')


def test_the_baseline_drops_what_attempts_without_notes_write_anyway():
    texts, _ = writer.baseline_programs()
    common = writer.candidates('Join with `uni:worksIn` first.', '')
    own = writer.candidates('The source counted delimiters with `braces_balance`.', '')
    screened = writer.screen(common+own, texts)
    assert screened[0]['baseline_attempts'] == 8 and not screened[0]['effective']
    assert screened[1]['baseline_attempts'] == 0 and screened[1]['effective']
    assert writer.present(screened[1], (p.SOURCE_ROOT/'actor/iter_07/program.sh').read_text())


def test_the_query_overlap_counts_the_sources_own_lines_word_for_word():
    lines = writer.source_query()
    assert lines[0].startswith('PREFIX') and any('GROUP BY ?professorName' in x for x in lines)
    full = writer.query_overlap('\n'.join(lines))
    assert full['lines_in_note'] == full['source_query_lines'] == 29 and full['keywords_in_note'] == list(p.QUERY_KEYWORDS)
    assert writer.query_overlap('Full professors have roles starting with Professor; count students still enrolled.') \
        == dict(source_query_lines=29, lines_in_note=0, keywords_in_note=[])
    some = writer.query_overlap('Use FILTER(STRSTARTS(STR(?role), "Professor")) and GROUP  BY ?professorName.')
    assert some['lines_in_note'] == 2 and some['keywords_in_note'] == ['FILTER', 'GROUP BY', 'STRSTARTS']
    # The task's own SELECT line never counts as the source's.
    assert writer.query_overlap(next(x for x in lines if x.startswith('SELECT')))['lines_in_note'] == 0


# ---- delivery and the thirty-two positions -----------------------------------------------------------------------

def test_only_m_gets_the_note_once_on_its_first_request(tmp_path):
    mat = material()
    for arm in ('M', 'N'):
        d = SameTaskDelivery(dict(id='p1-'+arm, arm=arm), tmp_path/arm, mat if arm == 'M' else None)
        first, second = d.inject('TASK'), d.inject('OBSERVATION')
        if arm == 'M':
            assert first == 'TASK\n\n'+p.DELIVERY_HEADER+'\n'+NOTE and second == 'OBSERVATION'
        else:
            assert (first, second) == ('TASK', 'OBSERVATION')
        log = jsonl(tmp_path/arm/'DELIVERY.jsonl')
        wanted = [mat['sha256']] if arm == 'M' else []
        assert [e['visible_note_hashes'] for e in log] == [wanted, wanted]
        assert [e['first_injection'] for e in log] == [arm == 'M', False]
    with pytest.raises(ValueError):
        SameTaskDelivery(dict(id='p1-M', arm='M'), tmp_path/'x', None)
    changed = dict(mat, text=NOTE+' edited')
    with pytest.raises(RuntimeError, match='changed'):
        SameTaskDelivery(dict(id='p2-M', arm='M'), tmp_path/'y', changed).inject('TASK')
    with pytest.raises(ValueError, match='locked note'):
        NotePositions(None, TASKS, IMAGES, dict(text=' '))


def test_the_injection_hook_serves_actor_turns_only(monkeypatch):
    from opus_transfer_live_repair_20261102.backend import CorrectedBackend
    from rsi_share_v33.transport import Backend
    monkeypatch.setattr(Backend, 'wire_text', lambda self, system, user, kind: (system, user))
    seen = []
    class Delivery:
        def inject(self, user): seen.append(user); return user+' +NOTE'
    token = CURRENT.set(Delivery())
    try:
        backend = object.__new__(CorrectedBackend)
        for kind in ('agentic_verifier', None):
            _, user = CorrectedBackend.wire_text(backend, 'system', 'observe', kind)
            assert '+NOTE' not in user
        _, user = CorrectedBackend.wire_text(backend, 'system', 'observe', 'actor')
        assert user.endswith('+NOTE') and len(seen) == 1
    finally:
        CURRENT.reset(token)


def tracked(runtime, mat, *, first_wave=None, archive=fixture_archive):
    state = dict(active=0, peak=0, starts=[]); lock = threading.Lock()

    class Tracked(NotePositions):
        def __call__(self, row):
            with lock:
                state['active'] += 1; state['peak'] = max(state['peak'], state['active'])
                state['starts'].append((row['id'], time.monotonic()))
                wave = first_wave if first_wave and len(state['starts']) <= first_wave.parties else None
            try:
                if wave: wave.wait(5)  # the first four must truly overlap; a fifth would raise the peak
                time.sleep(.05)
                return super().__call__(row)
            finally:
                with lock: state['active'] -= 1
    return Tracked(runtime, TASKS, IMAGES, mat, archive=archive), state


def test_thirty_two_positions_four_at_once_and_the_note_reaches_only_m(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); mat = material(); claim(tmp_path/'NOTE.json', mat)
    actor, state = tracked(rt, mat, first_wave=threading.Barrier(4)); observed = []
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.05)
        ids = [r['id'] for r in p.positions()]
        assert result == dict(completed=ids, interrupted_known=[], interrupted_unknown=[]) and sorted(observed) == sorted(ids)
        assert campaign.accounted(result) and state['peak'] == 4 and [x[0] for x in state['starts']] == ids
        # Starts are timed inside the actor, a little after the gate lets each through, so allow 10 ms of jitter.
        times = [x[1] for x in state['starts']]
        assert all(b-a >= .04 for a, b in zip(times, times[1:]))
        wire = jsonl(tmp_path/'FIXTURE_WIRE.jsonl')
        for r in p.positions():
            mine = sorted((w for w in wire if w['position'] == r['id']), key=lambda w: w['ordinal'])
            assert len(mine) >= 2 and rt.made[r['id']] == p.TASK and rt.images_used[r['id']] == IMAGES[p.TASK]
            if r['arm'] == 'M':
                assert mine[0]['user'].endswith('\n\n'+p.DELIVERY_HEADER+'\n'+NOTE)
                assert all(p.DELIVERY_HEADER not in w['user'] for w in mine[1:])
            else:
                assert all(p.DELIVERY_HEADER not in w['user'] and NOTE not in w['user'] for w in mine)
            lock = p.read(tmp_path/'position_locks'/r['id']/'PUBLIC_LOCK.json')
            assert lock['note_hashes'] == ([mat['sha256']] if r['arm'] == 'M' else []) and lock['arm'] == r['arm']
        assert rt.resources.snapshot()['leases'] == [] and not rt.stop.is_set()
    finally:
        rt.close(); install_transport(None)


def lock_files(root, pid, entries, decisions=True):
    folder = root/'positions'/pid
    claim(folder/'PUBLIC_LOCK.json', dict(scores_read=False, public_artifacts={}))
    (folder/'DELIVERY.jsonl').write_text('\n'.join(json.dumps(e) for e in entries))
    if decisions:
        (folder/'DECISIONS.jsonl').write_text('{}')
    claim(folder/'candidate/BEFORE_GRADING.json', dict(fixture_only=True))


def test_the_lock_needs_exactly_the_assigned_note(tmp_path):
    rt = SimpleNamespace(root=tmp_path, combined=None, run_id='offline')
    mat = material(); claim(tmp_path/'NOTE.json', mat); h = mat['sha256']
    cases = [('a', 'N', [dict(visible_note_hashes=[h], first_injection=True)], False),
             ('b', 'M', [dict(visible_note_hashes=[], first_injection=False)], False),
             ('c', 'M', [dict(visible_note_hashes=['other'], first_injection=True)], False),
             ('d', 'M', [dict(visible_note_hashes=[h], first_injection=False)], False),
             ('e', 'M', [], False),
             ('f', 'M', [dict(visible_note_hashes=[h], first_injection=True), dict(visible_note_hashes=[h])], True),
             ('g', 'N', [dict(visible_note_hashes=[], first_injection=False)], True)]
    for pid, arm, entries, ok in cases:
        lock_files(tmp_path, pid, entries, decisions=pid != 'g')
        row = dict(id=pid, arm=arm, pair=1, task=p.TASK)
        if ok:
            value = campaign.lock_position(rt, row, None)
            assert value['scores_read'] is False and value['note_hashes'] == ([h] if arm == 'M' else [])
        else:
            with pytest.raises(RuntimeError, match='not delivered consistently'):
                campaign.lock_position(rt, row, None)


def test_native_grade_uses_the_task_and_its_own_limit(monkeypatch, tmp_path):
    from rsi_share_v33 import tb2
    seen = []
    monkeypatch.setattr(tb2, 'grade', lambda vm, root, lock, task: (seen.append(task), dict(rewards=dict(reward=1)))[1])
    row = dict(id='p3-M', task=p.TASK, arm='M', pair=3)
    claim(tmp_path/'position_locks'/row['id']/'PUBLIC_LOCK.json', dict(scores_read=False))
    claim(tmp_path/'positions'/row['id']/'PUBLIC_LOCK.json', dict(scores_read=False))
    assert campaign.native_grade(SimpleNamespace(root=tmp_path), row, SimpleNamespace(vms={row['id']: object()})) == 1
    assert seen[0]['dir'] == str(p.TASK_DIR) and seen[0]['actor_seconds'] == 900


def test_runtime_caps_every_position_verifier(monkeypatch):
    from opus_git_live_v2_20261103.runtime import Runtime as LiveRuntime
    lane = SimpleNamespace(backend=SimpleNamespace(verifier=SimpleNamespace(output_cap=128000)))
    monkeypatch.setattr(LiveRuntime, 'backend', lambda self, position: lane, raising=False)
    rt = object.__new__(note_runtime.Runtime)
    assert rt.backend('p1-N') is lane and lane.backend.verifier.output_cap == p.VERIFIER_OUTPUT_CAP == 32000


# ---- how a position ends: known interruptions are graded as is, unknowns are not -------------------------------

def run(rt, actor, rows, graded):
    return campaign.run(rt, images={}, actor=actor, lock=lambda *a: dict(scores_read=False),
                        grade=lambda rt_, row, positions: graded.append(row['id']), stagger=.01, rows=rows)


def actor_ending(rt, how):
    """Each position books one Luna request; the named positions end the named way."""
    def actor(row):
        rid = row['id']+'-luna-1'
        kind = how.get(row['id'])
        if kind == 'unknown':
            rt.insert(rid, 'unknown', dict(position=row['id'], provider='luna'))
            raise CPAError('unknown', rid)
        rt.insert(rid, 'known', dict(position=row['id']))
        if kind == 'incomplete':
            raise KnownIncompleteAssessment(rid, row['id'])
        if kind == 'too_large':
            raise CPAError('local_input_bound_exceeded')
        if kind == 'cap':
            raise verifier_cap.CapTruncation(rid+'-v', [rid+'-a', rid+'-b', rid+'-v'])
        if kind == 'other':
            raise RuntimeError('synthetic other failure')
    return actor


def test_each_known_interruption_is_graded_as_is_and_an_unknown_ends_unscored(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); graded = []
    rows = p.positions()[:10]
    how = {'p1-M': 'incomplete', 'p2-N': 'too_large', 'p3-M': 'cap', 'p4-N': 'unknown', 'p5-M': 'unknown'}
    try:
        result = run(rt, actor_ending(rt, how), rows, graded)
        ids = [r['id'] for r in rows]
        assert result == dict(completed=[i for i in ids if i not in how], interrupted_known=['p1-M', 'p2-N', 'p3-M'],
                              interrupted_unknown=['p4-N', 'p5-M'])
        assert campaign.accounted(result, rows) and not rt.stop.is_set()
        assert sorted(graded) == sorted(i for i in ids if i not in ('p4-N', 'p5-M'))
        for pid, ids_ in (('p1-M', ['p1-M-luna-1']), ('p2-N', []), ('p3-M', ['p3-M-luna-1-a', 'p3-M-luna-1-b',
                                                                              'p3-M-luna-1-v'])):
            record = p.read(tmp_path/'positions'/pid/'INTERRUPTED_KNOWN.json')
            assert record['scored'] is True and record['counts_as'].startswith('graded as is')
            assert record['request_ids'] == ids_
        record = p.read(tmp_path/'positions/p4-N/INTERRUPTED_UNKNOWN.json')
        assert record['replay_prohibited'] and record['scored'] is False
        events = jsonl(tmp_path/'SCHEDULE.jsonl')
        assert {'position_incomplete', 'position_input_bound', 'position_cap_truncated', 'position_unknown'} <= \
            {e['kind'] for e in events}
        assert sorted(e['position'] for e in events if e['kind'] == 'position_scored') == sorted(graded)
    finally:
        rt.close()


def test_a_third_unknown_position_or_any_other_failure_stops_the_run(tmp_path):
    for label, how, match in [('third', {r['id']: 'unknown' for r in p.positions()[:3]}, 'third position'),
                              ('other', {'p1-N': 'other'}, 'synthetic other')]:
        (tmp_path/label).mkdir(); rt = ScreenFixtureRuntime(tmp_path/label); graded = []
        try:
            with pytest.raises(RuntimeError, match=match):
                run(rt, actor_ending(rt, how), p.positions(), graded)
            assert rt.stop.is_set() and 'p16-N' not in graded
        finally:
            rt.close()


class StopBackend(OwnDrainBackend):
    def chat(self, **kwargs):
        if kwargs['model'] != 'rsi/verifier' and self.position in self.runtime.stopping:
            CURRENT.get().inject(kwargs['user'])   # the request went out as usual; its reply was a stop call
            raise cpa_refusal.ActorStop(self.position+'-stop', self.position, 'The query still returns extra rows.')
        return super().chat(**kwargs)


class StopRuntime(ScreenFixtureRuntime):
    stopping = {'p2-M'}

    def backend(self, position):
        b = StopBackend(self, position)
        with self.mutex: self.backends.append(b); self.position_backends[position] = b
        lane = lanes.Lane(position, b.chat); lane.backend = b; lane.fatal = threading.Event(); return lane


def test_a_stopped_m_actor_is_locked_with_its_note_and_graded_as_is(tmp_path):
    rt = StopRuntime(tmp_path); mat = material(); claim(tmp_path/'NOTE.json', mat)
    positions, _ = tracked(rt, mat); observed = []
    rows = p.positions()[:4]
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=positions, grade=grade_fixture(tmp_path, observed), stagger=.01,
                              rows=rows)
        assert result == dict(completed=[r['id'] for r in rows], interrupted_known=[], interrupted_unknown=[])
        assert 'p2-M' in observed
        saved = p.read(tmp_path/'positions/p2-M/actor/result.json')
        assert saved['status'] == 'stopped' and saved['stop_request'] == 'p2-M-stop'
        assert p.read(tmp_path/'position_locks/p2-M/PUBLIC_LOCK.json')['note_hashes'] == [mat['sha256']]
    finally:
        rt.close(); install_transport(None)


def test_a_cut_off_verifier_ends_its_position_which_is_then_locked_and_graded(tmp_path):
    rt = ScreenFixtureRuntime(tmp_path); rt.truncate = {'p1-M'}; mat = material(); claim(tmp_path/'NOTE.json', mat)
    actor, _ = tracked(rt, mat); observed = []
    rows = p.positions()[:4]
    install_transport(lanes.Router())
    try:
        result = campaign.run(rt, images=IMAGES, actor=actor, grade=grade_fixture(tmp_path, observed), stagger=.01,
                              rows=rows)
        assert result == dict(completed=['p1-N', 'p2-M', 'p2-N'], interrupted_known=['p1-M'], interrupted_unknown=[])
        assert sorted(observed) == sorted(r['id'] for r in rows)
        assert p.read(tmp_path/'position_locks/p1-M/PUBLIC_LOCK.json')['note_hashes'] == [mat['sha256']]
        assert p.read(tmp_path/'positions/p1-M/INTERRUPTED_KNOWN.json')['scored'] is True
        assert rt.resources.snapshot()['leases'] == []
    finally:
        rt.close(); install_transport(None)


# ---- the pre-registered judgment ---------------------------------------------------------------------------------

def rows_of(rewards=None, *, tokens=None, unknown=(), known_interrupted=()):
    """Synthetic analysis rows; rewards[(pair, arm)] defaults to 1; unknown positions have no score and no tokens."""
    out = []
    for r in p.positions():
        key = (r['pair'], r['arm'])
        total = None if key in unknown else (tokens or {}).get(key, 300_000)
        out.append(dict(r, started=True, tokens=total, actor_tokens=None if total is None else total//3,
                        verifier_tokens=None if total is None else total-total//3, wall_secs=None, inspections=1,
                        iterations=8, http=25, luna_http=10, haiku_http=15, haiku_replies=8, summaries=0,
                        first_summary_after_requests=None, actor_status='done', active_seconds=200.,
                        actor_seconds=150., verifier_seconds=50., first_check_seconds=120.,
                        reward=None if key in unknown else (rewards or {}).get(key, 1),
                        interrupted_known=key in known_interrupted, interrupted_unknown=key in unknown))
    return out


def outcomes(m_only=0, n_only=0, neither=0):
    """Sixteen pairs: the first m_only only M succeeds, the next n_only only N, the next neither; the rest both."""
    rewards = {}
    for i in range(1, 17):
        if i <= m_only: m, n = 1, 0
        elif i <= m_only+n_only: m, n = 0, 1
        elif i <= m_only+n_only+neither: m, n = 0, 0
        else: m, n = 1, 1
        rewards[(i, 'M')], rewards[(i, 'N')] = m, n
    return rewards


def test_the_sign_test_and_its_thresholds():
    assert p.sign_p(5, 0) == 1/32 and p.sign_p(7, 1) == 9/256 and p.sign_p(0, 0) == 1.
    assert p.sign_p(6, 1) == 8/128 > p.ALPHA and p.sign_p(4, 0) == 1/16 > p.ALPHA
    assert [p.threshold(d) for d in range(1, 17)] == [None]*4+[5, 6, 7, 7, 8, 9, 9, 10, 10, 11, 12, 12]
    assert all(p.sign_p(p.threshold(d), d-p.threshold(d)) <= p.ALPHA < p.sign_p(p.threshold(d)-1, d-p.threshold(d)+1)
               for d in range(5, 17))


@pytest.mark.parametrize('m_only,n_only,neither,state', [
    (7, 1, 0, 'pass'), (5, 0, 0, 'pass'), (12, 4, 0, 'pass'),
    (6, 1, 0, 'fail'), (4, 0, 1, 'fail'), (5, 9, 0, 'fail'), (0, 6, 0, 'no_room'),
    (4, 0, 0, 'no_room'), (3, 0, 1, 'no_room')])
def test_success_passes_only_when_the_disagreeing_pairs_clearly_favor_m(m_only, n_only, neither, state):
    out = analyze.success_judgment(rows_of(outcomes(m_only, n_only, neither)))
    assert out['complete'] and out['state'] == state and out['passed'] == (state == 'pass')
    assert (out['m_only'], out['n_only'], out['neither']) == (m_only, n_only, neither)
    assert out['n_failures'] == m_only+neither and out['success']['M'] == 16-n_only-neither
    assert out['p_value'] == round(p.sign_p(m_only, n_only), 6) and out['m_worse'] == (p.sign_p(n_only, m_only) <= .05)


def test_an_unknown_position_leaves_its_pair_out_and_fewer_than_twelve_pairs_is_incomplete():
    out = analyze.success_judgment(rows_of(outcomes(7, 1), unknown={(16, 'M')}))
    assert out['passed'] and out['pairs'] == list(range(1, 16)) and out['pairs_left_out'] == [16]
    gone = {(i, 'N') for i in (12, 13, 14, 15, 16)}
    out = analyze.success_judgment(rows_of(outcomes(7, 1), unknown=gone))
    assert out['complete'] is False and out['state'] == 'incomplete' and out['passed'] is False and len(out['pairs']) == 11


def test_a_known_interruption_counts_with_its_native_score():
    rewards = outcomes(7, 1); rewards[(1, 'M')] = 0                 # cut off, then graded: a failure in its pair
    out = analyze.success_judgment(rows_of(rewards, known_interrupted={(1, 'M')}))
    assert 1 in out['pairs'] and (out['m_only'], out['n_only'], out['neither']) == (6, 1, 1) and out['state'] == 'fail'


@pytest.mark.parametrize('state,passed,worse,verdict,wording', [
    ('pass', True, False, 'unclear', 'passed'), ('pass', True, False, 'not_adopted', 'passed'),
    ('fail', False, False, 'adopted', 'fail_adopted'), ('fail', False, False, 'not_adopted', 'fail_not_adopted'),
    ('fail', False, False, 'cannot_tell', 'fail_unclear'), ('fail', False, False, 'unclear', 'fail_unclear'),
    ('no_room', False, False, 'adopted', 'no_room'), ('incomplete', False, False, 'adopted', 'incomplete'),
    ('no_room', False, True, 'adopted', 'worse'), ('fail', False, True, 'unclear', 'worse')])
def test_the_wording_follows_the_fixed_interpretation_table(state, passed, worse, verdict, wording):
    assert analyze.interpretation(dict(state=state, passed=passed, m_worse=worse), verdict) == wording
    assert wording in p.plan()['interpretation']
    # Six pairs where only N succeeded: no room to show a gain, but clearly worse.
    out = analyze.success_judgment(rows_of(outcomes(0, 6)))
    assert out['state'] == 'no_room' and out['m_worse'] and analyze.interpretation(out, 'adopted') == 'worse'


def test_secondary_describes_tokens_time_and_the_full_cost():
    out = analyze.secondary(rows_of(outcomes(5)), 40_000, 16_000)
    m, n = out['arms']['M'], out['arms']['N']
    assert (m['success'], n['success']) == (16, 11) and m['total'] == n['total'] == 16*300_000
    assert m['tokens_per_success'] == 300_000 and n['tokens_per_success'] == round(16*300_000/11)
    assert m['median_seconds'] == 200. and n['median_first_check_seconds'] == 120. and m['median_actor_seconds'] == 150.
    assert out['token_ratio'] == 1. and out['full_cost_ratio_with_source_once'] == round(
        (4_800_000+40_000+p.SOURCE_TOKENS)/4_800_000, 4)
    assert out['full_cost_ratio_with_average_attempt'] == round((4_800_000+40_000+293_723)/4_800_000, 4)
    assert analyze.secondary(rows_of(outcomes(5), unknown={(2, 'N')}), 0, 0)['token_pairs'] == [i for i in range(1, 17) if i != 2]


def test_position_rows_read_verifier_sessions_the_first_check_summaries_and_the_http_split(tmp_path):
    folder = tmp_path/'positions/p1-N'
    claim(folder/'START.json', dict(epoch=1000.))
    claim(folder/'PUBLIC_LOCK.json', dict(active_seconds=500., outcome=dict(state='actor_ended')))
    claim(folder/'RESULT.json', dict(reward=0))
    (folder/'QUEUE.jsonl').write_text(json.dumps(dict(kind='verifier_slot_wait', seconds=0.,
                                                      utc='1970-01-01T00:20:00+00:00'))+'\n')     # epoch 1200
    (folder/'DELIVERY.jsonl').write_text('\n'.join(json.dumps(dict(kind='request_input', epoch=e))
                                                   for e in (1000., 1100., 1150., 1300.))+'\n')
    (folder/'transport/luna').mkdir(parents=True)
    (folder/'transport/luna/COMPACTIONS.jsonl').write_text(json.dumps(dict(kind='client_summary_replaced',
                                                                           utc='1970-01-01T00:19:10+00:00'))+'\n')
    calls = [dict(provider='luna', position='p1-N', state='known', actual_tokens=10, operation='/responses'),
             dict(provider='haiku', position='p1-N', state='known', actual_tokens=5, operation='/messages'),
             dict(provider='haiku', position='p1-N', state='known', actual_tokens=0, operation=analyze.COUNTING)]
    row = next(r for r in analyze.position_rows(tmp_path, calls) if r['id'] == 'p1-N')
    assert (row['verifier_seconds'], row['verifier_sessions'], row['actor_seconds']) == (100., 1, 400.)
    assert row['first_check_seconds'] == 200. and row['reward'] == 0 and analyze.counted(row)
    assert (row['summaries'], row['first_summary_after_requests']) == (1, 3)   # 1150 <= 1150, the 4th came later
    assert (row['luna_http'], row['haiku_http'], row['haiku_replies'], row['tokens']) == (1, 2, 1, 15)
    other = next(r for r in analyze.position_rows(tmp_path, calls) if r['id'] == 'p1-M')
    assert not analyze.counted(other) and other['first_check_seconds'] is None


def test_analysis_waits_for_the_locked_public_review(monkeypatch, tmp_path):
    monkeypatch.setattr(p, 'OUTPUT', tmp_path)
    claim(tmp_path/'STATUS.json', dict(stage='running'))
    with pytest.raises(RuntimeError, match='terminates'):
        analyze.main()
    (tmp_path/'STATUS.json').write_text(json.dumps(dict(stage='completed')))
    with pytest.raises(RuntimeError, match='Lock the public adoption review'):
        analyze.main()


# ---- public adoption review -------------------------------------------------------------------------------------

def adoption_root(tmp_path, programs):
    """A finished run's public files: the locked note with two effective markers and one ineffective."""
    mat = material(); claim(tmp_path/'NOTE.json', mat)
    markers = [dict(kind='text', value='braces_balance', shown='braces_balance', baseline_attempts=0, effective=True),
               dict(kind='text', value='grep-cFILTER', shown='grep -c FILTER', baseline_attempts=1, effective=True),
               dict(kind='text', value='uni:worksIn', shown='uni:worksIn', baseline_attempts=8, effective=False)]
    claim(tmp_path/'NOTE_LOCK.json', dict(note_sha256=mat['sha256'], markers=markers,
        query_overlap=dict(source_query_lines=29, lines_in_note=0, keywords_in_note=[]),
        table=dict(adopted_m_share=.6, adopted_n_share=.15, not_adopted_markers_min=2, baseline_present_max=1)))
    for r in p.positions():
        folder = tmp_path/'positions'/r['id']
        claim(folder/'START.json', dict(row=r['id']))
        first = dict(visible_note_hashes=[mat['sha256']] if r['arm'] == 'M' else [], first_injection=r['arm'] == 'M')
        (folder/'DELIVERY.jsonl').write_text(json.dumps(first)+'\n')
        (folder/'actor/iter_01').mkdir(parents=True)
        (folder/'actor/iter_01/program.sh').write_text(programs(r))
    return mat


@pytest.mark.parametrize('m_hits,n_hits,verdict', [(10, 2, 'adopted'), (9, 0, 'unclear'), (10, 3, 'unclear'),
                                                   (2, 0, 'not_adopted'), (16, 16, 'unclear')])
def test_the_adoption_table_is_applied_to_the_effective_markers_only(tmp_path, m_hits, n_hits, verdict):
    def programs(r):
        hit = r['pair'] <= (m_hits if r['arm'] == 'M' else n_hits)
        return "awk 'braces_balance'\nuni:worksIn ?d ." if hit else 'uni:worksIn ?d .'
    adoption_root(tmp_path, programs)
    out = adoption.review(tmp_path)
    assert out['verdict'] == verdict and out['ineffective'] == ['uni:worksIn']
    assert [(x['marker'], x['M'], x['N']) for x in out['per_marker']] == [('braces_balance', m_hits, n_hits),
                                                                          ('grep -c FILTER', 0, 0)]
    assert out['counts']['M']['note_on_first_request'] == 16 and out['counts']['N']['note_on_first_request'] == 0
    assert out['query_overlap']['source_query_lines'] == 29


def test_the_adoption_table_cannot_tell_without_effective_markers_and_refuses_a_changed_note(tmp_path):
    table = dict(adopted_m_share=.6, adopted_n_share=.15, not_adopted_markers_min=2)
    assert adoption.judge([], dict(M=16, N=16), table) == 'cannot_tell'
    assert adoption.judge([dict(M=0, N=0)], dict(M=16, N=16), table) == 'unclear'   # one marker never shows "not adopted"
    adoption_root(tmp_path, lambda r: 'pass')
    (tmp_path/'NOTE_LOCK.json').write_text(json.dumps(dict(note_sha256='other', markers=[], table={})))
    with pytest.raises(RuntimeError, match='differ'):
        adoption.review(tmp_path)


# ---- approval, preflight and the owner path ---------------------------------------------------------------------

def approved(**extra):
    return dict(approved_by_user=True, run_id=p.RUN_ID, user_approval_text='synthetic authorization, local test only',
                plan_sha256=p.sha(p.HERE/'PLAN.json'), freeze_sha256='frozen', accepted_retained_unknown_ids=[], **extra)


def test_unapproved_mismatched_or_reused_packages_cannot_start():
    fake = {k: dict(own_calls=0, unresolved=[]) for k in p.LEDGERS}
    with pytest.raises(RuntimeError, match='User launch'):
        runner.validate_approval(dict(approved_by_user=False), 'frozen', fake)
    auth = approved(); auth['plan_sha256'] = 'other'
    with pytest.raises(RuntimeError, match='User launch'):
        runner.validate_approval(auth, 'frozen', fake)
    runner.validate_approval(approved(), 'frozen', fake)
    state = copy.deepcopy(fake); state['haiku']['unresolved'] = [dict(id='new-unknown', state='unknown')]
    with pytest.raises(RuntimeError, match='explicit review'):
        runner.validate_approval(approved(), 'frozen', state)
    runner.validate_approval(dict(approved(), accepted_retained_unknown_ids=['new-unknown']), 'frozen', state)
    used = copy.deepcopy(fake); used['luna']['own_calls'] = 1
    with pytest.raises(RuntimeError, match='already used'):
        runner.validate_approval(approved(), 'frozen', used)


def test_preflight_requires_the_local_image_and_no_grading_material(tmp_path):
    class VM:
        def __init__(self, dirty): self.dirty = dirty
        def run_script(self, lang, code, timeout):
            assert lang == 'bash' and code == preflight.CLEAN
            return SimpleNamespace(exit_code=1 if self.dirty else 0)

    class Factory:
        def __init__(self, missing, dirty): self.missing, self.dirty, self.closed = missing, dirty, False; self.docker = self
        def call(self, *args, **kwargs): return SimpleNamespace(stdout=b'' if self.missing else b'sha256:abc\n')
        def create(self, image, role): assert role == 'preflight'; return VM(self.dirty)
        def close(self): self.closed = True

    def runtime(missing=False, dirty=False):
        made = []
        def factory(position, task):
            assert (position, task) == ('preflight-'+p.TASK, p.TASK)
            made.append(Factory(missing, dirty)); return made[-1]
        return SimpleNamespace(root=tmp_path, factory=factory, made=made)

    rt = runtime()
    assert preflight.run(rt) == {p.TASK: 'sha256:abc'} and rt.made[0].closed
    with pytest.raises(RuntimeError, match='no automatic pull'):
        preflight.run(runtime(missing=True))
    with pytest.raises(RuntimeError, match='Nonpublic'):
        preflight.run(runtime(dirty=True))


def owner_setup(monkeypatch, tmp_path, *, admission_ok=True, vm_memory=6, failure='none'):
    import opus_resource_admission_v2_20261103.admission as pressure
    from . import technical, diagnostics
    root = tmp_path/'run'; monkeypatch.setattr(p, 'OUTPUT', root); monkeypatch.setattr(p, 'ADMISSION_ROOT', tmp_path/'admission')
    locks = [tmp_path/'lock1', tmp_path/'lock2']
    for f in locks: f.write_text('')
    monkeypatch.setattr(runner, 'LOCKS', locks); monkeypatch.setattr(runner, 'verify_package', lambda: 'frozen')
    state = {k: dict(own_calls=0, unresolved=[], historical=[]) for k in p.LEDGERS}
    monkeypatch.setattr(runner, 'ledger_state', lambda: state)
    auth = tmp_path/'approved.json'; auth.write_text(json.dumps(approved()))
    def baseline(*a, **k):
        if not admission_ok: raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
        return {'passed': True}
    monkeypatch.setattr(pressure, 'host_baseline', baseline)
    calls, created, order, scientific = [], [], [], []
    def shell(args, **kwargs):
        calls.append(tuple(args))
        if args[1] == 'status': return SimpleNamespace(returncode=1, stdout='', stderr='tb2 not running')
        if args[1] == 'list': return SimpleNamespace(returncode=0, stdout=json.dumps(dict(name='tb2', status='Running', memory=vm_memory*1024**3, cpus=6)), stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(runner.subprocess, 'run', shell)
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **k: SimpleNamespace(terminate=lambda: None, wait=lambda **k: None))
    monkeypatch.setattr(runner.signal, 'signal', lambda *a: None)
    monkeypatch.setattr(pressure, 'PressureMonitor', lambda *a: SimpleNamespace(start=lambda: None, close=lambda: None, settle=lambda *a: {'passed': True}))
    def make(*args, **kw):
        rt = FixtureRuntime(args[0]); rt.finish('background-settlement', 'known'); return rt
    monkeypatch.setattr(note_runtime, 'Runtime', make)
    def qualify(rt):
        order.append('preflight')
        if failure == 'preflight': raise RuntimeError('synthetic preflight failure')
        claim(rt.root/'PREFLIGHT.json', dict(passed=True, synthetic=True)); return dict(IMAGES)
    monkeypatch.setattr(preflight, 'run', qualify)
    def clients(*a, **k):
        created.append(k); return SimpleNamespace(), SimpleNamespace(opener=None), None
    monkeypatch.setattr(cpa_refusal, 'create_clients', clients)
    monkeypatch.setattr(diagnostics, 'install', lambda *a: None)
    def transport(rt):
        order.append('technical')
        if failure == 'technical': raise RuntimeError('synthetic transport failure')
    monkeypatch.setattr(technical, 'run', transport)
    def write(rt):
        order.append('writer')
        if failure == 'writer': raise writer.NoNote('synthetic: no valid note')
        mat = material(); claim(rt.root/'NOTE.json', mat); claim(rt.root/'NOTE_LOCK.json', dict(markers=[])); return mat
    monkeypatch.setattr(writer, 'write_note', write)
    def campaign_run(rt, images, material):
        order.append('positions'); scientific.append((images, material))
        return dict(completed=[x['id'] for x in p.positions()][:-1], interrupted_known=[p.positions()[-1]['id']])
    monkeypatch.setattr(campaign, 'run', campaign_run)
    return auth, root, calls, created, order, scientific


def test_noisy_host_leaves_the_run_identity_unused(monkeypatch, tmp_path):
    auth, root, calls, created, order, scientific = owner_setup(monkeypatch, tmp_path, admission_ok=False)
    assert runner.main(auth) == 1
    assert not root.exists() and not created and not order and all(c[1] == 'status' for c in calls)
    failures = list((tmp_path/'admission').glob('*/FAILURE.json'))
    assert len(failures) == 1 and p.read(failures[0])['run_identity_unused'] is True


@pytest.mark.parametrize('failure,vm_memory', [('none', 6), ('preflight', 6), ('technical', 6), ('writer', 6), ('vm', 10)])
def test_owner_path_writes_the_note_between_the_gate_and_the_positions_and_always_cleans_up(
        monkeypatch, tmp_path, failure, vm_memory):
    auth, root, calls, created, order, scientific = owner_setup(monkeypatch, tmp_path, vm_memory=vm_memory, failure=failure)
    code = runner.main(auth)
    assert code == (0 if failure == 'none' else 1)
    expected = {'none': ['preflight', 'technical', 'writer', 'positions'], 'preflight': ['preflight'],
                'technical': ['preflight', 'technical'], 'writer': ['preflight', 'technical', 'writer'], 'vm': []}
    assert order == expected[failure] and bool(created) == (failure not in ('preflight', 'vm'))
    if created:
        assert created[0]['run_id'] == p.RUN_ID and created[0]['limits'] == p.LIMITS
    assert any(x[1] == 'stop' for x in calls) and p.read(root/'CLEANUP.json')['passed'] is True
    starts = [c for c in calls if c[1] == 'start']; assert starts and starts[0][-4:] == ('--cpu', '6', '--memory', '6')
    terminal = p.read(root/'TERMINAL.json')
    assert terminal['all_positions_accounted'] is (failure == 'none')
    if failure == 'none':
        images, mat = scientific[0]
        assert images == IMAGES and mat['text'] == NOTE and terminal['note']['sha256'] == mat['sha256']
        assert p.read(root/'STATUS.json')['stage'] == 'completed'
    else:
        assert terminal['note'] is None and not scientific
    if failure == 'writer':
        assert 'no valid note' in p.read(root/'FAILURE.json')['detail']


def test_the_owner_path_is_sched_note2s_with_this_runs_identity():
    mine = (p.HERE/'runner.py').read_text()
    previous = (p.PREDECESSOR/'runner.py').read_text()
    assert mine.split('"""', 2)[2].replace('thirty_two', 'sixteen') == previous.split('"""', 2)[2]


def test_technical_gate_is_v7s_with_this_runs_identity():
    from . import technical
    assert (p.HERE/'technical.py').read_text() == (p.ROOT/'opus_hard_screen_v7_20261104/technical.py').read_text()
    assert technical.p is p and technical.IMAGE == p.IMAGE == v7.IMAGE and p.TECHNICAL_GENERATIONS == 6
