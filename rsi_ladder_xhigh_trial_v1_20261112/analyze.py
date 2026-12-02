"""rsi_ladder_v2_20261110's analyze.py for this trial: the same command line, run on this package's protocol."""
import runpy

from . import protocol  # noqa: F401  (importing this package binds v2's modules to its protocol)

if __name__ == '__main__':
    runpy.run_module('rsi_ladder_v2_20261110.analyze', run_name='__main__', alter_sys=True)
