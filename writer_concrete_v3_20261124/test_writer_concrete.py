import json

import pytest

from opus_live_round_v1_20261109 import writer
import writer_concrete_v2_20261115 as v2
import writer_concrete_v3_20261124 as wc

INSTRUCTION = 'Transform /app/input.csv with Vim macros saved in /app/apply_macros.vim; run `:%normal! @a`.'
# The source writes its Vim script through Python: every backslash of the macro is doubled in the file.
PROGRAM = ('open("/app/apply_macros.vim", "w").write("call setreg(\'a\', \\":s/,/;/g\\\\e\\")\\n'
           'call setreg(\'b\', \\":s/^\\\\\\\\s*//\\\\e\\")\\ncall setreg(\'c\', \\":s/$/;OK/\\\\e\\")\\n")\n')
NOTE = ('Set `call setreg(\'a\', ":s/,/;/g\\e")`, `call setreg(\'b\', ":s/^\\\\s*//\\e")` and '
        '`call setreg(\'c\', ":s/$/;OK/\\e")`, then run `:%normal! @a`.')


@pytest.fixture
def source(tmp_path, monkeypatch):
    actor = tmp_path / 'actor' / 'iter_01'
    actor.mkdir(parents=True)
    (actor / 'program.py').write_text(PROGRAM)
    (actor / 'trace.txt').write_text('wrote 1803 bytes; batch 4096 took 77 s\n')
    for name in ('source_numbers', 'concrete', 'problem'):
        monkeypatch.setattr(writer, name, v2.ORIGINAL[name])
    return tmp_path


def reply(note):
    return json.dumps(dict(note=note))


def test_escaped_code_is_rejected_by_v2_and_counts_here(source):
    v2.activate()
    assert writer.problem(reply(NOTE), writer.source_numbers(source, INSTRUCTION)) == v2.REASON
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    assert isinstance(own, wc.Own) and wc.active() and not v2.active()
    assert writer.problem(reply(NOTE), own) is None
    assert len(writer.concrete(NOTE, own)) == 3              # the three setreg lines; `:%normal! @a` is in the task


def test_what_v2_counts_is_still_counted(source):
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    for note in ('It wrote 1803 bytes with batch 4096 in 77 s.', '`1803` and 1803 and `4096`', NOTE,
                 'Write `/app/apply_macros.vim` and 77.'):
        counted = v2.specifics(note, own)
        assert writer.concrete(note, own)[:len(counted)] == counted
    assert writer.problem(reply('It wrote 1803 bytes with batch 4096 in 77 s.'), own) is None
    assert writer.problem(reply(''), own) is None             # an empty note is still allowed
    assert writer.problem('not json', own).startswith('it was not JSON')


def test_same_code_under_two_escapings_counts_once(source):
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    twice = '`call setreg(\'a\', ":s/,/;/g\\e")` or `call setreg(\'a\', ":s/,/;/g\\\\e")`'
    assert len(writer.concrete(twice, own)) == 1
    assert writer.problem(reply(twice), own) == wc.REASON


def test_task_statement_text_does_not_count_under_any_escaping(source):
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    assert writer.concrete('Run `:%normal\\! @a` on `/app/input.csv`.', own) == []
    assert writer.concrete('`\\\\e`', own) == []              # nothing left once backslashes are set aside


def test_check_record_agrees():
    from writer_concrete_v3_20261124 import check
    value = json.loads((check.HERE / 'CHECK.json').read_text())
    assert value['model_calls'] == 0 and value['scores_read'] is False and value['v2_agrees_with_runs']
    assert value['accepted_then_rejected_now'] == 0
    lste = [x for x in value['rows'] if x['run'] == 'rsi-cline2-cq-medium-lste-1']
    assert [x['recorded'] for x in lste] == ['not concrete'] * 3 and [x['v3'] for x in lste] == ['accepted'] * 3
