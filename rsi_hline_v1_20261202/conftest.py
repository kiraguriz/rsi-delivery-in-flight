"""Fail before credential lookup, DNS or socket connection in the offline suite."""
import socket
import pytest
from . import plan

SELECTED = [dict(task=n, short=s, effort='low') for n,s,_ in
            [plan.CANDIDATES[0], plan.CANDIDATES[3]]]
plan.configure(SELECTED)


def block_live_io(monkeypatch):
    from claude_platform_v1 import client as claude_v1
    from claude_platform_v2 import client as claude_v2
    from muse_platform_v1_20261118 import client as muse
    from model_providers_v2 import profile
    from opus_hard_screen_v7_20261104 import cpa_refusal
    from rsi_share_v33 import client as luna

    def forbidden(*args, **kwargs):
        pytest.fail('Offline fixture reached credential lookup or networking')

    for module in (claude_v1, claude_v2, muse):
        monkeypatch.setattr(module, '_key', forbidden)
    for module in (profile, cpa_refusal, luna):
        monkeypatch.setattr(module, 'load_key', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)


@pytest.fixture(autouse=True)
def offline_transports(monkeypatch):
    block_live_io(monkeypatch)


@pytest.fixture(autouse=True)
def no_live_screen_rulings(monkeypatch, tmp_path):
    # Tests never read the package's own SCREEN_RULINGS.json; a test that needs one supplies it.
    from . import screen
    monkeypatch.setattr(screen, 'SCREEN_RULINGS', tmp_path / 'no-screen-rulings.json')


def make_ledgers(root):
    import sqlite3
    files = {p: root / (p + '.sqlite') for p in ('muse', 'haiku')}
    for file in files.values():
        with sqlite3.connect(file) as db:
            db.execute('CREATE TABLE calls(id TEXT PRIMARY KEY,run_id,operation,state,reserved_usd,reserved_tokens,'
                       'estimated_usd,actual_tokens,receipt,created)')
            db.execute('CREATE TABLE capacity_releases(request_id TEXT PRIMARY KEY,audit_json)')
    return files
