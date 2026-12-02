"""This predetermined first round has no opportunity gate or extra block."""

def decide(*args,**kwargs):
    raise RuntimeError('Opportunity selection is disabled: execute only the nine predetermined groups')
