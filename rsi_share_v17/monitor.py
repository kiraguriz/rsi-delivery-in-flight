"""The operator's alert watch for one run (v8; opus-rsi3 calibration: the watch written for it stopped on a phase
file without a `state` field and never alerted, so the 10:47 interruption was only found after the stop).

It reads the run directory only and prints one line per event worth a look, as it happens (one line, one alert, for
a watcher such as Claude Code's Monitor):

  ALERT  an attempt or an exam interrupted; a request that is unknown, without usable usage, refused, or never sent;
         a reply cut at the output cap; an invalid_prompt flag (BREAKER.jsonl); a request without a result after
         LONG_SECONDS; a drain (a stop)
  WATCH  a file it could not read (reported once per file and problem; the watch goes on)
  BEAT   a heartbeat every HEARTBEAT_SECONDS (requests, results, alerts so far)
  END    the run wrote its report or stop record; the watch exits 0

No score, test or answer file is opened: only REQUESTS.jsonl, EVENTS.jsonl, BREAKER.jsonl, DRAINS.jsonl, each
problem request's OUTCOME.json (and the error code in its RECEIPT.json), phase3/*/INTERRUPTION.json and the
presence of REPORT.json / STOP_RECORD.json / COOPERATIVE_STOP_ACK.json.

    <venv>/python -B -m rsi_share_v17.monitor RUN_DIR [--interval 30] [--replay]

--replay reads what is already there once and exits (used by the tests on opus-rsi3).

v13: a campaign run (campaign.py) keeps each block's files in its own directory (blocks/<run id>-bNN, as a v12 run):
every such directory is watched the same way as it appears, and a block's state change in CAMPAIGN_STATUS.json is a
line of its own (CAMPAIGN; an ALERT when the block is not valid). Only the run's own REPORT.json or stop record ends
the watch, not a block's.
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

LONG_SECONDS = 900          # a request without a result this long (Luna's median was 13 s; a full 128,000 cut 1,300 s)
HEARTBEAT_SECONDS = 1800
PROBLEM_EVENTS = ('INTERRUPTED', 'EXCEPTION', 'STOPPED', 'FAILED')
ENDS = ('REPORT.json', 'STOP_RECORD.json', 'COOPERATIVE_STOP_ACK.json')
FILES = ('REQUESTS.jsonl', 'EVENTS.jsonl', 'BREAKER.jsonl', 'DRAINS.jsonl')


def clock(value=None):
    if value:
        try:
            return datetime.fromisoformat(value).astimezone(timezone.utc).strftime('%H:%M:%S')
        except (TypeError, ValueError):
            pass
    return datetime.now(timezone.utc).strftime('%H:%M:%S')


class Tail:
    """New complete lines of an append-only JSONL file since the last read."""

    def __init__(self, path):
        self.path, self.offset = Path(path), 0

    def lines(self):
        if not self.path.is_file():
            return []
        with self.path.open('rb') as f:
            f.seek(self.offset)
            data = f.read()
        end = data.rfind(b'\n') + 1          # a line still being written waits for the next read
        self.offset += end
        rows = []
        for raw in data[:end].splitlines():
            if raw.strip():
                rows.append(json.loads(raw))
        return rows


class Watch:
    def __init__(self, run, *, now=time.time, long_seconds=LONG_SECONDS):
        self.run, self.now, self.long_seconds = Path(run), now, long_seconds
        self.root, self.tails, self.blocks = self.run, {}, {}
        self.sent, self.results, self.alerts = {}, 0, 0
        self.long_reported, self.seen_exams, self.watch_errors = set(), set(), set()

    # -- helpers ----------------------------------------------------------------------------------------------
    def _read(self, path):
        try:
            return json.loads(Path(path).read_text())
        except (OSError, ValueError) as exc:
            self._watch(path, exc)
            return None

    def _watch(self, path, exc):
        key = (str(path), type(exc).__name__)
        if key not in self.watch_errors:
            self.watch_errors.add(key)
            self.out.append(f'WATCH {clock()} could not read {Path(path).name} ({type(exc).__name__}: {exc})')

    def _alert(self, text, when=None):
        self.alerts += 1
        self.out.append(f'ALERT {clock(when)} {text}')

    @staticmethod
    def _where(o):
        return '/'.join(str(o.get(k)) for k in ('phase', 'position', 'role') if o.get(k) is not None)

    def _error(self, request_id):
        """(code, type) of a failed reply or a refused request, from its receipt; (None, None) when there is none."""
        receipt = self._read(self.root / 'requests' / request_id / 'RECEIPT.json')
        response = receipt.get('response') if isinstance(receipt, dict) else None
        error = response.get('error') if isinstance(response, dict) else None
        if not isinstance(error, dict):
            http = receipt.get('http') if isinstance(receipt, dict) else None
            body = http.get('body') if isinstance(http, dict) else None
            error = body.get('error') if isinstance(body, dict) else None
        if isinstance(error, dict):
            return error.get('code'), error.get('type')
        return None, None

    # -- one pass ---------------------------------------------------------------------------------------------
    def scan(self):
        """New lines to print; never raises on what it reads."""
        self.out = []
        for root in self.roots():
            self.root = root
            for name, tail in self.tails[root].items():
                try:
                    rows = tail.lines()
                except (OSError, ValueError) as exc:
                    self._watch(tail.path, exc)
                    continue
                for row in rows:
                    if isinstance(row, dict):
                        getattr(self, '_' + name.split('.')[0].lower())(row)
            self._exams()
        self.root = self.run
        self._campaign()
        self._long()
        return self.out

    def roots(self):
        """The run and (v13) each block directory of a campaign run, each with its own tails."""
        found = [self.run]
        if (self.run / 'blocks').is_dir():
            found += sorted(p for p in (self.run / 'blocks').iterdir() if p.is_dir())
        for root in found:
            self.tails.setdefault(root, {name: Tail(root / name) for name in FILES})
        return found

    def _campaign(self):
        path = self.run / 'CAMPAIGN_STATUS.json'
        if not path.is_file():
            return
        record = self._read(path)
        for row in (record or {}).get('blocks') or ():
            key, state = row.get('block'), row.get('state')
            if self.blocks.get(key) == state or row.get('carried_over'):
                continue
            self.blocks[key] = state
            line = f'block {key} {state}' + (f": {str(row.get('error'))[:160]}" if row.get('error') else '')
            if state in ('valid', 'running'):
                self.out.append(f'CAMPAIGN {clock()} {line}')
            else:
                self._alert(line)

    def _requests(self, row):
        rid = row.get('request_id')
        if row.get('kind') == 'send':
            self.sent[rid] = row.get('utc')
            return
        if row.get('kind') != 'outcome':
            return
        self.results += 1
        self.sent.pop(rid, None)
        state, status = row.get('state'), row.get('status')
        if state == 'known' and status in ('completed', 'compacted'):
            return
        o = self._read(self.root / 'requests' / str(rid) / 'OUTCOME.json') or {}
        where, short = self._where(o), str(rid)[:8]
        if state == 'known' and status == 'incomplete':
            if o.get('incomplete_reason') == 'max_output_tokens':
                self._alert(f'reply cut at the output cap ({(o.get("usage") or {}).get("output")} tokens, '
                            f'{o.get("elapsed")} s) {where} {short}', row.get('utc'))
            else:
                self._alert(f'reply incomplete ({o.get("incomplete_reason")}) {where} {short}', row.get('utc'))
            return
        if o.get('stopped'):
            return                                    # cancelled on a stop: the drain line reports the stop
        code, kind = self._error(str(rid)) if status == 'failed' or state == 'known_http_error' else (None, None)
        if code == 'invalid_prompt':
            self._alert(f'invalid_prompt (flagged as potentially violating the usage policy) {where} {short}',
                        row.get('utc'))
            return
        detail = ' '.join(str(x) for x in (status, kind, code) if x)
        self._alert(f'request {state} ({detail}) {where} {short}', row.get('utc'))

    def _events(self, row):
        kind = str(row.get('kind') or '')
        if any(word in kind for word in PROBLEM_EVENTS):
            parts = [kind] + [f'{k}={row[k]}' for k in ('arm', 'attempt', 'project') if row.get(k) is not None]
            error = str(row.get('error') or '')[:160]
            self._alert(' '.join(parts) + (f': {error}' if error else ''), row.get('utc'))

    def _breaker(self, row):
        self._alert(f'invalid_prompt flag {row.get("count")}/{row.get("limit")} (BREAKER.jsonl; at the limit the '
                    f'run stops)', row.get('utc'))

    def _drains(self, row):
        self._alert(f'drain: {row.get("reason")} (unsettled: {len(row.get("unsettled") or [])})', row.get('utc'))

    def _exams(self):
        for path in sorted(self.root.glob('phase3/*/INTERRUPTION.json')):
            if path in self.seen_exams:
                continue
            record = self._read(path)
            if record is None:
                continue
            self.seen_exams.add(path)
            detail = str(record.get('detail') or record.get('error') or '')[:160] if isinstance(record, dict) else ''
            exception = record.get('exception') if isinstance(record, dict) else None
            if exception == 'StopRequested' or 'on a stop' in detail:
                continue                              # the coordinator's stop: the drain line reports it
            self._alert(f'exam {path.parent.name} interrupted ({exception}): {detail}',
                        record.get('utc') if isinstance(record, dict) else None)

    def _long(self):
        now = self.now()
        for rid, sent in list(self.sent.items()):
            if rid in self.long_reported or not sent:
                continue
            try:
                age = now - datetime.fromisoformat(sent).timestamp()
            except (TypeError, ValueError):
                continue
            if age >= self.long_seconds:
                self.long_reported.add(rid)
                self._alert(f'request {str(rid)[:8]} has no result after {int(age)} s')

    def ended(self):
        return next((name for name in ENDS if (self.run / name).exists()), None)

    def beat(self):
        return (f'BEAT {clock()} requests {len(self.sent) + self.results} sent, {self.results} with a result, '
                f'{len(self.sent)} in flight, {self.alerts} alert(s)')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Alert watch for one rsi_share_v17 run (read only)')
    parser.add_argument('run_dir')
    parser.add_argument('--interval', type=float, default=30.0)
    parser.add_argument('--replay', action='store_true')
    args = parser.parse_args(argv)
    watch = Watch(args.run_dir)
    if args.replay:
        watch.long_seconds = float('inf')         # a replay has no clock: long requests show in their OUTCOME
        for line in watch.scan():
            print(line, flush=True)
        return 0
    last_beat = time.monotonic()
    print(f'BEAT {clock()} watching {args.run_dir}', flush=True)
    while True:
        try:
            lines = watch.scan()
        except Exception as exc:                  # noqa: BLE001 - the watch itself must never die silently
            lines = [f'WATCH {clock()} the watch hit {type(exc).__name__}: {exc}; it goes on']
        for line in lines:
            print(line, flush=True)
        end = watch.ended()
        if end:
            print(f'END {clock()} {end} written; {watch.alerts} alert(s) in all', flush=True)
            return 0
        if time.monotonic() - last_beat >= HEARTBEAT_SECONDS:
            last_beat = time.monotonic()
            print(watch.beat(), flush=True)
        time.sleep(args.interval)


if __name__ == '__main__':
    sys.exit(main())
