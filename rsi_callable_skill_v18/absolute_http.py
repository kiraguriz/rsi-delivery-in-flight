"""Local absolute HTTP envelope; the shared provider implementation is unchanged.

A socket timer covers slow headers and JSON bodies as well as SSE. It shuts the
owned socket down, then the same synchronous caller joins and records its result;
there is no abandoned network worker and no retry or generated replacement.
"""
import contextvars
import http.client
import socket
import threading
import time
import urllib.request
from model_providers_v2.http import Client, NoRedirect, Stream

_scope=contextvars.ContextVar('skill_absolute_http',default=None)


def _connection(base):
    class Connection(base):
        def connect(self):
            super().connect()
            scope=_scope.get()
            if scope is None:return
            left=scope['deadline']-time.monotonic();owned_socket=self.sock
            def interrupt():
                try:owned_socket.shutdown(socket.SHUT_RDWR)
                except OSError:pass
            if left<=0:
                interrupt();raise TimeoutError('Absolute operation deadline reached before dispatch')
            timer=threading.Timer(left,interrupt);timer.daemon=True
            scope['timers'].append(timer);timer.start()
    return Connection


class HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self,request):return self.do_open(_connection(http.client.HTTPConnection),request)


class HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self,request):
        return self.do_open(_connection(http.client.HTTPSConnection),request,
            context=self._context)


class AbsoluteClient(Client):
    def __init__(self,base_url,key,**kwargs):
        if kwargs.get('opener') is None:
            kwargs['opener']=urllib.request.build_opener(NoRedirect,HTTPHandler,HTTPSHandler)
        super().__init__(base_url,key,**kwargs)

    def call_with_deadline(self,method,path,body=None,*,timeout,stream=False,absolute_deadline):
        scope=dict(deadline=absolute_deadline,timers=[]);token=_scope.set(scope)
        handed_off=False
        try:
            reply=super().call(method,path,body,timeout=timeout,stream=stream)
            if isinstance(reply,Stream):
                original=reply.close
                def close():
                    try:return original()
                    finally:
                        for timer in scope['timers']:timer.cancel()
                reply.close=close;handed_off=True
            return reply
        finally:
            _scope.reset(token)
            if not handed_off:
                for timer in scope['timers']:timer.cancel()
