"""Bounded fresh assessment attempts; a scored failure is never retried."""
from pathlib import Path
from rsiagent_return_v3.records import claim, tree, utc
from . import assessment


def run(factory, root, logical_position, bank, make_lane, *, attempt_tag, grader, guard,
        evaluate=assessment.evaluate, max_attempts=2):
    root = Path(root); attempts = []
    if type(max_attempts) is not int or not 1 <= max_attempts <= 2:
        raise ValueError('Only the frozen bounded assessment attempt count is allowed')
    for number in range(1, max_attempts + 1):
        guard()
        physical = dict(logical_position, logical_id=logical_position['id'],
                        id=f"{logical_position['id']}-{attempt_tag}-a{number}", supplement_attempt=number)
        # A fresh Actor/guest and lane, never continuation or resend of the failed HTTP.
        result = evaluate(factory, root / physical['id'], physical, bank, make_lane(physical['id']),
                          grader=grader, guard=guard)
        attempts.append(result)
        if result.get('state') == 'scored':
            break  # Includes native reward=0. No grade value is consulted here.
        if result.get('request_outcome') != 'known_incomplete_assessment':
            raise RuntimeError('Unsupported assessment interruption; no automatic fresh attempt')
    selected = attempts[-1]
    claim(root / (logical_position['id'] + '_SUPPLEMENT_SELECTION.json'),
          dict(utc=utc(), logical_position=logical_position, bank_manifest=tree(bank), attempts=attempts,
               selected=selected, policy='first scored attempt regardless of score; at most two; unknown never retried',
               original_attempt_preserved=True, score_values_used_for_selection=False))
    return selected
