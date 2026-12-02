"""Observe the clone cleanup at the Docker boundary, before run_script joins stdout and stderr."""
from contextvars import ContextVar
from pathlib import Path

from rsi_ladder_v1_20261109 import runtime
from rsi_share_v33 import tb2
from rsiagent_return_v3.records import event

_scope = ContextVar('dline_verifier_cleanup', default=None)
_isolated = tb2.RefusingVerifier._run_isolated


def isolated(self, *args, **kwargs):
    token = _scope.set((self.clone, self.vm.factory.output))
    try:
        return _isolated(self, *args, **kwargs)
    finally:
        _scope.reset(token)


class Docker(runtime.Docker):
    def call(self, *args, **kwargs):
        result = super().call(*args, **kwargs)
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
