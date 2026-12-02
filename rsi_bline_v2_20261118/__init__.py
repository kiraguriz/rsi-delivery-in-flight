"""Bind one formal-round cell per interpreter."""
import sys


def bind():
    import rsi_ladder_v2_20261110 as ladder
    key = ladder.__name__ + '.protocol'
    if key in sys.modules and sys.modules[key].__name__ != __name__ + '.protocol':
        raise RuntimeError('The ladder is already bound to another cell')
    from . import protocol
    sys.modules[key] = ladder.protocol = protocol
    # The shared analysis builds its short-name table at import time.
    from . import modes
    modes.adopt()
    return protocol
