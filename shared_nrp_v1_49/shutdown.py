"""Cooperative child stop using public file IPC, never task/HTTP cancellation.

The root manager owns stop policy, VM and the broker. This module reads only the
matching stop request and hashes allowlisted public output artifacts for its ACK.
It neither opens private scores nor infers that any model request is unknown.
"""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

REQUEST = "COORDINATOR_STOP_REQUEST.json"
READY = "COOPERATIVE_READY.json"
ACK = "COOPERATIVE_STOP_ACK.json"


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):
            h.update(block)
    return h.hexdigest()


def _claim(path,record):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x",encoding="utf-8") as f:
        os.chmod(path,0o600)
        f.write(json.dumps(record,ensure_ascii=False,sort_keys=True,indent=2)+"\n")
        f.flush()
        os.fsync(f.fileno())


class StopRequested(RuntimeError):
    """Local stop before a new operation; never an unknown model outcome."""
    sent=False
    outcome_unknown=False


class StopControl:
    def __init__(self,output,*,session_id,run_id,on_stop=None,poll_interval=0.05):
        if not session_id or not run_id or poll_interval<=0:
            raise ValueError("Concrete session/run and positive polling interval required")
        self.output=Path(output).resolve()
        self.session_id,self.run_id=session_id,run_id
        self.on_stop=on_stop
        self.poll_interval=poll_interval
        self.request=None
        self.request_sha256=None
        self.callback_error=None
        self._closed=asyncio.Event()
        self._watcher=None

    @property
    def requested(self):
        return self.request is not None

    def poll(self):
        """Read-only, latched match. Ignore another run/session or partial JSON."""
        if self.requested:
            return True
        path=self.output/REQUEST
        try:
            if path.is_symlink() or path.stat().st_size>16384:
                return False
            raw=path.read_bytes()
            obj=json.loads(raw)
        except (OSError,ValueError):
            return False
        if not isinstance(obj,dict) or (obj.get("session_id"),obj.get("run_id"))!=(self.session_id,self.run_id):
            return False
        if not isinstance(obj.get("reason"),str) or not isinstance(obj.get("utc"),str):
            return False
        self.request={k:obj[k] for k in ("session_id","run_id","reason","utc")}
        self.request_sha256=hashlib.sha256(raw).hexdigest()
        if self.on_stop is not None:
            try:
                self.on_stop(copy.deepcopy(self.request))
            except Exception as exc:
                self.callback_error=type(exc).__name__
                raise
        return True

    def guard(self):
        if self.poll():
            raise StopRequested("Coordinator requested cooperative stop: "+self.request["reason"])

    async def start(self):
        if self._watcher is not None:
            raise RuntimeError("Stop watcher already started")
        self.poll()  # Existing request takes effect BEFORE the first possible model call.
        async def watch():
            while not self._closed.is_set():
                try:
                    self.poll()
                except Exception:
                    # Admission remains latched closed even if a callback fails.
                    pass
                try:
                    await asyncio.wait_for(self._closed.wait(),self.poll_interval)
                except asyncio.TimeoutError:
                    pass
        self._watcher=asyncio.create_task(watch(),name="cooperative-stop-"+self.run_id)
        return self

    def ready(self,*,route=None):
        self.poll()
        if self._watcher is None:
            raise RuntimeError("Start watcher before announcing cooperative readiness")
        record={"schema":1,"utc":_utc(),"run_id":self.run_id,"session_id":self.session_id,
                "route":route,"request_file":REQUEST,"ack_file":ACK,"stop_already_requested":self.requested}
        _claim(self.output/READY,record)
        return record

    async def close(self):
        self._closed.set()
        if self._watcher is not None:
            await self._watcher  # No cancel(): unrelated model/HTTP tasks are never touched.

    def _artifacts(self,paths,kind):
        result={}
        supplied=paths.items() if isinstance(paths,dict) else ((p,None) for p in paths)
        for raw,expected in supplied:
            path=Path(raw)
            if not path.is_absolute():
                path=self.output/path
            resolved=path.resolve()
            if path.is_symlink() or not resolved.is_relative_to(self.output) or not resolved.is_file():
                raise ValueError("ACK requires existing regular public artifacts in this output")
            if any("private" in part.lower() or "hidden" in part.lower() for part in resolved.relative_to(self.output).parts):
                raise ValueError("Private/hidden artifacts cannot enter cooperative ACK")
            name=resolved.name
            allowed=(name in ("PUBLIC_LOCK.json","COOPERATIVE_PUBLIC_LOCK.json")) if kind=="lock" else (name.startswith("REPORT") and resolved.suffix in (".json",".md"))
            if not allowed:
                raise ValueError("Not an allowlisted public lock/report")
            actual=_sha(resolved)
            if expected is not None and expected!=actual:
                raise ValueError("Supplied ACK artifact hash changed")
            result[str(resolved)]=actual
        if not result:
            raise ValueError("Nonempty public_locks AND reports required")
        return result

    def ack(self,*,public_locks,reports,drained,score_policy,positions=None):
        if not self.poll() or drained is not True:
            raise RuntimeError("ACK requires a matched stop and completed child transport drain")
        locks=self._artifacts(public_locks,"lock")
        summaries=self._artifacts(reports,"report")
        record={"schema":1,"utc":_utc(),"run_id":self.run_id,"session_id":self.session_id,
                "drained":True,"drain_scope":"child_transport",
                "broker_settlement_must_be_verified_by_manager":True,
                "request_sha256":self.request_sha256,"reason":self.request["reason"],
                "public_locks":locks,"reports":summaries,"score_policy":score_policy,
                "positions":positions,"request_outcomes":"Use transport/broker ledger; stopping does not reclassify requests."}
        _claim(self.output/ACK,record)  # Final receipt only after all referenced artifacts exist.
        return record


class StopSender:
    """Guard NEW sends; await an entered underlying send without cancellation."""
    def __init__(self,sender,control):
        self.sender,self.control=sender,control

    def __getattr__(self,name):
        return getattr(self.sender,name)

    def _guard(self):
        try:
            self.control.guard()
        except Exception as exc:
            # Even a callback/IPC error here precedes the underlying send and
            # must not be mislabeled as a remotely unknown request.
            from continuous_memory_executor_v2_1_1.transport import SenderError
            raise SenderError(str(exc),sent=False) from None

    async def send(self,body,timeout):
        self._guard()
        return await self.sender.send(body,timeout)

    async def send_request(self,body,timeout,*,request_id):
        self._guard()
        return await self.sender.send_request(body,timeout,request_id=request_id)

    def close(self):
        self.sender.close()


def guard_transport(transport,control):
    """Also guard technical calls and the after-admission preparation boundary."""
    original=transport.complete
    async def complete(messages,*args,**kwargs):
        control.guard()
        prepare=kwargs.get("prepare")
        if prepare is None and kwargs.get("input_upper") is None:
            # LaneTransport normally computes this when prepare=None. Adding a
            # guarded preparation must preserve that technical-call contract.
            kwargs["input_upper"]=transport.estimator.count(messages)
        def guarded_prepare():
            control.guard()
            return prepare() if prepare is not None else messages
        kwargs["prepare"]=guarded_prepare
        return await original(messages,*args,**kwargs)
    transport.complete=complete
    return transport
