"""Local synthetic ledger schemas used by the offline tests."""
import shutil
from pathlib import Path

import pytest

from rsi_bline_v2_20261118.test_analysis import make_ledgers as make_pair


def make_ledgers(root):
    files = make_pair(root)
    files['muse'] = root / 'muse.sqlite'
    shutil.copyfile(files['haiku'], files['muse'])
    return files


def fixture_lock_open(root):
    # Exercise the same exclusive write, byte digest and read on a fixture filename.
    original = Path.open

    def open_file(path, *args, **kwargs):
        if path.parent == root and path.match('LOCK.*.json'):
            path = path.with_suffix('.fixture')
        return original(path, *args, **kwargs)

    return open_file


@pytest.fixture
def fixture_locks(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'open', fixture_lock_open(tmp_path))
