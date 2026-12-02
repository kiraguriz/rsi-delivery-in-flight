"""Zero-model replay of the 11/02 source's public traces through the new trigger."""
import json
from pathlib import Path
from rsiagent_return_v3.records import claim, utc
from .mechanism import Trigger, failed
from . import protocol as p

OLD = p.BASE/'opus-transfer-live1'


def main():
    actor = OLD/'positions/source-1/actor'
    start = json.loads((OLD/'positions/source-1/START.json').read_text())['started_at']
    trigger = Trigger(); rows = []
    for folder in sorted(actor.glob('iter_*')):
        trace, meta = folder/'trace.txt', folder/'trace_meta.json'
        if not trace.exists() or not meta.exists():
            continue  # verifier report or ask turns produce no public observation
        text, info = trace.read_text(errors='replace'), json.loads(meta.read_text())
        fired = trigger.observe(text, info)
        rows.append(dict(iteration=folder.name, seconds_after_source_start=round(trace.stat().st_mtime-start, 1),
                         exit_code=info.get('exit_code'), failed=failed(text, info), writer_triggered=bool(fired)))
    notes = json.loads((OLD/'AUTO_NOTES.json').read_text())['notes']
    old = [dict(id=n['id'], seconds=round(n['published_at']-start, 1), checkpoint=n['provenance'].get('checkpoint'))
           for n in notes]
    ended = {}
    for pos in sorted((OLD/'positions').glob('L-*')):
        lock = json.loads((pos/'PUBLIC_LOCK.json').read_text())
        begun = json.loads((pos/'START.json').read_text())['started_at']
        ended[pos.name] = round(begun+lock['active_wall_seconds']-start, 1)
    result = dict(utc=utc(), source_run='opus-transfer-live1', observations=rows,
                  new_triggers=[r for r in rows if r['writer_triggered']], old_note_publication=old,
                  old_live_receivers_ended_seconds_after_source_start=ended,
                  model_calls=0, note='Times are public trace file times; writer latency is added on top in a real run')
    claim(p.HERE/'REPLAY.json', result)
    print(json.dumps(dict(triggers=[(r['iteration'], r['seconds_after_source_start']) for r in result['new_triggers']],
                          old=[(o['id'], o['seconds']) for o in old])))


if __name__ == '__main__':
    main()
