"""v1.20: each run's model route (Claude, 2026-10-29).

User: "在v1.20改呗，你不是已经准备好了吗？我们现在既然不用nrp就不要这个限制，但是你也保留一下，或许后面会再用到nrp都配置呢".

An approval's model_route is 'nrp' (the default, v1.19's run: model requests go through this coordinator's broker
to NRP and ledger.NRP_LIMITS bind them) or 'direct_provider' (model requests go from the run's own process straight
to the address of a model_providers_v1 profile, never through the broker). The coordinator still owns the VM lock,
registration, stop control and container leases of both, and still allows one active run per route.

A direct-provider approval sets direct_model_provider_allowed true and names provider_profile: a dict with the
profile's sha256 and either its path (rsi_share_v7: {path, sha256}) or its name (rsi_callable_skill_v5 binds the whole
Profile.summary()). The file must be a .toml directly in model_providers_v1/providers. It is read only, through
model_providers_v1.profile.load_profile; every other field the approval gives must equal the loaded summary. Only an
activation that declares direct_model_provider_allowed admits such a run. No key is read here.
"""
import json
from pathlib import Path
import tomllib

from .common import ROOT, sha
from .ledger import MODEL_ROUTES, direct_caps

PROVIDERS = ROOT / 'model_providers_v1' / 'providers'


def model_route(approval):
    route = approval.get('model_route', 'nrp')
    if route not in MODEL_ROUTES:
        raise RuntimeError('model_route must be nrp or direct_provider')
    return route


def provider_profile(approval):
    """The approval's bound provider profile, loaded read only; refuses an unbound, changed or invalid profile."""
    binding = approval.get('provider_profile')
    if not isinstance(binding, dict) or not isinstance(binding.get('sha256'), str):
        raise RuntimeError('A direct-provider run names provider_profile with its sha256')
    if isinstance(binding.get('path'), str):
        path = Path(binding['path'])
    elif isinstance(binding.get('name'), str):
        path = PROVIDERS / (binding['name'] + '.toml')
    else:
        raise RuntimeError('provider_profile names neither a path nor a profile name')
    if (not path.is_absolute() or path.suffix != '.toml' or path.is_symlink() or not path.is_file()
            or path.resolve().parent != PROVIDERS.resolve()):
        raise RuntimeError('provider_profile must be a profile file in model_providers_v1/providers')
    if sha(path) != binding['sha256']:
        raise RuntimeError('Provider profile changed after its approval')
    from model_providers_v1.profile import ProfileError, load_profile
    try:
        profile = load_profile(path)
    except (ProfileError, OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RuntimeError('Invalid provider profile: ' + str(exc)) from None
    if profile.sha256 != binding['sha256']:
        raise RuntimeError('Provider profile changed after its approval')
    summary = json.loads(json.dumps(profile.summary(), ensure_ascii=False))
    for key, value in binding.items():
        if key != 'path' and summary.get(key, ()) != value:
            raise RuntimeError('provider_profile differs from the profile file: ' + key)
    return profile


def provider_limits(profile):
    """The profile's [limits] max_input, max_output and context_window (max_output is only in its raw table)."""
    return {'max_input': profile.max_input, 'max_output': profile.raw['limits']['max_output'],
            'context_window': profile.context_window}


def check(approval, cfg=None):
    """(model_route, profile or None) after every check that needs no process: route, capability, profile, caps.

    cfg is the activation; when given, a direct-provider run also needs its direct_model_provider_allowed.
    An nrp run is checked as before: its caps against NRP_LIMITS when the ledger registers it.
    """
    route = model_route(approval)
    if route == 'nrp':
        if approval.get('provider_profile') is not None or approval.get('direct_model_provider_allowed', False) is not False:
            raise RuntimeError('An NRP run names no provider profile and no direct-provider permission')
        return route, None
    caps = (approval.get('input_cap'), approval.get('output_cap'))
    if any(type(c) is not int or c < 1 for c in caps):
        raise RuntimeError('Per-request input_cap and output_cap must be positive integers')
    if approval.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('A direct-provider approval must set direct_model_provider_allowed')
    if cfg is not None and cfg.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('This coordinator activation does not admit direct-provider runs')
    profile = provider_profile(approval)
    try:
        direct_caps(*caps, provider_limits(profile))
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None
    return route, profile


def ledger_fields(route, profile):
    """Ledger.register_run's model-route keywords."""
    if route == 'nrp':
        return {'model_route': 'nrp'}
    return {'model_route': route, 'provider_limits': provider_limits(profile), 'provider_profile_sha256': profile.sha256}


def status_fields(route, profile):
    """What STATUS and COORDINATED_START show of a run's model route (never a key)."""
    if route == 'nrp':
        return {'model_route': 'nrp'}
    return {'model_route': route, 'provider_profile': {'name': profile.name, 'path': profile.path,
            'sha256': profile.sha256, 'model': profile.model, 'base_url': profile.base_url},
            'provider_limits': provider_limits(profile)}
