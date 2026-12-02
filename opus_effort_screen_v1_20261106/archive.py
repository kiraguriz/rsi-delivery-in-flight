"""A position's file state before grading; a failure is recorded and the position goes on. The largest image is not archived."""
import gzip
from pathlib import Path
import shutil

from rsiagent_return_v3.records import claim, sha, utc
from . import protocol as p


def preserve(vm, root, label):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    container = getattr(vm, 'name', None)
    position = Path(root).parent.name
    if p.split(position)[0] in p.SKIP_ARCHIVE:
        info = dict(utc=utc(), archived=False, container=container, skipped='The image is 14.7 GB; public records are kept')
        claim(root/(label+'.json'), info)
        return info
    raw, compressed = root/(label+'.tar'), root/(label+'.tar.gz')
    try:
        vm.factory.docker.call('export', '--output', str(raw), container, timeout=p.ARCHIVE_SECONDS)
        with raw.open('rb') as source, gzip.open(compressed, 'xb', compresslevel=1) as target:
            shutil.copyfileobj(source, target, 1024*1024)
        info = dict(utc=utc(), archived=True, container=container, tar_bytes=raw.stat().st_size, tar_sha256=sha(raw),
                    compressed_bytes=compressed.stat().st_size, compressed_sha256=sha(compressed), path=str(compressed),
                    includes_filesystem=True, includes_process_memory=False)
    except Exception as exc:
        compressed.unlink(missing_ok=True)
        info = dict(utc=utc(), archived=False, container=container, error=type(exc).__name__, detail=str(exc)[:500])
    raw.unlink(missing_ok=True)
    claim(root/(label+'.json'), info)
    return info
