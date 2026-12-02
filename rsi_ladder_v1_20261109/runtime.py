"""The ladder's runtime: opus-live-round1's (four positions at once in an 8 GiB VM), plus what the original needs.

  practice containers   a container of a practice role (practice, curriculum, writer) is created and leased exactly
                        as an Actor's, then loses the target's own inputs and the grader paths
                        (rsi_share_v33.tb2.prepare_practice); a branch restored from its snapshot keeps its files
  every role's lane     a position's or a phase's requests go to the provider of their role
                        (rsi_original_v1_20261109.routing.Routed: Verifier and Curriculum to Haiku, the rest to Luna)
  one Luna client       rsi_ours_v1_20261109.sending.Luna: the cell's effort, the writer at high, our stop tool only on
                        our own attempts

Nothing here has run against Docker or a provider yet; the zero-model preflight exercises the containers and the
technical gate the clients before the first position.
"""
from pathlib import Path
import time

from opus_git_live_v2_20261103.runtime import Factory as LiveFactory
from opus_git_stagger_v1_20261103 import verifier_cap
from opus_hard_screen_v7_20261104.cpa_refusal import CombinedBudget, LedgerProxy, RecordedOpener, hybrid
from opus_live_round_v1_20261109 import protocol as live
from opus_live_round_v1_20261109.runtime import Runtime as LiveRuntime
from opus_transfer_hybrid_20261102.runtime import Docker
from rsi_original_v1_20261109 import routing
from rsi_ours_v1_20261109 import sending
from rsi_share_v33 import lanes, tb2


class Factory(LiveFactory):
    def create(self, image, *, role='actor', restoring=False, **kwargs):
        if role not in tb2.PRACTICE_ROLES:
            return super().create(image, role=role, **kwargs)
        vm = super().create(image, role='actor', **kwargs)
        vm.role = role                  # a restore asks for the same role again, with restoring=True
        tb2.prepare_practice(vm, restoring=restoring)
        return vm


def routed(lane):
    """The same lane with its backend routing by role; no request has been made on it."""
    backend = lane.backend
    backend.__class__ = routing.Routed
    backend.verifier.__class__ = routing.Haiku
    out = lanes.Lane(lane.name, backend.chat)
    out.backend, out.fatal = backend, backend.fatal
    return out


class Runtime(LiveRuntime):
    def factory(self, position, *, task, docker=None):
        f = Factory(self.resources, self.run_id, self.root / 'positions' / position, guard=self.guard,
                    docker=docker or Docker(self.root / 'DOCKER_EVENTS.jsonl'), runtime=self, task=task)
        with self.mutex:
            self.factories.append(f)
        return f

    def backend(self, position):
        return routed(super().backend(position))


def create_clients(output, *, effort, limit_seconds, run_id, limits, deadline, guard=lambda: None,
                   ledger_paths=None, luna_http=None, haiku_opener=None, clock=None, sleep=time.sleep):
    """opus-live-round1's create_clients with the ladder's Luna client; only an authorized run calls this."""
    clock = clock or time.time
    root = Path(output)
    seconds = deadline - clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=seconds, clock=clock)
    ledger_paths = ledger_paths or {}
    luna = sending.Luna(effort=effort, limit_seconds=limit_seconds, profile=live.HERE / 'luna-cpa.toml',
                        output=root / 'luna', guard=guard, ledger_path=ledger_paths.get('luna'), http=luna_http,
                        refusals=root / 'CPA_REFUSALS.jsonl', streams=root / 'LUNA_STREAMS.jsonl',
                        recoveries=root / 'LUNA_RECOVERIES.jsonl', stops=root / 'ACTOR_STOPS.jsonl',
                        trims=root / 'OBSERVATION_TRIMS.jsonl', sleep=sleep,
                        stop_refusals=root / 'STOP_REFUSALS.jsonl', **params)
    haiku = hybrid.ClaudeClient(config=live.HERE / 'haiku-5-5.toml', ledger_path=ledger_paths.get('haiku'),
                                opener=haiku_opener, **params)
    combined = CombinedBudget(dict(luna=luna.ledger.path, haiku=haiku.ledger.path), run_id, root,
                              **limits, deadline=min(deadline, luna.deadline, haiku.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root / 'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root / 'haiku')
    verifier_cap.adopt(haiku, root / 'CAP_TRUNCATIONS.jsonl')
    return luna, haiku, combined
