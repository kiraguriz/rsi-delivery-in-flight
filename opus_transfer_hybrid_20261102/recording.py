"""Preserve request bodies and response bytes, never authorization headers."""
import os
from pathlib import Path
import urllib.error

from rsi_share_v33.client import private_claim, ROUTE
from .budget import ACTIVE_REQUEST


class RecordedResponse:
    def __init__(self, response, path):
        self.inner = response
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        self.file = os.fdopen(fd, 'wb')

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _record(self, data):
        self.file.write(data)
        self.file.flush()
        return data

    def read(self, *args):
        return self._record(self.inner.read(*args))

    def __iter__(self):
        for data in self.inner:
            yield self._record(data)

    def close(self):
        try:
            self.inner.close()
        finally:
            self.file.close()


class RecordedOpener:
    def __init__(self, opener, output):
        self.inner, self.output = opener, Path(output)

    def open(self, request, timeout):
        identity = ACTIVE_REQUEST.get()
        if not identity or identity[0] != 'haiku':
            raise RuntimeError('HTTP dispatch has no Haiku budget reservation')
        root = self.output / 'requests' / identity[1]
        # Persist body bytes faithfully without ever storing request headers/key.
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(root / 'HTTP_REQUEST.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(request.data)
        private_claim(root / 'ROUTE.json', dict(request_id=identity[1], **(ROUTE.get() or {})))
        try:
            response = self.inner.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        return RecordedResponse(response, root / 'HTTP_RESPONSE.raw')
