"""Fail before credential lookup, DNS or socket connection in the offline suite."""
import socket
import pytest
from . import plan

SELECTED = [dict(task=n, short=s, effort='low') for n,s,_ in plan.CANDIDATES if s == "cmhc"]
SELECTED += [dict(task="headless-terminal", short="hterm", effort="low")]
plan.configure(SELECTED)


def block_live_io(monkeypatch):
    import subprocess
    from pathlib import Path
    from claude_platform_v1 import client as claude_v1
    from claude_platform_v2 import client as claude_v2
    from muse_platform_v1_20261118 import client as muse
    from model_providers_v2 import profile
    from opus_hard_screen_v7_20261104 import cpa_refusal
    from rsi_share_v33 import client as luna

    def forbidden(*args, **kwargs):
        pytest.fail('Offline fixture reached credential lookup or networking')

    package = Path(__file__).resolve().parent
    original_open = Path.open
    def safe_open(path, *args, **kwargs):
        if (path.is_relative_to(package/'results') or path.parent == package and
                (path.match('LOCK.*.json') or path.match('AUTHORIZATION.*.json'))):
            pytest.fail('Offline test accessed live run data: ' + path.name)
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', safe_open)
    real_popen = subprocess.Popen
    def offline_process(argv, *args, **kwargs):
        if isinstance(argv, str) or Path(argv[0]).name not in ('git', 'python', 'python3', 'python3.12'):
            forbidden()
        return real_popen(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', offline_process)
    for module in (claude_v1, claude_v2, muse):
        monkeypatch.setattr(module, '_key', forbidden)
    for module in (profile, cpa_refusal, luna):
        monkeypatch.setattr(module, 'load_key', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)


@pytest.fixture(autouse=True)
def offline_transports(monkeypatch, tmp_path_factory):
    from . import budget
    block_live_io(monkeypatch)
    sandbox = tmp_path_factory.mktemp('offline_defaults')
    monkeypatch.setattr(budget, 'LEDGERS', make_ledgers(sandbox))
    monkeypatch.setattr(budget, 'OUT_ROOT', sandbox/'runs')


@pytest.fixture(autouse=True)
def no_live_screen_rulings(monkeypatch, tmp_path):
    # Tests never read the package's own SCREEN_RULINGS.json; a test that needs one supplies it.
    from . import screen
    monkeypatch.setattr(screen, 'RESULTS', tmp_path/'screen-results')
    monkeypatch.setattr(plan, 'SELECTION', tmp_path/'selection')
    monkeypatch.delenv('HLINE_SCREEN_DEADLINE', raising=False)
    monkeypatch.delenv('HLINE_SCREEN_DEADLINE_LEVEL', raising=False)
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

def unknown_audit_fixture(ctx, row, root):
    from types import SimpleNamespace
    from . import records
    ctx.runtime = SimpleNamespace(root=root)
    ctx.attempts = SimpleNamespace(boards={row['group']: SimpleNamespace(view=lambda rid: (None,None,None), items=[])},
                                   modes={row['group']: SimpleNamespace(early=False)})
    folder = ctx.position(row)
    records.once(folder/'PUBLIC_LOCK.json', dict(note_delivered=False))
    (folder/'DELIVERY.jsonl').write_text('{"visible_note_hashes": [], "first_injection": false}\n')
