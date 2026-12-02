"""A completed Luna reply that carries an output item the run never offered ends only the attempt that got it
(set 2026-11-27, after leg 1 of e1-low-chess stopped in block 5; no score of the round had been read).

What happened: the upstream attaches a hosted `image_generation` tool to every Luna request, beside the three function
tools the run offers (program, done, stop). On chess-best-move, whose task is an image of a board, the Actor of
b05-sp-a1 used it once: the reply (HTTP 200, completed, usage booked) held an `image_generation_call` item and one
`program` call. The strict decoder (model_providers_v2.native_tools.decode) knows only function_call, message,
reasoning and compaction items and raised ToolProtocolError('unexpected response output item type'). That error was not
one of the known endings of rsi_ladder_v1_20261109.campaign, so campaign.unscored re-raised it: the group started
one more attempt and then none, the four in flight ran to their ends, and the leg ended with block 5 not whole.

What changes, in this process only:
  campaign.known_ending   that error (and only that text) is a known ending, `position_unoffered_item`: the attempt ends
                          where it is, as a known incomplete Luna reply already does (INTERRUPTED_KNOWN.json, graded as
                          is under the user's rule of 2026-11-04), and its group and block go on.

The reply is not decoded, executed, carried into the next request or resent. No request body, decoder, tool list,
delivery, score or condition of any other attempt changes; the locked endings keep their order (a lost request or a
Docker failure behind the same exception is still read as that).
"""
from model_providers_v2.native_tools import ToolProtocolError
from rsi_ladder_v1_20261109 import campaign

KIND = 'position_unoffered_item'
DETAIL = 'unexpected response output item type'
REASON = ('A completed Luna reply carried an output item of a type the run never offered (known result, usage '
          'booked); never decoded, executed, carried on or resent')
LOCKED = campaign.known_ending


def cause(exc):
    """The decoder's error behind an exception, through any wrapping, or None."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, ToolProtocolError) and str(exc) == DETAIL:
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def reply(exc):
    """The request id and the output item types of the reply the decoder refused, read from the frame that held it.
    Types only; no content of the reply is read."""
    found, tb = (None, []), exc.__traceback__
    while tb is not None:
        result = tb.tb_frame.f_locals.get('result')
        request, output = getattr(result, 'request_id', None), getattr(result, 'output', None)
        if isinstance(request, str) and isinstance(output, list):
            found = request, sorted({str(item.get('type')) for item in output if isinstance(item, dict)})
        tb = tb.tb_next
    return found


def known_ending(exc):
    """The locked known endings first; then the reply with an unoffered item, unless a locked unscored ending
    (a lost request, a Docker failure) is behind the same exception."""
    ending = LOCKED(exc)
    if ending is not None:
        return ending
    refused = cause(exc)
    if refused is None or campaign.lost_request(exc) is not None or campaign.docker_failure(exc) is not None:
        return None
    request, types = reply(refused)
    return dict(kind=KIND, request_ids=[request] if request else [], item_types=types)


def adopt():
    """Before a leg's first attempt."""
    campaign.KNOWN = dict(campaign.KNOWN, **{KIND: REASON})
    campaign.known_ending = known_ending


def adopted():
    return campaign.known_ending is known_ending and campaign.KNOWN.get(KIND) == REASON
