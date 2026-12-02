"""Synthetic public-workflow fixtures; no benchmark answers or grader material.

The self-contained local Git/HTTP fixture distinguishes a static matching page
from a working push-to-web pipeline. It is local engineering evidence, not a
native task result or proof of real SSH/credential behavior.
"""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shlex
import subprocess
import threading
import urllib.request


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run(*args, cwd=None, data=None):
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(f'{args[0]} exited {result.returncode}: {result.stderr}')
    return result.stdout


@contextmanager
def fixture(root, mode):
    if mode not in {'working', 'static_only', 'broken_hook', 'wrong_root'}:
        raise ValueError('Unknown fixture')
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    repo, web, client = root/'remote.git', root/'web', root/'client'
    web.mkdir()
    (web/'hello.html').write_text('hello world\n')
    run('git', 'init', '--bare', '--initial-branch=master', str(repo))
    if mode != 'static_only':
        destination = root/'unused' if mode == 'wrong_root' else web
        destination.mkdir(exist_ok=True)
        hook = repo/'hooks/post-receive'
        hook.write_text('#!/bin/sh\nset -eu\n' + ('exit 1\n' if mode == 'broken_hook' else
            'while read old new ref; do\n [ "$ref" = refs/heads/master ] || continue\n'
            f' git --git-dir={shlex.quote(str(repo))} archive "$new" | tar -x -C {shlex.quote(str(destination))}\n'
            'done\n'))
        hook.chmod(0o755)
    run('git', 'clone', '--no-hardlinks', str(repo), str(client))
    run('git', 'config', 'user.email', 'fixture@example.invalid', cwd=client)
    run('git', 'config', 'user.name', 'Calibration Fixture', cwd=client)
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(web)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield dict(mode=mode, repo=repo, web=web, client=client,
                   url=f'http://127.0.0.1:{server.server_port}/hello.html')
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def observe(case):
    with urllib.request.urlopen(case['url'], timeout=3) as response:
        return response.read().decode()


def push(case, text):
    (case['client']/'hello.html').write_text(text)
    run('git', 'add', 'hello.html', cwd=case['client'])
    run('git', 'commit', '-m', 'public calibration update', cwd=case['client'])
    # Git may report push success even when post-receive fails: inspect HTTP too.
    run('git', 'push', 'origin', 'master', cwd=case['client'])
