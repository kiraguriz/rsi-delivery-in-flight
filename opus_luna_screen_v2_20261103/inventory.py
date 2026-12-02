"""Zero-model image inventory before launch; never consumes the run identity.

Takes both locks, confirms tb2 is stopped, starts it at 6 CPU / 6 GiB, asks docker for each screened and reserve
task's pinned image (no pull, no container), then stops tb2 and checks that it stopped. Writes one record under
INVENTORY_ROOT. A screened task whose image is missing is replaced by the next reserve whose image is present,
and the plan and freeze are rewritten before launch.
"""
import contextlib
import fcntl
import json
import time
from . import protocol as p
from .runner import LOCKS, COLIMA, shell

DOCKER = ['/opt/homebrew/bin/docker', '--context', 'colima-tb2']


def stopped(root, name):
    r = shell(root, name, [COLIMA, 'status', '--profile', 'tb2'], 60)
    return r.returncode != 0 and 'not running' in (r.stdout+r.stderr).lower()


def main():
    from rsiagent_return_v3.records import claim, utc
    root = p.INVENTORY_ROOT/time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    images, errors, guests = {}, [], None
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            f = stack.enter_context(path.open('r+')); fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        root.mkdir(parents=True, mode=0o700)
        if not stopped(root, 'VM_BEFORE'):
            raise RuntimeError('VM not confirmed stopped; inventory not started')
        try:
            if shell(root, 'VM_START', [COLIMA, 'start', '--profile', 'tb2', '--cpu', str(p.VM_CPUS),
                                        '--memory', str(p.VM_GIB)], 300).returncode:
                raise RuntimeError('VM start failed')
            for name in p.TASKS+p.RESERVES:
                ref = p.task(name)['image']
                r = shell(root, 'IMAGE_'+name, DOCKER+['image', 'inspect', ref, '--format', '{{.Id}} {{.Size}}'], 60)
                parts = r.stdout.split()
                present = r.returncode == 0 and bool(parts) and parts[0].startswith('sha256:')
                images[name] = dict(ref=ref, present=present, id=parts[0] if present else None,
                                    size=int(parts[1]) if present and len(parts) > 1 else None)
        except BaseException as exc:
            errors.append(type(exc).__name__+': '+str(exc)[:300])
        finally:
            listing = shell(root, 'GUESTS', DOCKER+['ps', '-a', '--format', '{{.Names}}'], 60)
            guests = listing.stdout.split() if listing.returncode == 0 else None
            if shell(root, 'VM_STOP', [COLIMA, 'stop', '--profile', 'tb2'], 180).returncode:
                errors.append('VM stop failed')
            if not stopped(root, 'VM_AFTER'):
                errors.append('VM stop not verified')
        screened = {t: images.get(t, {}).get('present') is True for t in p.TASKS}
        value = dict(utc=utc(), passed=not errors and all(screened.values()), errors=errors, images=images,
                     screened_present=screened, guests_seen=guests, model_http=0, containers_created=0,
                     run_identity_unused=True)
        claim(root/'RESULT.json', value)
    print(json.dumps({k: value[k] for k in ('passed', 'errors', 'screened_present')}, ensure_ascii=False))
    return 0 if value['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
