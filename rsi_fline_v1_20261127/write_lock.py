"""Write protocol.lock() for the current cell once."""
import json

from . import bind


def write():
    c = bind()
    path = c.HERE / f'LOCK.{c.CELL_ID}.json'
    contents = json.dumps(c.lock(), ensure_ascii=False, indent=2) + '\n'
    with path.open('x') as f:
        f.write(contents)
    return path


if __name__ == '__main__':
    print(write())
