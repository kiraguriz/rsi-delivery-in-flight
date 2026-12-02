"""Post-freeze cleanup-order correction; original 553-file freeze is unchanged.

Prepared candidate images descend from per-task base snapshots. Close later
factories first so Docker can delete children before parents. Scientific slots,
tools, candidates, budgets and the original clock are unchanged.
"""
from . import protocol as p,runner
from .runtime import Runtime as OriginalRuntime
from rsiagent_return_v3.records import claim,sha,utc
from rsiagent_return_v3.prepare import verify_files


class Runtime(OriginalRuntime):
    def close(self):
        with self.mutex:self.factories.reverse()
        try:return super().close()
        finally:
            with self.mutex:self.factories.reverse()


def model_freeze(images):
    frozen=runner.read(p.HERE/'LAUNCH_FREEZE.json');verify_files(frozen['files'])
    claim(p.ROOT/'MODEL_FREEZE.json',dict(utc=utc(),files=frozen['files'],proposal=p.proposal(),images=images,
        qualification_sha256=sha(p.ROOT/'QUALIFICATION.json'),authorization_sha256=sha(p.HERE/'AUTHORIZATION.json'),
        labels_frozen_before_first_model=True,original_code_freeze_sha256=sha(p.HERE/'CODE_FREEZE.json'),
        launch_freeze_sha256=sha(p.HERE/'LAUNCH_FREEZE.json')))


def main():
    verify_files(runner.read(p.HERE/'LAUNCH_FREEZE.json')['files'])
    runner.Runtime=Runtime
    runner.model_freeze=model_freeze
    return runner.main()


if __name__=='__main__':raise SystemExit(main())
