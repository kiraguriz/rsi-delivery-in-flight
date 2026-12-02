"""Direct-only lifecycle: one common origin, joined operations, reserved cleanup.

No NRP key, sender, broker or legacy environment is instantiated on this route.
Only this manager owns process escalation and VM shutdown.
"""
import asyncio
import fcntl
import json
import signal
import time
from pathlib import Path
from .bounded import BoundaryStop,CLEANUP_SECONDS,TERMINATE_SECONDS
from .common import GLOBAL_LOCK,save,utc

REQUEST_LOCK=Path.home()/'.config/research-nrp/request.lock'


async def run(manager):
    from . import manager as module
    boundary=manager.boundary
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,setattr,manager,'stopping',True)
    manager.persist('ready_waiting_for_authorized_run')
    held=False;lock=None;request_lock=None;request_held=False
    try:
        boundary.guard('preflight')
        if not await manager.wait_for_authorized_run():return 0
        # Nonblocking ownership wait is part of the same 1200-second pregate.
        lock=GLOBAL_LOCK.open('a')
        while not manager.stopping:
            boundary.guard('preflight')
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);held=True;break
            except BlockingIOError:await asyncio.sleep(min(.2,boundary.timeout(.2,'preflight')))
        if not held:return 1
        # Preserve the legacy request gate's exclusion without constructing an
        # NRP sender or reading its API credential on this direct-only route.
        request_lock=REQUEST_LOCK.open('r+')
        while not manager.stopping:
            boundary.guard('preflight')
            try:fcntl.flock(request_lock,fcntl.LOCK_EX|fcntl.LOCK_NB);request_held=True;break
            except BlockingIOError:
                manager.persist('waiting_for_legacy_request_gate')
                await asyncio.sleep(min(.2,boundary.timeout(.2,'preflight')))
        if not request_held:return 1
        module.verify_migration_source()
        boundary.guard('preflight')
        status=await asyncio.to_thread(module.command,[module.COLIMA,'status','--profile','tb2'])
        if not module.stopped_status(status):raise BoundaryStop('VM is running or uncertain; preserve prior owner')
        from skill_sharing_v1.supervise import validate_profile
        validate_profile()
        boundary.guard('preflight');manager.started_vm=True
        result=await asyncio.to_thread(module.command,[module.COLIMA,'start','--profile','tb2'],900)
        if result['returncode']:raise BoundaryStop('VM startup failed')
        if await asyncio.to_thread(manager.inventory,'before_preflight'):raise BoundaryStop('Preexisting containers preserved')
        manager.persist('runtime_preflight')
        from .environment import smoke
        preflight=await asyncio.to_thread(smoke,manager.resources,manager.runtime,None,boundary=boundary,command=module.command)
        save(manager.runtime/'RUNTIME_PREFLIGHT.json',dict(utc=utc(),**preflight))
        boundary.guard('preflight');manager.persist('enabled')
        with boundary.stage('work'):
            for approval in manager.cfg['initial_approvals']:manager.register(approval,lock.fileno())
            for packet in manager.initial_enrollments:save(Path(packet).with_suffix('.result'),{'accepted':True,'utc':utc()})
            while manager.children and not manager.stopping:
                boundary.guard('work')
                for run_id,child in list(manager.children.items()):
                    if child['process'].poll() is not None:
                        manager.status['runs'][run_id].update(state='finished' if child['process'].returncode==0 else 'stopped_requires_review',exit_code=child['process'].returncode)
                        await asyncio.to_thread(manager.cleanup_run,run_id);del manager.children[run_id]
                rows=await asyncio.to_thread(manager.inventory)
                foreign=module.foreign_after_grace(manager.unrecognized,rows,manager.resources.recognize,time.monotonic(),manager.record_sighting)
                if foreign:raise BoundaryStop('Foreign containers preserved')
                manager.persist('running' if manager.children else 'enabled_idle')
                if manager.children:await asyncio.sleep(min(2,boundary.timeout(2,'work')))
        return 0
    except BaseException as exc:
        manager.stopping=True;manager.status['error']=type(exc).__name__+': '+str(exc)
        manager.persist('stopped_requires_review');return 1
    finally:
        # Even a pre-registration timeout publishes completion. All subsequent
        # bounds use the original absolute closeout deadline, never now+1800.
        try:
            boundary.begin_closeout()
            with boundary.stage('closeout'):
                try:
                    await manager.stop_children(list(manager.children),manager.status.get('error','round_complete'))
                except Exception as exc:manager.status['cooperative_stop_error']=type(exc).__name__+': '+str(exc)
                try:
                    from .lifecycle import fallback_stop_children
                    await fallback_stop_children(manager,'bounded_closeout',terminate=manager.terminate_bounded,
                        deadline=boundary.child_monotonic_deadline())
                except Exception as exc:manager.status['cleanup_error']='Child closeout: '+str(exc)
                if manager.started_vm and not any(c['process'].poll() is None for c in manager.children.values()):
                    try:
                        for run_id in [r['id'] for r in manager.resources.snapshot()['runs']]:await asyncio.to_thread(manager.cleanup_run,run_id)
                        rows=await asyncio.to_thread(manager.inventory,'before_vm_stop')
                        if rows:raise BoundaryStop('Foreign or unremoved containers preserved; VM stop withheld')
                        result=await asyncio.to_thread(module.command,[module.COLIMA,'stop','--profile','tb2'],CLEANUP_SECONDS)
                        if result['returncode']:raise BoundaryStop('VM shutdown failed')
                    except Exception as exc:manager.status['cleanup_error']=type(exc).__name__+': '+str(exc)
                elif manager.started_vm:manager.status['vm_stop_skipped']='Child still alive; environment retained'
                manager.status['finished_utc']=utc()
                manager.persist('closed' if not any(manager.status.get(k) for k in ('error','cleanup_error','cooperative_stop_error')) else 'stopped_requires_review')
        finally:
            if request_held:fcntl.flock(request_lock,fcntl.LOCK_UN)
            if request_lock is not None:request_lock.close()
            if held:fcntl.flock(lock,fcntl.LOCK_UN)
            if lock is not None:lock.close()
