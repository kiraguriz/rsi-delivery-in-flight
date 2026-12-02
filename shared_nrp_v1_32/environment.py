"""One bounded leased shell smoke; no NRP, legacy grades or image installs."""
from .bounded import BoundaryStop


def smoke(resources,runtime,image=None,*,boundary,command=None):
    from rsi_callable_skill_v18.budget import Budget
    from rsi_callable_skill_v18.bounded_vm import BoundedFactory
    from rsi_callable_skill_v18.protocol import public_task
    from rsi_callable_skill_v18.model import profile
    boundary.guard('preflight')
    run_id='core32-preflight'
    resources.register(run_id,'codex',2048)
    budget=Budget(boundary.cfg['multitask_budget_path'],profile())
    factory=BoundedFactory(resources,run_id,runtime,budget=budget,guard=lambda:boundary.guard('preflight'))
    try:
        vm=factory.create(public_task('configure-git-webserver')['image'],role='core-smoke')
        trace=vm.run_script('sh',"printf 'CORE29_SHELL_OK\\n'",timeout=60)
        if trace.exit_code or trace.timed_out or 'CORE29_SHELL_OK' not in trace.stdout:
            raise BoundaryStop('Bounded shell smoke failed')
        return dict(passed=True,model_calls=0,grading_calls=0,peak_containers=1,memory_mb=2048,
                    native_shell_only=True,shared_origin_unchanged=True)
    finally:
        factory.close();resources.finish(run_id)
