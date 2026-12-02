"""Compatible opt-in preamble wrapper; file bodies remain outside the prompt."""
from pathlib import PurePosixPath
from rsiagent_return_v3.bootstrap import activate
activate()
from explore.charter import memory_preamble as original_memory_preamble
from explore.provisioning import GUEST_HOME

MEMORY_PATH = str(PurePosixPath(GUEST_HOME)/'.memory')


def memory_preamble(listing: str = '') -> str:
    text=original_memory_preamble(listing)
    marker='under ~/.memory/'
    if text.count(marker)!=1:
        raise RuntimeError('Inherited memory-preamble path contract changed; review wrapper')
    return text.replace(marker,'under '+MEMORY_PATH+'/') + (
        '\nCanonical durable-memory directory: '+MEMORY_PATH+'/ . '
        'Use this absolute path if you choose to inspect memory; do not infer the memory location '
        'from the current uid, HOME, or shell expansion. Retrieval and relevance remain your choice.\n')


def install():
    """Process-local replacement in the loaded framework; no source file edits."""
    from explore import charter,practice_loop,phase1_wave
    charter.memory_preamble=memory_preamble
    for module in (practice_loop,phase1_wave):
        if hasattr(module,'memory_preamble'):module.memory_preamble=memory_preamble
