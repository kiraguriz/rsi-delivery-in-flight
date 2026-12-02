"""Offline inspection by default. Explicit --probe makes two bounded HTTP requests."""
import argparse
import getpass
import json
import os
from pathlib import Path
import time
import warnings

from .client import ClaudeClient, ClaudeError, load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--setup-key', action='store_true', help='Read a key privately in a terminal; no HTTP')
    parser.add_argument('--probe', action='store_true', help='One token-count plus one 1024-token generation')
    args = parser.parse_args()
    if args.setup_key and args.probe:
        parser.error('Set up a key and run a probe as separate steps')
    cfg = load_config()
    path = Path(cfg['key']['file']).expanduser()
    if args.setup_key:
        # Refuse getpass's visible fallback in non-interactive terminals.
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            value = getpass.getpass('Claude Platform API key (hidden): ').strip()
        if not value or any(c.isspace() for c in value):
            parser.error('Missing or malformed key')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(value + '\n')
        print('Private API key saved. No API request was made.')
    elif args.probe:
        # Needs a deliberately conservative full-context reserve although the
        # prompt is tiny. Unknown cost remains reserved; this command never retries
        # a crashed probe under the same run identity.
        client = ClaudeClient(run_id=f'claude-probe-{time.time_ns()}', line='codex',
                              budget_usd=1.1, max_requests=2, max_tokens=1001024, max_seconds=180)
        try:
            result = client.generate(messages=[{'role': 'user', 'content': 'Reply with exactly OK.'}],
                                     max_output_tokens=1024)
        except ClaudeError as exc:
            print(str(exc))
            return 1
        print(json.dumps(dict(text=result.text, receipt=result.receipt), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(dict(model=cfg['model'], base_url=cfg['base_url'], effort=cfg['effort'],
                              max_output_tokens=cfg['max_output_tokens'], profile_sha256=cfg['sha256'],
                              shared_budget_usd=cfg['budget']['ceiling_usd'],
                              key_env_present=bool(os.environ.get(cfg['key']['env'], '').strip()),
                              key_file_present=path.is_file(),
                              validation='offline only; no API calls or runtime writes'), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
