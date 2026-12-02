"""The B line's run package (rsi_bline_v1_20261114), run by rsi_ladder_v2_20261110's runner and cell, as v3 is.

Importing a module of this package that needs the cell (protocol, runner) first makes 'rsi_ladder_v2_20261110.protocol'
this package's protocol, the way rsi_ladder_v3_20261113's __init__ does for v3. A process that already loaded v2's or
v3's protocol cannot run a B-line cell. tasks, delivery and modes need no cell and bind nothing.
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
