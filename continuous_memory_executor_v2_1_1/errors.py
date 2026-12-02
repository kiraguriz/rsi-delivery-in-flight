"""Transport error type shared by runtime and scheduler; no network code here.

Same semantics as v1 transport.TransportStopped, copied so that the offline
package never imports the live NRP client.
"""


class TransportStopped(RuntimeError):
    """Stopped request; outcome_unknown means the remote may have run it."""

    def __init__(self, reason, *, outcome_unknown=False, receipt=None, not_sent=False):
        super().__init__(reason)
        self.outcome_unknown = bool(outcome_unknown)
        self.receipt = receipt
        self.not_sent = bool(not_sent)
