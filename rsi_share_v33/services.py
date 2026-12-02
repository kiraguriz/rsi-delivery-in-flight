"""Fixed observational probes of the retained Actor, never model code in that Actor.

Verifier Bash/Python still runs in its read-only, disconnected snapshot. A whole
Bash program of the form `rsi-probe '<JSON>'` selects one of the operations below.
There is no shell interpolation, redirect following, external URL, or write RPC.
HTTP GET and Git upload-pack can produce ordinary server access logs; this is
observational access to the running service, not a rollback of server-side effects.
"""
import json
import shlex
import time
from urllib.parse import urlsplit

MARKER = 'rsi-probe'
MAX_BYTES = 1_048_576
MAX_SECONDS = 20
# A cached Python task image may lack curl. This is fixed stdlib code, not model
# source; the requested URL and method remain data arguments, with no redirects.
HTTP_PYTHON = '''import sys, urllib.request, urllib.error
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
try:
    try:
        response = opener.open(urllib.request.Request(sys.argv[1], method=sys.argv[2]), timeout=20)
    except urllib.error.HTTPError as error:
        response = error
    data = response.read(1048577)
    if len(data) > 1048576: raise ValueError('HTTP observation exceeds display bound')
    sys.stdout.buffer.write(('HTTP/1.1 '+str(response.code)+' '+str(response.reason)+'\\n'+str(response.headers)+'\\n').encode()+data)
except Exception as error:
    sys.stderr.write(str(error))
    sys.exit(7)
'''
SERVICE_PROMPT = '''
The Actor container and its existing services stay alive during your inspection.
Your ordinary Bash/Python still runs in a separate read-only, disconnected file
snapshot, with Actor-private paths masked. It cannot see the Actor's processes or
localhost services directly. To observe the ACTUAL retained Actor service, submit
one Bash Program containing exactly: rsi-probe '<JSON object>'. Supported objects:
{"op":"http","port":8080,"path":"/","method":"GET"} (GET or HEAD only);
{"op":"git","port":8080,"path":"/repo.git"} (read-only git ls-remote);
{"op":"processes"} (PID and command name only, no arguments or environment).
These fixed probes run through the harness, not your arbitrary code, in the Actor
container. HTTP probes never follow redirects and only contact 127.0.0.1. Request
only observational endpoints: GET requests may still cause server access logs or
application-side effects, and the harness does not roll those back. A failed probe
is evidence of that observation, not automatic proof of every task requirement.
Use these probes for runtime claims; a service you start in your own scratch is
not evidence that the Actor service worked. Report unresolved claims honestly.
'''


def command(code):
    """None for an ordinary program; argv for a valid dedicated probe; ValueError otherwise."""
    if not isinstance(code, str) or not code.lstrip().startswith(MARKER):
        return None
    words = shlex.split(code, comments=False)
    if len(words) != 2 or words[0] != MARKER:
        raise ValueError('Use exactly rsi-probe followed by one quoted JSON object')
    data = json.loads(words[1])
    if not isinstance(data, dict):
        raise ValueError('Probe must be a JSON object')
    op = data.get('op')
    if op == 'processes':
        if set(data) != {'op'}:
            raise ValueError('Unexpected process probe field')
        # Fixed shell source, with no model text interpolated into it.
        return ['sh', '-c', 'for p in /proc/[0-9]*; do '
                '[ -r "$p/comm" ] || continue; '
                'printf "%s " "${p##*/}"; cat "$p/comm"; done']
    if op not in {'http', 'git'}:
        raise ValueError('Probe op must be http, git, or processes')
    allowed = {'op', 'port', 'path'} | ({'method'} if op == 'http' else set())
    if set(data) - allowed:
        raise ValueError('Unexpected probe field')
    port, path = data.get('port'), data.get('path', '/')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Port must be an integer from 1 to 65535')
    if (not isinstance(path, str) or not path.startswith('/') or path.startswith('//')
            or len(path) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in path)
            or urlsplit(path).netloc or urlsplit(path).scheme or urlsplit(path).fragment):
        raise ValueError('Expected an absolute localhost path without a fragment or control characters')
    url = f'http://127.0.0.1:{port}{path}'
    if op == 'http':
        method = data.get('method', 'GET')
        if method not in {'GET', 'HEAD'}:
            raise ValueError('Only observational GET and HEAD requests are supported')
        args = ['/usr/bin/curl', '--silent', '--show-error', '--include', '--noproxy', '*',
                '--proto', '=http', '--connect-timeout', '3', '--max-time', str(MAX_SECONDS),
                '--max-filesize', str(MAX_BYTES)]
        if method == 'HEAD':
            args.append('--head')
        return args + ['--', url]
    return ['env', 'GIT_TERMINAL_PROMPT=0', 'GIT_CONFIG_NOSYSTEM=1', 'GIT_CONFIG_GLOBAL=/dev/null',
            'GIT_CONFIG_COUNT=0', '/usr/bin/git', '-c', 'http.proxy=', '-c', 'http.followRedirects=false',
            '-c', 'credential.helper=', '-c', 'protocol.allow=never', '-c', 'protocol.http.allow=always',
            '-c', 'http.lowSpeedLimit=1', '-c', f'http.lowSpeedTime={MAX_SECONDS}',
            'ls-remote', '--', url]


def probe(vm, code, timeout):
    """Return None for ordinary Bash; invalid requests never reach Docker."""
    from core.verifier_runtime import _trace
    try:
        argv = command(code)
    except (ValueError, TypeError) as exc:
        return _trace(f'Invalid service probe: {exc}', 126)
    if argv is None:
        return None
    if vm.closed or getattr(vm, 'suspended', False):
        return _trace('Actor runtime is unavailable; no service probe was executed', 125, infra_fail=True)
    getattr(vm.factory, 'guard', lambda: None)()
    started = time.monotonic()
    # Run outside any candidate repository, and do not pass a model-authored shell.
    result = vm.factory.docker.call('exec', '--workdir', '/', vm.name, *argv,
                                    timeout=min(max(1, int(timeout)), MAX_SECONDS) + 5, check=False)
    if result.returncode == 127 and argv[0] == '/usr/bin/curl':
        result = vm.factory.docker.call('exec', '--workdir', '/', vm.name, 'python3', '-c', HTTP_PYTHON,
                                        argv[-1], 'HEAD' if '--head' in argv else 'GET',
                                        timeout=min(max(1, int(timeout)), MAX_SECONDS) + 5, check=False)
    raw = (result.stdout or b'') + (result.stderr or b'')
    trace = _trace(raw[:MAX_BYTES].decode(errors='replace'), result.returncode)
    trace.secs = time.monotonic() - started
    return trace
