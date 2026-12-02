"""Bind one checker-comparison cell per interpreter."""
import os
import sys


def bind():
    import rsi_ladder_v2_20261110 as ladder
    key = ladder.__name__ + '.protocol'
    if key in sys.modules and sys.modules[key].__name__ != __name__ + '.protocol':
        raise RuntimeError('The ladder is already bound to another cell')
    from . import protocol
    if os.environ.get('CLINE_CELL', protocol.CELL_ID) != protocol.CELL_ID:
        raise RuntimeError('This process is already bound to ' + protocol.CELL_ID)
    if int(os.environ.get('LADDER_LEG', '1')) != protocol.LEG:
        raise RuntimeError('This process is already bound to another leg')
    sys.modules[key] = ladder.protocol = protocol
    # The shared analysis builds its short-name table at import time.
    from . import modes
    modes.adopt()
    return protocol
