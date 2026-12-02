"""Host-only strict JSON grading. No execution and no answer-bearing diagnostics."""
from __future__ import annotations

from .tasks import spec


def _equal(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected,dict):
        return actual.keys() == expected.keys() and all(_equal(actual[k],v) for k,v in expected.items())
    if isinstance(expected,list):
        return len(actual)==len(expected) and all(_equal(a,b) for a,b in zip(actual,expected))
    return actual == expected


def grade_outputs(task_id, actuals):
    """actuals order: public sample, hidden_1, hidden_2, hidden_3.

    Missing/extra outputs fail. Result is host-only and deliberately omits expected
    values and field-level mismatch details; never feed hidden scores to actors.
    """
    task = spec(task_id)
    expected = [task["public_expected"]]+[c["expected"] for c in task["hidden_cases"]]
    if not isinstance(actuals,list) or len(actuals)!=len(expected):
        return {"passed":False,"success":False,"status":"failure","cases_total":len(expected),
                "cases_passed":0,"reason":"output_count"}
    passed = sum(_equal(a,b) for a,b in zip(actuals,expected))
    ok = passed == len(expected)
    return {"passed":ok,"success":ok,"status":"pass" if ok else "failure",
            "cases_total":len(expected),"cases_passed":passed,"reason":None if ok else "output_mismatch"}
