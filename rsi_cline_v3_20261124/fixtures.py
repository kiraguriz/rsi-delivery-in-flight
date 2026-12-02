"""Local synthetic ledger schemas used by the offline tests."""
import shutil

from rsi_bline_v2_20261118.test_analysis import make_ledgers as make_pair


def make_ledgers(root):
    files = make_pair(root)
    files['muse'] = root / 'muse.sqlite'
    shutil.copyfile(files['haiku'], files['muse'])
    return files
