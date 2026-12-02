"""Read a successor run's CACHE.json metadata without modifying the run."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from .policy import summarize


def analyze(root):
    groups = defaultdict(list)
    rows = []
    metric_roots = set()
    for path in sorted(Path(root).glob("**/requests/*/CACHE.json")):
        row = json.loads(path.read_text())
        rows.append(row)
        metric_roots.add(path.parent)
        groups[(row.get("route"), row.get("role"), row.get("phase"), row.get("operation"))].append(row)
    request_roots = {path.parent for pattern in ("**/requests/*/REQUEST.json", "**/requests/*/OUTCOME.json")
                     for path in Path(root).glob(pattern)} | metric_roots
    return dict(requests_total=len(request_roots), requests_without_cache_metrics=len(request_roots-metric_roots),
                overall=summarize(rows), groups=[
        dict(route=key[0], role=key[1], phase=key[2], operation=key[3], **summarize(group))
        for key, group in sorted(groups.items(), key=lambda pair: str(pair[0]))])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    print(json.dumps(analyze(parser.parse_args().root), ensure_ascii=False, indent=2))

