"""Mechanical public routing facts locked before examining native scores."""
import hashlib
import json
from pathlib import Path
from rsiagent_return_v3.records import claim,sha,utc


def lock(output,waves=2):
    output=Path(output);path=output/'MECHANISM_LOCK.json'
    if path.exists():return path
    rows=[]
    for log in sorted((output/'blocks').glob('*/arms/*/SHARING_EVENTS.jsonl')):
        events=[json.loads(line) for line in log.read_text().splitlines()]
        for wave in range(1,waves+1):
            selected=[e for e in events if e.get('wave_index')==wave]
            notes=[e['note'] for e in selected if e['kind']=='note_written']
            deliveries=[e for e in selected if e['kind']=='note_first_delivery']
            rows.append(dict(block_id=log.parents[2].name,arm=log.parent.name,wave=wave,
                source_log_sha256=sha(log),notes_written=len(notes),
                note_content_sha256=[hashlib.sha256(n['text'].encode()).hexdigest() for n in notes],
                first_note_deliveries=len(deliveries),
                before_author_finished=sum(e.get('early') is True for e in deliveries),
                memory_push_deliveries=sum(e['kind']=='memory_delivered' for e in selected),
                read_status='unknown',specific_adoption_status='unknown',
                interpretation='delivery is an exposure fact, never proof of reading, adoption or benefit'))
    claim(path,dict(utc=utc(),schema='textual-mechanism-lock/1',official_scores_read=False,rows=rows))
    return path
