"""Condition-local immutable publication and host-owned causal event receipts."""
import json
import threading
from pathlib import Path
from rsiagent_return_v3.records import claim, save, event, sha, utc
from .artifacts import digest, validate_package

class Library:
    def __init__(self, root, arm, group, *, tasks=None):
        self.root, self.arm, self.group = Path(root), arm, group
        self.tasks = tuple(tasks or ())
        self.lock = threading.RLock()
        self.items = {}; self.active = set(); self.revision = 0
        claim(self.root/'IDENTITY.json', dict(arm=arm, group=group, initially_empty=True, utc=utc()))

    def emit(self, kind, **fields):
        event(self.root/'EVENTS.jsonl', kind, group=self.group, arm=self.arm, **fields)

    def started(self, owner):
        with self.lock:
            self.active.add(owner); self.emit('actor_started', owner=owner)

    def finished(self, owner):
        with self.lock:
            if owner in self.active:
                self.active.remove(owner); self.emit('actor_finished', owner=owner)

    def publish(self, owner, package, validation):
        validate_package(package, self.arm)
        if not validation.get('passed') or validation.get('package_sha256') != digest(package):
            raise ValueError('Publication requires a matching host validation receipt')
        with self.lock:
            if owner not in self.active: raise ValueError('Publisher is no longer executing')
            version = digest(dict(owner=owner, package=package))
            if version in self.items: return dict(version=version, duplicate=True, revision=self.revision)
            root = self.root/'versions'/version
            claim(root/'PACKAGE.json', package)
            claim(root/'VALIDATION.json', validation)
            record = dict(version=version, owner=owner, utc=utc(), package_sha256=digest(package),
                          title=package['manifest']['title'], kind=package['manifest']['kind'],
                          runtime_language=('bash' if package['manifest'].get('entrypoint','').endswith('.sh') else 'python') if package['manifest']['kind']=='skill' else None,
                          applicability=package['manifest']['applicability'],
                          peer_inflight=sorted(self.active-{owner}), revision=self.revision+1)
            claim(root/'PUBLICATION.json', record)
            self.items[version] = record; self.revision += 1
            # The only visibility boundary: validation and immutable files precede INDEX.
            save(self.root/'INDEX.json', dict(revision=self.revision, items=list(self.items.values())))
            self.emit('published', version=version, owner=owner, revision=self.revision,
                      artifact_kind=record['kind'], peer_inflight=record['peer_inflight'],
                      package_sha256=record['package_sha256'])
            return dict(version=version, revision=self.revision, public_checks_passed=True)

    def catalog(self, owner, kind='catalog_read'):
        with self.lock:
            rows = [dict(version=x['version'], owner=x['owner'], title=x['title'],
                         applicability=x['applicability'], kind=x['kind']) for x in self.items.values()]
            self.emit(kind, owner=owner, revision=self.revision, versions=[x['version'] for x in rows],
                      peer_versions=[x['version'] for x in rows if x['owner'] != owner], owner_inflight=owner in self.active)
            return dict(revision=self.revision, items=rows)

    def load(self, version):
        with self.lock:
            if version not in self.items: raise ValueError('Version does not exist in this condition')
            package = json.loads((self.root/'versions'/version/'PACKAGE.json').read_text())
            rec = self.items[version]
            if digest(package) != rec['package_sha256'] or digest(dict(owner=rec['owner'], package=package)) != version:
                raise RuntimeError('Immutable shared package changed')
            return package, dict(rec)

    def show(self, owner, version):
        package, rec = self.load(version)
        self.emit('artifact_read', owner=owner, version=version, publisher=rec['owner'],
                  cross_task=owner != rec['owner'], owner_inflight=owner in self.active)
        # Full code is available on demand, never injected into every prompt.
        return dict(version=version, publisher=rec['owner'], **package)

    def delta(self, owner, after_revision):
        """Read only the new peer interface cards; this is not a delivery event."""
        with self.lock:
            rows = []
            for version, rec in self.items.items():
                if rec['owner'] == owner or rec['revision'] <= after_revision:
                    continue
                package, _ = self.load(version)
                manifest = package['manifest']
                card = {k:manifest[k] for k in ('kind','title','applicability','input_schema','output_schema','dependencies','effects') if k in manifest}
                if manifest['kind']=='skill': card['runtime_language']=rec.get('runtime_language','python')
                validation = json.loads((self.root/'versions'/version/'VALIDATION.json').read_text())
                compatibility = [{k:r[k] for k in ('image','passed','cases','successful_cases') if k in r}
                                 for r in validation.get('environments', [])]
                rows.append(dict(version=version, publisher=rec['owner'], contract=card,
                                 compatibility=compatibility))
            return dict(revision=self.revision, items=rows)


NOTICE_PREFIX='\nNew peer artifacts (optional reuse; public checks are limited evidence):\n'

def notice_text(catalog):
    return NOTICE_PREFIX+json.dumps(catalog,ensure_ascii=False,sort_keys=True)


def wire_notice_proof(body,catalog):
    import hashlib
    expected=notice_text(catalog)
    items=body.get('input',[]) if isinstance(body,dict) else []
    if not items:return None
    current=items[-1];text=current.get('output') if current.get('type')=='function_call_output' else current.get('content')
    if not isinstance(text,str) or expected not in text:return None
    return dict(wire_notice_sha256=hashlib.sha256(expected.encode()).hexdigest(),
        wire_current_sha256=hashlib.sha256(text.encode()).hexdigest(),notice_payload=catalog)
