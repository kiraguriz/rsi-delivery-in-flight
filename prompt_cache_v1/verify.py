"""Read-only verification of successor delivery and protected old sources."""
import hashlib
import json
from pathlib import Path

BASE=Path(__file__).resolve().parent.parent


def verify():
    protected=json.loads((BASE/"prompt_cache_v1/PROTECTED_BASELINE.json").read_text())["files"]
    manifest=BASE/"prompt_cache_v1/SOURCE_MANIFEST.json"
    delivered=json.loads(manifest.read_text())["files"] if manifest.exists() else {}
    failures=[]
    for kind,files in (("protected",protected),("successor",delivered)):
        for name,expected in files.items():
            path=BASE/name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                failures.append(dict(kind=kind,path=name))
    return dict(passed=not failures and bool(delivered),protected_checked=len(protected),
                successor_checked=len(delivered),failures=failures)


if __name__ == "__main__":
    result=verify()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result["passed"] else 1)

