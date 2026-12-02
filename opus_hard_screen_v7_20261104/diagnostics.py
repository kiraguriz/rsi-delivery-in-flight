"""Reuse the transparent observer outside existing private raw recording."""
from verifier_stream_diagnostics_20261102.observer import ObserverOpener

def install(client,root):
    client.opener=ObserverOpener(client.opener,root/'STREAM_EVENTS')
