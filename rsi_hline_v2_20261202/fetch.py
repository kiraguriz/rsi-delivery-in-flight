"""Fetch the 39 pinned candidate folders for H-line native grading.

Same source and commit as opus_task_env_check_v1_20261105.fetch. Every file is checked against the Git tree. The
reference solution is not downloaded; the tests are (the native grader takes them from the folder itself). Nothing is
displayed: only counts and the Git tree id of each task folder are reported.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import time
import urllib.parse
import urllib.request

from rsi_bline_v1_20261114 import tasks
from . import plan

REPOSITORY = 'laude-institute/terminal-bench-2'
COMMIT = '69671fbaac6d67a7ef0dfec016cc38a64ef7a77c'
TREE_URL = f'https://api.github.com/repos/{REPOSITORY}/git/trees/{COMMIT}?recursive=1'
RAW_URL = f'https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/'
FOLDER = 'hline-v2-tasks'
ROOT = tasks.BASE / FOLDER
SKIPPED = 'solution'
RECEIPT = Path(__file__).resolve().parent / 'TASK_FETCH.json'
HEADERS = {'User-Agent': 'research-task-fetch', 'Accept': 'application/json'}
MODES = {'100644': 0o644, '100755': 0o755}


def read(url, tries=3, wait=5):
    for number in range(1, tries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as reply:
                return reply.read()
        except OSError:
            if number == tries:
                raise
            time.sleep(wait)


def blob_sha(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def blobs(tree, name):
    folder = [e for e in tree['tree'] if e['path'] == name and e['type'] == 'tree']
    if len(folder) != 1:
        raise ValueError('Task folder not found at the pinned commit: ' + name)
    found = []
    for entry in tree['tree']:
        path = PurePosixPath(entry['path'])
        if path.parts[:1] != (name,) or entry['type'] == 'tree' or path.parts[1:2] == (SKIPPED,):
            continue
        if entry['type'] != 'blob' or entry['mode'] not in MODES or '..' in path.parts:
            raise ValueError('Unexpected entry in task folder: ' + name)
        found.append(entry)
    if not found:
        raise ValueError('Empty task folder: ' + name)
    return folder[0]['sha'], found


def manifest(name, entries):
    return {str(PurePosixPath(e['path']).relative_to(name)): [e['mode'], e['sha']] for e in entries}


def verify_folder(folder, expected):
    import stat
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f'Invalid task folder: {folder.name}')
    actual = {}
    for path in folder.rglob('*'):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        relative = str(path.relative_to(folder))
        if relative not in expected or not stat.S_ISREG(mode):
            raise ValueError(f'Unexpected task file type: {path.name}')
        actual[relative] = ['100755' if mode & stat.S_IXUSR else '100644',
                                                blob_sha(path.read_bytes())]
    if actual != expected:
        raise ValueError(f'Task files differ from the pinned tree: {folder.name}')


def pinned_manifests(receipt):
    # The original receipt stores the entire upstream tree ID, including the
    # omitted solution. Resolve its public object metadata only when making a lock.
    tree = json.loads(read(TREE_URL))
    if tree.get('truncated') is not False:
        raise ValueError('Incomplete pinned tree listing')
    manifests = {}
    for row in receipt['tasks']:
        sha, entries = blobs(tree, row['task'])
        if sha != row['tree'] or len(entries) != row['files']:
            raise ValueError('Upstream task tree differs from fetch receipt')
        manifests[row['task']] = manifest(row['task'], entries)
    return manifests


def fetch_task(name, tree, get=read):
    final, marker, partial = ROOT / name, ROOT / (name + '.ok'), ROOT / ('.partial-' + name)
    if name not in {row[0] for row in plan.CANDIDATES} or name in tasks.excluded():
        raise ValueError('Forbidden fetch target')
    sha, entries = blobs(tree, name)
    if marker.exists():
        value = json.loads(marker.read_text())
        if not final.is_dir() or value['tree'] != sha:
            raise RuntimeError('Downloaded task folder does not match its marker: ' + name)
        verify_folder(final, manifest(name, entries))
        return dict(task=name, reused=True, **value)
    if final.exists():
        raise RuntimeError('Task folder exists without a completed download: ' + name)
    ROOT.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(partial, ignore_errors=True)
    total = 0
    for entry in entries:
        data = get(RAW_URL + urllib.parse.quote(entry['path']))
        if blob_sha(data) != entry['sha']:
            raise ValueError('Downloaded file differs from the pinned tree: ' + name)
        target = partial / Path(entry['path']).relative_to(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        os.chmod(target, MODES[entry['mode']])
        total += len(data)
    os.rename(partial, final)
    value = dict(tree=sha, files=len(entries), bytes=total, skipped=SKIPPED)
    marker.write_text(json.dumps(value))
    return dict(task=name, reused=False, **value)


def fetch_all(get=read):
    names = [name for name, _, _ in plan.CANDIDATES]
    barred = set(names) & tasks.excluded()
    if barred:
        raise ValueError('On the shared exclusion list: ' + ', '.join(sorted(barred)))
    tree = json.loads(get(TREE_URL))
    if tree.get('truncated') is not False:
        raise ValueError('Repository tree listing is incomplete')
    rows = [fetch_task(name, tree, get) for name in names]
    return dict(schema='rsi-hline/2-task-fetch', repository=REPOSITORY, commit=COMMIT, folder=FOLDER, tasks=rows)


def main():
    from .records import once
    result = fetch_all()
    if not RECEIPT.exists():
        once(RECEIPT, result)
    else:
        saved = json.loads(RECEIPT.read_bytes())
        def identity(rows):
            return [{k: v for k, v in r.items() if k != 'reused'} for r in rows]
        if (saved['commit'] != COMMIT or identity(saved['tasks']) != identity(result['tasks'])):
            raise ValueError('Existing fetch receipt differs from the pinned tree')
    print(sum(row['files'] for row in result['tasks']), 'verified files')


if __name__ == '__main__':
    plan.check_environment()
    main()
