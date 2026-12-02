"""Route-local scratch archive conversion; never deserialize candidate content."""
import io
import posixpath
import tarfile
from pathlib import PurePosixPath


def check_scratch(data):
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
        for member in archive.getmembers():
            path=PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe scratch archive')


def flatten_scratch(data):
    """Expand every hardlinked regular file to independent exact bytes.

    Symlinks/special files remain excluded. Malformed paths or missing hardlink
    targets fail closed instead of silently losing a valid candidate file.
    """
    out=io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as source, tarfile.open(fileobj=out,mode='w:gz') as target:
        for member in source.getmembers():
            path=PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts:raise ValueError('Unsafe scratch path')
            name=posixpath.normpath(member.name)
            if name=='.':continue
            info=tarfile.TarInfo(name); info.mode=member.mode & 0o777;info.mtime=member.mtime
            if member.isdir():info.type=tarfile.DIRTYPE;target.addfile(info)
            elif member.isfile() or member.islnk():
                if member.islnk():
                    link=PurePosixPath(member.linkname)
                    if link.is_absolute() or '..' in link.parts:raise ValueError('Unsafe scratch hardlink')
                stream=source.extractfile(member)
                if stream is None:raise ValueError('Scratch regular file has no bytes')
                content=stream.read();info.size=len(content);target.addfile(info,io.BytesIO(content))
    result=out.getvalue();check_scratch(result);return result


def install():
    """Compatibility entry: behavior is supplied by BoundedFactory, never global."""
    return None
