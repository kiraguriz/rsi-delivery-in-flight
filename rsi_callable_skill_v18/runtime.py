"""Official actor boundary: ephemeral catalog notice, original independent verifier."""
import contextlib
import contextvars
import json
from .library import notice_text,wire_notice_proof
from .transport import Backend as AccountedBackend
from .tools import SkillTools

current_actor = contextvars.ContextVar('callable_skill_actor', default=None)

@contextlib.contextmanager
def actor_context(library, owner, *, actor_system=None):
    # The target alias is also used by the official context compactor. Only the
    # exact active Actor system is eligible for an exposure notification.
    value = dict(library=library, owner=owner, last_revision=0, actor_system=actor_system)
    token = current_actor.set(value)
    try: yield
    finally: current_actor.reset(token)

class Backend(AccountedBackend):
    def __init__(self,*args,calibration_observation_hook=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.calibration_observation_hook=calibration_observation_hook

    def actor_boundary(self, model, system):
        active=current_actor.get()
        return (active is not None and model=='provider/target'
            and active['actor_system'] is not None and system==active['actor_system'])

    def chat(self, model, system, user, **kwargs):
        durable_user = kwargs.pop('_durable_user', user)
        active = current_actor.get()
        notice = None
        is_actor=self.actor_boundary(model,system)
        if is_actor:
            library = active['library']
            with library.lock:
                revision = library.revision
                if revision != active['last_revision']:
                    catalog = library.delta(active['owner'], active['last_revision'])
                    if catalog['items']:
                        user = (user or '') + notice_text(catalog)
                        notice = catalog
        if is_actor and self.calibration_observation_hook is not None:
            user=self.calibration_observation_hook.prepare(self,model,system,user,
                history=kwargs.get('history'),durable_user=durable_user)
        result = super().chat(model=model, system=system, user=user, _durable_user=durable_user, **kwargs)
        if is_actor:
            if notice:
                from pathlib import Path
                request_id=self.last_request_id.get()
                request=json.loads((self.output/'requests'/request_id/'REQUEST.json').read_text())
                proof=wire_notice_proof(request.get('body'),notice)
                if proof is None:
                    from rsiagent_return_v3.transport import InfrastructureFailure
                    self.signal_failure('catalog_notice_missing_from_actual_wire',position=active['owner'])
                    raise InfrastructureFailure('Peer card absent from actual request; no delivery recorded')
                library.emit('catalog_notice', owner=active['owner'], revision=notice['revision'],
                    versions=[x['version'] for x in notice['items']], peer_versions=[x['version'] for x in notice['items']],
                    owner_inflight=active['owner'] in library.active,
                    request_id=request_id, actor_system_verified=True,**proof)
                active['last_revision'] = notice['revision']
        return result

    def preview_count(self,model,system,user,**kwargs):
        # Match the next Actor's ephemeral catalog exactly without recording a
        # notice or advancing last_revision; preview has no Actor side effects.
        durable_user=kwargs.pop('_durable_user',user)
        active=current_actor.get()
        if self.actor_boundary(model,system):
            library=active['library']
            with library.lock:
                if library.revision!=active['last_revision']:
                    catalog=library.delta(active['owner'],active['last_revision'])
                    if catalog['items']:
                        user=(user or '')+notice_text(catalog)
        return super().preview_count(model,system,user,_durable_user=durable_user,**kwargs)

CAPABILITY_PROBE="""printf 'RSI_CAP_BASH=1\n';
if command -v python3 >/dev/null 2>&1; then printf 'RSI_CAP_PYTHON=1\n'; else printf 'RSI_CAP_PYTHON=0\n'; fi;
if command -v sha256sum >/dev/null 2>&1; then printf 'RSI_CAP_SHA256=1\n'; else printf 'RSI_CAP_SHA256=0\n'; fi
"""

def capabilities(vm):
    trace=vm.run_script('bash',CAPABILITY_PROBE,timeout=30)
    if trace.exit_code or trace.timed_out or 'RSI_CAP_BASH=1' not in trace.stdout:
        raise RuntimeError('Original guest runtime capability probe failed')
    return dict(bash=True,python3='RSI_CAP_PYTHON=1' in trace.stdout,
        sha256sum='RSI_CAP_SHA256=1' in trace.stdout,harness_installed_dependencies=False)

def capability_notice(value):
    return ('Original task image runtimes: Bash available; Python3 '+
        ('available.' if value['python3'] else 'unavailable.')+
        ' The harness installs no runtime or dependencies. Use the tools available in this image.')

class ActorVM:
    def __init__(self, vm, library, owner, root):
        self.base = vm
        self.tools = SkillTools(vm, library, owner, root)

    def __getattr__(self, name): return getattr(self.base, name)

    def model_program(self, lang, code, timeout=600, cap=0):
        self.base.factory.guard()
        return self.tools.program(lang, code, timeout, cap)

    def make_verifier_executor(self, vm, **kwargs):
        # Preserve lifecycle owner identity for upstream detach_executor(self).
        # ContainerVerifier executes through clone.run_script, never this
        # wrapper's model_program interceptor; it has no library tools.
        if '/home/user/skill_candidates' not in kwargs.get('private_paths', ()):
            raise RuntimeError('Skill candidate privacy must be part of the official session configuration')
        return self.base.make_verifier_executor(self, **kwargs)
