"""Observe the clone cleanup at the Docker boundary, before run_script joins stdout and stderr."""
from rsiagent_return_v3.transport import InfrastructureFailure
from . import images, screen_clock
from contextvars import ContextVar
from pathlib import Path

from rsi_ladder_v1_20261109 import runtime
from rsi_share_v33 import tb2
from rsiagent_return_v3.records import event

_scope = ContextVar('gline_verifier_cleanup', default=None)
_isolated = tb2.RefusingVerifier._run_isolated
PROGRAM_INFRA_ERRORS = ('cannot connect to the docker daemon',)


def isolated(self, *args, **kwargs):
    token = _scope.set((self.clone, self.vm.factory.output))
    try:
        return _isolated(self, *args, **kwargs)
    finally:
        _scope.reset(token)


class Docker(runtime.Docker):
    def call(self, *args, **kwargs):
        check = kwargs.pop('check', True)
        kwargs['timeout'] = screen_clock.timeout(kwargs.get('timeout', 180))
        result = super().call(*args, check=False, **kwargs)
        if result.returncode:
            detail = result.stderr.decode(errors='replace')
            state = {}
            if 'no space left on device' in detail.lower():
                state = images.storage_state(Path(self.journal).parent)
            if state or check:
                event(self.journal, 'docker_error', operation=args[0], code=result.returncode,
                      stderr=detail[-1000:], **state)
            # An unchecked exec returns the program's own status and stderr (Actor and Verifier
            # commands, service probes): only the Docker client's unreachable-daemon message is ours.
            markers = PROGRAM_INFRA_ERRORS if args[0] == 'exec' and not check else images.INFRA_ERRORS
            if images.storage_full(state) or any(marker in detail.lower() for marker in markers):
                raise images.InfrastructureError(f'{args[0]}: {detail[-1000:]} {state}')
            if check:
                raise InfrastructureFailure(f'Docker operation failed: {args[0]}: {detail[-1000:]}')
        scope = _scope.get()
        if (scope and result.returncode and args[:3] == ('exec', '-i', scope[0].name)
                and kwargs.get('data') == tb2.CLEAN_TMP.encode()):
            position = Path(scope[1])
            try:
                event(position.parent.parent / 'CLEAN_TMP_FAILURES.jsonl', 'verifier_cleanup_failure',
                      position=position.name, exit_code=result.returncode,
                      stdout=result.stdout.decode(errors='replace')[:4000],
                      stderr=result.stderr.decode(errors='replace')[:4000])
            except OSError:
                pass  # Preserve the original infrastructure failure if its filesystem is also unavailable.
        return result


def adopt():
    tb2.RefusingVerifier._run_isolated = isolated
    runtime.Docker = Docker
