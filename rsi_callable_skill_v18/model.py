"""One provider profile per controller process; changing it requires a new round."""
from functools import lru_cache
from pathlib import Path
from model_providers_v2 import load_profile
from .pricing import overlay

PROFILE_PATH = Path(__file__).resolve().parent.parent/'model_providers_v1/providers/gpt-6-luna.toml'


@lru_cache(maxsize=1)
def profile():
    return overlay(load_profile(PROFILE_PATH))


def effort(value):
    return value.reasoning.get('reasoning', value.reasoning).get('effort', '')


def configure(cfg):
    value=profile()
    cfg.model='provider/target'
    cfg.verifier_model='provider/verifier'
    cfg.reasoning_effort=effort(value)
    cfg.max_tokens=cfg.verifier_max_tokens=value.output_cap
    cfg.history_keep_pairs=0
    cfg.agentic_verifier_config=str(Path(__file__).parent/'profiles/verifier.yaml')
    return cfg


_ORIGINAL_LOAD = None


def install_verifier_config():
    """Process-local profile override at the official Verifier's real load site."""
    from config import settings
    global _ORIGINAL_LOAD
    if _ORIGINAL_LOAD is None:
        _ORIGINAL_LOAD = settings.load
    original = _ORIGINAL_LOAD
    expected = Path(__file__).parent/'profiles/verifier.yaml'
    def load(path=None):
        cfg=original(path)
        if path is not None and Path(path).resolve() == expected.resolve():
            value=profile()
            cfg.model='provider/verifier'
            cfg.reasoning_effort=effort(value)
            cfg.max_tokens=cfg.verifier_max_tokens=value.output_cap
            cfg.history_keep_pairs=0
        return cfg
    settings.load=load


def restore_verifier_config():
    from config import settings
    if _ORIGINAL_LOAD is not None:
        settings.load=_ORIGINAL_LOAD
