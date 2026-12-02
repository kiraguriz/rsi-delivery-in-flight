"""A short live probe of GPT-6 Luna before any v7 run (SPEC.zh-CN.md G). PREPARED, NOT RUN: running it calls the real
OpenAI API and needs the user's separate approval, given on the command line in their own words.

It checks what the official pages leave open and what the v7 transport assumes (README.zh-CN.md lists each):
  A1 every request parameter is accepted (background, stream, store=false, include, reasoning high,
     max_output_tokens 128000); the reply's model starts with gpt-6-luna; the effective reasoning settings the
     response reports (reasoning.effort, reasoning.context);
  A2 stream event names, sequence_number on events, keepalive events without one;
  A3 usage field names, and whether a cache write is reported (input_tokens_details.cache_write_tokens);
  A3b what the cache-write count means, for the profile's usage.cache_write_in_input (which must be set before the
     freeze): the same long prefix twice; if a call's cached + written tokens exceed its input_tokens, writes are
     counted apart (false); if the call that wrote the cache reports about the same input_tokens as the call that
     read it, writes are inside input (true); else unknown. The second of the two also serves A9;
  A4 output items go back as input verbatim with store=false (encrypted reasoning carried), and a plain assistant
     text message is accepted as input;
  A5 server compaction works on Luna (a low threshold, 1000): the item's type string and fields, where it sits in
     the output, whether an input already over the threshold is compacted before sampling, the usage of that turn,
     and a next turn sent as [the pinned task, the compaction item and what follows] is accepted;
  A6 /responses/compact (the default compaction): the output window's shape, usage and model field, and a turn sent
     with that window; the window's characters against the input tokens that turn reports, to calibrate the
     transport's 4-characters-per-token estimate for encrypted items (no extra request);
  A7 background + stream: a stream closed early resumes with GET ?stream=true&starting_after=N; polling GET with
     include[]=reasoning.encrypted_content returns the terminal response with its encrypted items;
  A8 cancel returns a terminal state ('cancelled') and whether it carries usage;
  A9 the incomplete reason string for a reply cut at max_output_tokens (max_output_tokens 64 on A3b's second call);
  A10 generation speed at reasoning effort high (output tokens per second);
  A11 (optional, --retention) whether a finished store=false background response can still be read after 11 minutes;
  A12 reasoning.context: whether {"context": "all_turns"} is accepted on a second turn with replayed items, and the
      effective mode the response reports (the official reasoning guide lists all_turns for GPT-5.6 and GPT-6.1
      Sol, not for Luna; the Luna profile leaves it to the model's default until this says otherwise).

Budget, a hard bound checked before every request (the probe stops, never exceeds): at most 15 POST requests
(creates, compact, cancels; one POST is always kept for cancelling a request in flight), 80 GET requests, 400,000
tokens (each request reserves its input estimate plus its full output cap before it is sent; a request without a
known result stays at its reservation), 30 minutes (45 with --retention), each request at most 300 s of generation.
If the probe stops for any reason, a background response still in flight is cancelled and booked. At the frozen
prices this is at most about $0.20. No container, VM, coordinator or other route is touched. Records go to a new
directory under the runtime disk, with the key redacted.

    <venv>/python -B -m rsi_share_v15.live_probe                     # prints this plan; calls nothing
    <venv>/python -B -m rsi_share_v15.live_probe --run OUTPUT_NAME --approved "<the user's words>" [--retention]
"""
import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

from model_providers_v2 import load_key, redact, responses
from model_providers_v2 import usage as usage_rules
from model_providers_v2.http import Broken, Client, NotSent
from rsiagent_return_v3.records import claim, event, utc
from . import protocol

BUDGET = dict(posts=15, gets=80, tokens=400_000, seconds=1800, retention_seconds=900, request_seconds=300)
FILLER = '\n'.join(f'Line {i}: the quick brown fox counts {i} pebbles beside river number {i % 17}.'
                   for i in range(1, 260))          # about 4,000 tokens of plain, original filler text


class OverBudget(RuntimeError):
    pass


class Counted:
    """The HTTP client with the probe's budget checked before every request, including the dialect's own resume,
    poll and cancel requests."""

    def __init__(self, probe, client):
        self.probe, self.client = probe, client

    def call(self, method, path, body=None, *, timeout, stream=False):
        self.probe.allow(method, cancel=path.endswith('/cancel'))
        return self.client.call(method, path, body, timeout=timeout, stream=stream)


class Probe:
    def __init__(self, output, key, *, retention=False, profile=None, opener=None, sleep=time.sleep):
        self.base_profile = profile or protocol.PROFILE
        self.output, self.key, self.sleep = Path(output), key, sleep
        self.client = Counted(self, Client(self.base_profile.base_url, key, opener=opener))
        self.posts = self.gets = self.tokens = 0
        self.started = time.monotonic()
        self.limit = BUDGET['seconds'] + (BUDGET['retention_seconds'] if retention else 0)
        self.results, self.inflight = {}, {}

    # -- budget and records ---------------------------------------------------------------------------------
    @property
    def profile(self):
        """The Luna profile with a short generation deadline, never past the probe's own time budget."""
        left = max(1.0, self.limit - (time.monotonic() - self.started))
        seconds = min(BUDGET['request_seconds'], left)
        return dataclasses.replace(self.base_profile, request_deadline_seconds=seconds,
                                   retry_wait_total_seconds=min(120.0, left))

    def allow(self, method, cancel=False):
        if not cancel and time.monotonic() - self.started > self.limit:
            raise OverBudget('time budget reached')
        if method == 'POST':
            kept = 0 if cancel else 1                 # one POST stays free to cancel a request in flight
            if self.posts + 1 + kept > BUDGET['posts']:
                raise OverBudget('request budget reached')
            self.posts += 1
        else:
            if self.gets + 1 > BUDGET['gets']:
                raise OverBudget('GET budget reached')
            self.gets += 1

    def reserve(self, body):
        """Input estimate (characters / 2, a generous bound) plus the full output cap, before the request."""
        tokens = len(json.dumps(body, ensure_ascii=False)) // 2 + int(body.get('max_output_tokens') or 0)
        if self.tokens + tokens > BUDGET['tokens']:
            raise OverBudget('token budget reached')
        return tokens

    def book(self, usage, reserved):
        try:
            common = usage_rules.normalize(usage, self.base_profile.usage, strict=False)
            self.tokens += common['input'] + common['output']
            return common
        except usage_rules.UsageError:
            self.tokens += reserved
            return None

    def log(self, kind, **fields):
        event(self.output / 'PROBE_LOG.jsonl', kind, **redact(fields, self.key))

    def keep(self, name, value):
        claim(self.output / 'receipts' / f'{name}.json', redact(value, self.key))

    def call(self, method, path, body=None, *, stream=False, timeout=120.0):
        try:
            return self.client.call(method, path, body, timeout=timeout, stream=stream)
        except (NotSent, Broken) as exc:
            self.log('http_failure', method=method, path=path, error=str(exc))
            return None

    def send(self, name, body):
        """One create through the dialect's own exchange (background + stream, resume, poll, cancel)."""
        reserved = self.reserve(body)

        def record(kind, **fields):
            if fields.get('response_id'):
                self.inflight[fields['response_id']] = reserved
            self.log(f'{name}.{kind}', **fields)
        started = time.monotonic()
        done = responses.exchange(self.client, self.profile, body, record=record, sleep=self.sleep)
        if done.response_id and done.state == 'known':
            self.inflight.pop(done.response_id, None)
        usage = (done.response or {}).get('usage') if done.state == 'known' else None
        common = self.book(usage, reserved)
        self.keep(name, dict(state=done.state, recovered=done.recovered, reason=done.reason, response=done.response,
                             http=done.reply.record() if done.reply else None, stream=done.stream, usage=common))
        return done, common, time.monotonic() - started

    def body(self, items, **changes):
        out = responses.body(self.profile, 'You are a careful assistant. Answer briefly.', items)
        out.pop('context_management', None)          # only A5 asks for server compaction
        out['safety_identifier'] = protocol.SAFETY_IDENTIFIER
        out.update(changes)
        return out

    def note(self, key, **found):
        self.results[key] = found
        self.log('result', key=key, **found)

    def cancel_inflight(self):
        """On any stop: cancel what is still running and book it (its usage, else its reservation)."""
        for response_id, reserved in list(self.inflight.items()):
            reply = self.call('POST', f'/responses/{response_id}/cancel')
            body = getattr(reply, 'body', None) or {}
            self.book(body.get('usage'), reserved)
            self.log('cancelled_on_stop', response_id=response_id, http=getattr(reply, 'status', None),
                     status=body.get('status'))
            self.inflight.pop(response_id, None)

    # -- probes ---------------------------------------------------------------------------------------------
    def a1_a2_a3_parameters(self):
        user = responses.message('user', 'Reply with the single word: ready.')
        done, common, _ = self.send('a1_parameters', self.body([user]))
        response = done.response or {}
        read = responses.read(self.profile, response) if done.state == 'known' else None
        self.note('A1', accepted=done.state == 'known', state=done.state, http=done.reply and done.reply.status,
                  model=response.get('model'), prefix_ok=bool(read and read.model.startswith(self.profile.model_prefix)),
                  status=response.get('status'), effective_reasoning=response.get('reasoning'))
        self.note('A2', event_kinds=done.stream.get('kinds'), last_sequence=done.last_sequence,
                  keepalives=done.stream.get('kinds', {}).get('keepalive', 0))
        raw = response.get('usage') or {}
        self.note('A3', usage_keys=sorted(raw), input_details=sorted((raw.get('input_tokens_details') or {})),
                  output_details=sorted((raw.get('output_tokens_details') or {})),
                  cache_write_reported='cache_write_tokens' in (raw.get('input_tokens_details') or {}),
                  common=common, output_item_types=[i.get('type') for i in response.get('output') or []],
                  reasoning_encrypted=any(i.get('type') == 'reasoning' and i.get('encrypted_content')
                                          for i in response.get('output') or []))
        return user, response

    def a3b_cache_write_and_a9_incomplete(self):
        prefix = responses.message('user', 'Read this list, then answer the question after it.\n' + FILLER)
        rows = []
        asks = (('How many lines are there? Number only.', 2_000),
                ('List the numbers from 1 to 500, separated by spaces.', 64))   # the second is also cut (A9)
        for n, (question, cap) in enumerate(asks):
            done, common, _ = self.send(f'a3b_cache_{n + 1}', self.body(
                [prefix, responses.message('user', question)], max_output_tokens=cap))
            raw = (done.response or {}).get('usage') or {}
            details = raw.get('input_tokens_details') or {}
            rows.append(dict(state=done.state, input=raw.get('input_tokens'), cached=details.get('cached_tokens'),
                             written=details.get('cache_write_tokens')))
        response = done.response or {}
        self.note('A9', state=done.state, status=response.get('status'),
                  incomplete_details=response.get('incomplete_details'))
        fits = [r['input'] is not None and (r['cached'] or 0) + (r['written'] or 0) <= r['input'] for r in rows]
        wrote = next((r for r in rows if r['written']), None)
        read = next((r for r in rows if r['cached'] and r is not wrote), None)
        if not all(fits):
            suggested = False
        elif wrote and read and wrote['input'] is not None and read['input'] is not None \
                and abs(wrote['input'] - read['input']) <= 0.1 * wrote['written']:
            suggested = True
        else:
            suggested = 'unknown'
        self.note('A3b', rows=rows, cached_plus_written_within_input=fits, cache_write_in_input=suggested,
                  reading={True: 'cache writes are inside input_tokens', False: 'cache writes are counted apart',
                           'unknown': 'not decided by these two calls'}[suggested])

    def a4_carry(self, user, first):
        items = [user] + [i for i in first.get('output') or [] if responses.carriable(i)]
        follow = responses.message('user', 'Now reply with the single word: again.')
        done, _, _ = self.send('a4_items_verbatim', self.body(items + [follow], max_output_tokens=2_000))
        text = responses.read(self.profile, first).text if first else ''
        plain = [user, responses.message('assistant', text or 'ready'), follow]
        plain_done, _, _ = self.send('a4_plain_assistant_text', self.body(plain, max_output_tokens=2_000))
        self.note('A4', items_verbatim_accepted=done.state == 'known', items_state=done.state,
                  items_http=done.reply and done.reply.status, plain_text_accepted=plain_done.state == 'known',
                  plain_http=plain_done.reply and plain_done.reply.status)
        return items, follow, done.response or {}

    def a12_reasoning_context(self, items, follow, second):
        replay = items + [follow] + [i for i in second.get('output') or [] if responses.carriable(i)]
        replay.append(responses.message('user', 'Reply with the single word: third.'))
        body = self.body(replay, max_output_tokens=2_000)
        body['reasoning'] = dict(body.get('reasoning') or {}, context='all_turns')
        done, _, _ = self.send('a12_all_turns', body)
        response = done.response or {}
        self.note('A12', all_turns_accepted=done.state == 'known', state=done.state,
                  http=done.reply and done.reply.status, effective_reasoning=response.get('reasoning'),
                  default_seen_in_A1=(self.results.get('A1') or {}).get('effective_reasoning'))

    def a5_server_compaction(self):
        task = responses.message('user', 'Here is a long list. After reading it, reply with the number of the last '
                                         'line only.\n' + FILLER)
        body = self.body([task], max_output_tokens=4_000,
                         context_management=[{'type': 'compaction', 'compact_threshold': 1000}])
        done, common, _ = self.send('a5_server_compaction', body)
        response = done.response or {}
        output = response.get('output') or []
        kinds = [i.get('type') for i in output]
        compaction = [i for i in output if 'compact' in str(i.get('type'))]
        found = dict(state=done.state, http=done.reply and done.reply.status, output_item_types=kinds,
                     compaction_item_fields=sorted(compaction[0]) if compaction else None,
                     compaction_type=compaction[0].get('type') if compaction else None,
                     compaction_first=bool(kinds) and 'compact' in str(kinds[0]),
                     compacted_input_over_threshold=bool(compaction), usage=common,
                     usage_raw_keys=sorted(response.get('usage') or {}))
        if compaction:
            index = kinds.index(compaction[-1].get('type'))
            items = [task] + [i for i in output[index:] if responses.carriable(i)]
            items.append(responses.message('user', 'Reply with the single word: continued.'))
            follow, _, _ = self.send('a5_after_compaction', self.body(items, max_output_tokens=2_000))
            found.update(pinned_next_turn_accepted=follow.state == 'known',
                         next_http=follow.reply and follow.reply.status)
        self.note('A5', **found)

    def a6_compact_endpoint(self):
        window = [responses.message('user', 'Remember this list.\n' + FILLER[:6000]),
                  responses.message('assistant', 'I have read the list.')]
        body = responses.compact_body(self.profile, window)
        reserved = self.reserve(dict(body, max_output_tokens=8_000))
        done = responses.compact(self.client, self.profile, body, sleep=self.sleep,
                                 record=lambda kind, **fields: self.log(f'a6_compact.{kind}', **fields))
        response = done.response or {}
        common = self.book(response.get('usage') if done.state == 'known' else None, reserved)
        self.keep('a6_compact', dict(state=done.state, reason=done.reason, response=response, usage=common,
                                     http=done.reply.record() if done.reply else None))
        output = response.get('output') or []
        found = dict(state=done.state, http=done.reply and done.reply.status, top_keys=sorted(response),
                     model=response.get('model'), window_item_types=[i.get('type') for i in output], usage=common)
        if done.state == 'known':
            items = [window[0]] + output + [responses.message('user', 'Reply with the single word: windowed.')]
            body = self.body(items, max_output_tokens=2_000)
            follow, follow_usage, _ = self.send('a6_after_window', body)
            found.update(window_turn_accepted=follow.state == 'known', next_http=follow.reply and follow.reply.status)
            window_chars = sum(len(i.get('encrypted_content') or json.dumps(i)) for i in output)
            text_chars = len(body['instructions']) + sum(len(i['content']) for i in items
                                                         if isinstance(i.get('content'), str))
            reported = (follow_usage or {}).get('input')
            found.update(window_chars=window_chars, other_text_chars=text_chars, reported_input_tokens=reported,
                         window_chars_per_token=(round(window_chars / (reported - text_chars / 4), 2)
                                                 if reported and reported > text_chars / 4 else None),
                         note='transport assumes 4 characters per token for encrypted items; text taken at 4 too')
        self.note('A6', **found)

    def a7_resume_and_poll(self):
        body = self.body([responses.message('user', 'Count from 1 to 400, one number per line, nothing else.')],
                         max_output_tokens=8_000)
        reserved = self.reserve(body)
        stream = self.call('POST', responses.CREATE, body, timeout=120.0, stream=True)
        events = responses.Events()
        if stream is None or not hasattr(stream, 'events'):
            self.tokens += reserved                         # no known result: stays at its reservation
            self.note('A7', create_http=getattr(stream, 'status', None), resumed=False)
            return
        try:
            for item in stream.events():
                events.feed(item)
                if events.response_id:
                    self.inflight[events.response_id] = reserved
                if events.count >= 12 or events.terminal is not None:
                    break
        except Broken:
            pass
        finally:
            stream.close()                                 # close early on purpose
        found = dict(response_id=bool(events.response_id), closed_after_events=events.count,
                     cursor=events.last_sequence, finished_before_close=events.terminal is not None)
        if events.response_id and events.terminal is None:
            resumed = self.call('GET', f'/responses/{events.response_id}?stream=true&starting_after='
                                       f'{events.last_sequence}', stream=True)
            if resumed is not None and hasattr(resumed, 'events'):
                try:
                    for item in resumed.events():
                        events.feed(item)
                        if events.terminal is not None:
                            break
                except Broken:
                    pass
                finally:
                    resumed.close()
            found.update(resume_http=getattr(resumed, 'status', None), resumed_to_terminal=events.terminal is not None,
                         resume_kinds=dict(events.kinds))
        polled_body = {}
        if events.response_id:
            polled = self.call('GET', f'/responses/{events.response_id}?{self.profile.poll_query}')
            polled_body = getattr(polled, 'body', None) or {}
            found.update(poll_http=getattr(polled, 'status', None), poll_status=polled_body.get('status'),
                         poll_has_output=bool(polled_body.get('output')),
                         poll_reasoning_encrypted=any(i.get('type') == 'reasoning' and i.get('encrypted_content')
                                                      for i in polled_body.get('output') or []))
        finished = events.terminal is not None or polled_body.get('status') in responses.TERMINAL
        if finished and events.response_id:
            self.inflight.pop(events.response_id, None)
            self.book(polled_body.get('usage') or (events.terminal or {}).get('usage'), reserved)
        self.keep('a7_resume_and_poll', dict(stream=events.record(), polled=polled_body))
        self.note('A7', **found)

    def a8_cancel(self):
        body = self.body([responses.message('user', 'Write a very long, detailed story of at least 6000 words.')],
                         max_output_tokens=12_000, stream=False)
        reserved = self.reserve(body)
        created = self.call('POST', responses.CREATE, body, timeout=120.0)
        created_body = getattr(created, 'body', None) or {}
        response_id = created_body.get('id')
        found = dict(create_http=getattr(created, 'status', None), create_status=created_body.get('status'))
        if not response_id:
            self.tokens += reserved
        else:
            self.inflight[response_id] = reserved
            self.sleep(3)
            cancelled = self.call('POST', f'/responses/{response_id}/cancel')
            body_ = getattr(cancelled, 'body', None) or {}
            found.update(cancel_http=getattr(cancelled, 'status', None), status=body_.get('status'),
                         usage_present=bool(body_.get('usage')), usage=body_.get('usage'))
            if body_.get('status') in responses.TERMINAL:
                self.inflight.pop(response_id, None)
                self.book(body_.get('usage'), reserved)
            self.keep('a8_cancel', dict(created=created_body, cancelled=body_))
        self.note('A8', **found)

    def a10_speed(self):
        body = self.body([responses.message('user', 'Write an original essay of about 1500 words on how rivers shape '
                                                    'the towns built beside them.')], max_output_tokens=8_000)
        done, common, seconds = self.send('a10_speed', body)
        output = (common or {}).get('output')
        self.note('A10', state=done.state, seconds=round(seconds, 2), output_tokens=output,
                  reasoning_tokens=(common or {}).get('reasoning'),
                  output_tokens_per_second=round(output / seconds, 1) if output and seconds else None,
                  note='includes queueing and reasoning time; background mode adds time to first token')

    def a11_retention(self, response_id):
        self.sleep(660)
        polled = self.call('GET', f'/responses/{response_id}')
        self.note('A11', http=getattr(polled, 'status', None),
                  status=(getattr(polled, 'body', None) or {}).get('status'))

    def run(self, retention=False):
        try:
            user, first = self.a1_a2_a3_parameters()
            items, follow, second = self.a4_carry(user, first)
            self.a12_reasoning_context(items, follow, second)
            for step in (self.a3b_cache_write_and_a9_incomplete, self.a5_server_compaction,
                         self.a6_compact_endpoint, self.a7_resume_and_poll, self.a8_cancel, self.a10_speed):
                step()
            if retention and first.get('id'):
                self.a11_retention(first['id'])
        except OverBudget as exc:
            self.results['stopped'] = str(exc)
        finally:
            self.cancel_inflight()
        summary = dict(utc=utc(), results=self.results, budget=BUDGET, used=dict(
            posts=self.posts, gets=self.gets, tokens=self.tokens, seconds=round(time.monotonic() - self.started, 1)),
            profile=self.base_profile.summary())
        claim(self.output / 'PROBE_RESULTS.json', redact(summary, self.key))
        return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description='Live probe of the provider profile; prints the plan unless --run')
    parser.add_argument('--run', metavar='OUTPUT_NAME', help='a new directory name under the runtime disk')
    parser.add_argument('--approved', help="the user's own words approving this probe")
    parser.add_argument('--retention', action='store_true')
    args = parser.parse_args(argv)
    if not args.run:
        print(__doc__)
        return 0
    if not args.approved or not args.approved.strip():
        raise SystemExit('The probe calls the real API: give the user\'s approval with --approved "<their words>"')
    output = protocol.BASE / args.run
    if output.exists() or '/' in args.run:
        raise SystemExit('Use a new output name under the runtime disk')
    claim(output / 'APPROVAL.json', dict(utc=utc(), user_message=args.approved, budget=BUDGET,
                                         profile=protocol.PROFILE.summary(), retention=args.retention))
    summary = Probe(output, load_key(protocol.PROFILE), retention=args.retention).run(args.retention)
    print(json.dumps(summary['used'], ensure_ascii=False))
    print(f'Results: {output / "PROBE_RESULTS.json"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
