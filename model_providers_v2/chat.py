"""The OpenAI-compatible Chat Completions dialect, for later providers (Kimi, GLM, DeepSeek ...; rsi_share_v7/
SPEC.zh-CN.md A: "实现请求、回复、用量三方面的转换，并用假服务器测试。本轮不接真实服务").

body(): system + text history + user as chat messages, the output cap under the profile's field name, every
configured parameter, and temperature/top_p/seed only when the profile sends them.
read(): a chat.completion to the same Result as the Responses dialect (status completed, incomplete for a length
cut, failed otherwise); a provider's reasoning text (reasoning_content) is kept only in the receipt, never returned.
assemble(): streamed chunks to one chat.completion (as shared_nrp_v1_19/stream_worker.py).
exchange(): one request with the profile's 429 retries; no background mode, so a broken answer, a 5xx or a 408
is unknown. With no id to cancel, a stop (responses.Flight) ends only a rate-limit wait (not_sent, stopped).
"""
import copy
import time

from .http import Broken, NotSent
from .responses import Result, Stopped, _Run

PATH = '/chat/completions'


def messages(system, history, user):
    """Plain text messages; history is [{'role', 'content'}] with string contents."""
    out = [{'role': 'system', 'content': system}]
    for m in history or ():
        if m.get('role') not in ('user', 'assistant') or not isinstance(m.get('content'), str):
            raise ValueError('chat history must be text user/assistant messages')
        out.append({'role': m['role'], 'content': m['content']})
    out.append({'role': 'user', 'content': user})
    return out


def body(profile, chat_messages, *, seed=None, temperature=None, top_p=None):
    out = dict(model=profile.model, messages=list(chat_messages), n=1)
    out[profile.output_field] = profile.output_cap
    out.update(copy.deepcopy(profile.reasoning))
    out.update(copy.deepcopy(profile.params))
    if out.get('stream'):
        out.setdefault('stream_options', {'include_usage': True})
    if profile.send_temperature and temperature is not None:
        out['temperature'] = temperature
    if profile.send_top_p and top_p is not None and top_p >= 0:
        out['top_p'] = top_p
    if profile.send_seed and seed is not None:
        out['seed'] = seed
    return out


def read(profile, completion):
    if not isinstance(completion, dict):
        raise ValueError('not a chat completion')
    choices = completion.get('choices')
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError('a chat completion needs exactly one choice')
    message = choices[0].get('message') or {}
    text = message.get('content') or ''
    if not isinstance(text, str):
        raise ValueError('content is not text')
    finish = choices[0].get('finish_reason')
    status = ('completed' if finish == 'stop' else 'incomplete' if finish in profile.truncation_reasons
              else 'failed')
    return Result(id=completion.get('id'), status=status, model=completion.get('model') or '', text=text,
                  output=[{'type': 'message', 'role': 'assistant', 'content': text}],
                  incomplete_reason=finish if status == 'incomplete' else None,
                  error=None if status != 'failed' else {'finish_reason': finish}, usage=completion.get('usage'),
                  compaction_index=None, refusal=bool(message.get('refusal')))


def assemble(events):
    """Chunks of one streamed completion to a chat.completion; ValueError without a finish reason and usage."""
    head, content, reasoning, finish, usage = {}, [], [], None, None
    for chunk in events:
        if chunk.get('type') == '[DONE]':
            break
        if 'error' in chunk:
            raise ValueError('error event in stream')
        for key in ('id', 'model', 'created'):
            if key in chunk and key not in head:
                head[key] = chunk[key]
        if chunk.get('usage'):
            usage = chunk['usage']
        for choice in chunk.get('choices') or []:
            if choice.get('index', 0) != 0:
                raise ValueError('more than one choice')
            delta = choice.get('delta') or {}
            if isinstance(delta.get('content'), str):
                content.append(delta['content'])
            if isinstance(delta.get('reasoning_content'), str):
                reasoning.append(delta['reasoning_content'])
            if choice.get('finish_reason'):
                finish = choice['finish_reason']
    if finish is None or usage is None:
        raise ValueError('stream ended without a finish reason or usage')
    message = {'role': 'assistant', 'content': ''.join(content)}
    if reasoning:
        message['reasoning_content'] = ''.join(reasoning)
    return dict(head, object='chat.completion', usage=usage,
                choices=[{'index': 0, 'message': message, 'finish_reason': finish}])


def exchange(client, profile, request_body, *, record, sleep=time.sleep, clock=time.monotonic, flight=None):
    run = _Run(client, profile, record, sleep, clock, flight)
    streaming = bool(request_body.get('stream'))
    try:
        reply, started = run.accepted('create', 'POST', PATH, request_body, stream=streaming,
                                      timeout=profile.request_deadline_seconds if not streaming else None)
    except Stopped as exc:
        return run.done('not_sent', reason=str(exc), stopped=True)
    except NotSent as exc:
        return run.done('not_sent', reason=str(exc))
    except Broken as exc:
        return run.done('unknown', reason=f'no answer: {exc}')
    if reply.status != 200:
        return run.refused('create', reply)     # records the last 429 once; a 5xx or 408 is unknown
    if hasattr(reply, 'events'):
        try:
            completion = assemble(list(reply.events()))
        except (Broken, ValueError) as exc:
            run.record('create', outcome='broken', status=200, error=str(exc))
            return run.done('unknown', reason=f'the stream broke: {exc}')
        finally:
            reply.close()
    else:
        completion = reply.body
    run.record('create', outcome='answered', status=200, elapsed=round(run.clock() - started, 3))
    if not isinstance(completion, dict):
        return run.done('unknown', reason='a 200 answer that is not a completion')
    return run.done('known', response=completion, response_id=completion.get('id'))
