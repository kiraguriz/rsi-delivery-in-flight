"""Complete-wave checkpoints, verified before publication; no private chain resume."""
import json
from pathlib import Path
import shutil

from rsiagent_return_v3.records import claim, sha, tree, utc


def verify(directory, files):
    directory = Path(directory)
    if directory.is_symlink() or tree(directory) != files:
        raise RuntimeError('Checkpoint bytes differ from immutable manifest')
    for path in directory.rglob('*'):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise RuntimeError('Checkpoint contains a link or special file')
    for relative in files:
        path = directory / relative
        if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
            raise RuntimeError('Unsafe checkpoint member')


def restore(source, target):
    target = Path(target)
    verify(source['path'], source['files'])
    if sha(source['lock_path']) != source['lock_sha256'] or sha(source['phase_result_path']) != source['phase_result_sha256']:
        raise RuntimeError('Checkpoint completion evidence changed')
    verify(source['journal_path'], source['journal_manifest'])
    if target.exists():
        raise RuntimeError('Never overwrite a checkpoint or partial attempt')
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(target.name + '.restoring')
    shutil.copytree(source['path'], staging)
    verify(staging, source['files']); staging.rename(target)
    claim(target.with_name(target.name + '_RETAINED.json'), dict(utc=utc(), source=source,
          copied_files=tree(target), no_actor_or_writer_chain_copied=True))
    return target


def publish(arm_root, wave_index, expected_projects, bank):
    root = Path(arm_root); bank = Path(bank)
    phase = root / 'waves' / f'wave_{wave_index:03d}' / 'PHASE1_RESULT.json'
    record = json.loads(phase.read_text()); lock = bank.with_name(bank.name + '_LOCK.json')
    bank_manifest = json.loads(lock.read_text())['files']; verify(bank, bank_manifest)
    indexes = sorted(map(int, record['outcomes']))
    if indexes != list(range(1, expected_projects + 1)) or sorted(record['commit_order']) != indexes:
        raise RuntimeError('Cannot publish a partially committed wave')
    outcomes = {}
    for index in indexes:
        path = phase.parent / 'episodes' / f'ep{index:03d}' / 'outcome.json'
        if not path.is_file():
            raise RuntimeError('Committed wave lost a branch outcome')
        outcomes[str(index)] = sha(path)
    verify(record['journal_dir'], record['journal_manifest'])
    value = dict(utc=utc(), complete=True, wave=wave_index, projects=expected_projects,
                 phase_result_sha256=sha(phase), bank_sha256=sha(lock), files=bank_manifest,
                 outcome_sha256=outcomes, journal_manifest=record['journal_manifest'],
                 no_partial_actor_resume=True)
    claim(bank.with_name(bank.name + '_READY.json'), value)
    return value
