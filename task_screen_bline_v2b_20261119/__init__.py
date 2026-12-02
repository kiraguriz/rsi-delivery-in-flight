"""The B line's screen, second batch (2026-11-19): three more candidate points, each three blocks of one round group,
run exactly as the first batch's cells were (task_screen_bline_v2_20261118). The rule is rule.py.

Importing a module of this package that needs the cell (protocol, runner, launch, review) first makes
'rsi_ladder_v2_20261110.protocol' this package's protocol, the way the first batch's __init__ does for its cells. A
process that already loaded another package's protocol cannot run a cell of this batch. rule, drive and select need
no cell and bind nothing.
"""
import sys

_V2 = 'rsi_ladder_v2_20261110'


def bind():
    """Make v2's 'protocol' this package's (once per process)."""
    from . import protocol
    loaded = sys.modules.get(_V2 + '.protocol')
    if loaded not in (None, protocol):
        raise RuntimeError(_V2 + ' was loaded for another cell in this process')
    import rsi_ladder_v2_20261110 as v2
    sys.modules[_V2 + '.protocol'] = protocol
    v2.protocol = protocol
    return protocol
