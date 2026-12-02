"""The B line's screen (2026-11-18): seven candidate points, each three blocks of one round group, run by
rsi_ladder_v2_20261110's runner and cell as rsi_bline_v1_20261114's cells are. The rule is rule.py.

Importing a module of this package that needs the cell (protocol, runner, launch, review) first makes
'rsi_ladder_v2_20261110.protocol' this package's protocol, the way rsi_bline_v1_20261114's __init__ does for its
cells. A process that already loaded another package's protocol cannot run a screen cell. rule, drive and select need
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
