"""Version 3 of the effort ladder's run package, run by rsi_ladder_v2_20261110's code (see protocol.py).

v2's runner, cell, review and analyze modules read their cell from 'rsi_ladder_v2_20261110.protocol'. Importing this
package makes that name this package's protocol, so those modules run this cell unchanged. v2's own protocol is never
loaded in such a process; a process that already loaded it cannot run this cell.
"""
import sys

from . import protocol

_V2 = 'rsi_ladder_v2_20261110'
if sys.modules.get(_V2 + '.protocol') not in (None, protocol):
    raise RuntimeError(_V2 + ' was loaded for its own cell in this process')
import rsi_ladder_v2_20261110 as _v2                          # noqa: E402  (its __init__ is empty)

sys.modules[_V2 + '.protocol'] = protocol
_v2.protocol = protocol
