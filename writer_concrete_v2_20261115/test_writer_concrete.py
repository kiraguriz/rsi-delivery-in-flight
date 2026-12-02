import json

import pytest

from opus_live_round_v1_20261109 import writer
import writer_concrete_v2_20261115 as wc


@pytest.fixture
def source(tmp_path, monkeypatch):
    actor = tmp_path / 'actor' / 'iter_01'
    actor.mkdir(parents=True)
    (actor / 'program.sh').write_text("cat > /app/out.sparql <<'Q'\nFILTER(STRSTARTS(STR(?role), \"Professor \"))\n"
                                      "HAVING(COUNT(DISTINCT ?s) > 10)\nQ\ngrep -Fq uni:worksIn /app/out.sparql\n")
    (actor / 'trace.txt').write_text('wrote 1803 bytes; batch 4096 took 77 s\n')
    monkeypatch.setattr(writer, 'source_numbers', wc.ORIGINAL['source_numbers'])
    monkeypatch.setattr(writer, 'concrete', wc.ORIGINAL['concrete'])
    monkeypatch.setattr(writer, 'problem', wc.ORIGINAL['problem'])
    return tmp_path


INSTRUCTION = 'Write /app/out.sparql listing professors with more than 10 students.'


def reply(note):
    return json.dumps(dict(note=note))


def test_code_counts_once_active(source):
    note = ('Use `FILTER(STRSTARTS(STR(?role), "Professor "))`, `HAVING(COUNT(DISTINCT ?s) > 10)` and check with '
            '`grep -Fq uni:worksIn`.')
    old = writer.source_numbers(source, INSTRUCTION)
    assert writer.problem(reply(note), old).startswith('it was not concrete')
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    assert isinstance(own, wc.Own) and wc.active()
    assert writer.problem(reply(note), own) is None
    assert len(writer.concrete(note, own)) == 3


def test_numbers_still_pass_and_reason_names_both(source):
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    assert writer.problem(reply('It wrote 1803 bytes with batch 4096 in 77 s.'), own) is None
    reason = writer.problem(reply('Write `/app/out.sparql` and use `cat`; 10 students.'), own)
    assert reason == wc.REASON and 'code' in reason          # path is in the statement, `cat` is short, 10 is in it
    assert writer.problem(reply(''), own) is None             # an empty note is still allowed
    assert writer.problem('not json', own).startswith('it was not JSON')


def test_backticked_number_counts_once(source):
    wc.activate()
    own = writer.source_numbers(source, INSTRUCTION)
    assert writer.concrete('`1803` and 1803 and `4096`', own) == ['1803', '4096']


def test_check_record_agrees():
    from writer_concrete_v2_20261115 import check
    value = json.loads((check.HERE / 'CHECK.json').read_text())
    assert value['model_calls'] == 0 and value['old_check_agrees_with_runs']
    assert value['accepted_then_rejected_now'] == 0
