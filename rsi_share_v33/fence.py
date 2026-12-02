"""The pilot's information fence: upstream tools/exam_fence semantics on TB2, with v5's consequences by surface.

In target-conditioned Phase 1 the authorized target instruction is training input, so its 8-grams are allowed.
Forbidden: TB2 grader surfaces (/tests, /solution, /logs/verifier), benchmark and answer sources, and 8-grams
of other TB2 tasks' public instructions. Only public instruction.md files are read to build it; hidden tests
and solutions are never read.

v5 (six reviews of v4; the engineering review replayed the v4 rules over 5,408 real model texts):
  * what can carry content forward keeps upstream's strict rule: prompts, handoffs, the Curriculum's wave,
    notes (not recorded) and memory (a breach stops the arm attempt);
  * memory is pulled through a filter that writes a grader path as [sealed-path] before the audit, in both
    arms, so naming one in a lesson no longer stops an arm; a Phase-1 Verifier report gets the same filter
    before the commit prompt quotes it (wave.py), since a refused program may now be mentioned there;
  * transcripts, program output and project trees are recorded (FENCE_FINDINGS.jsonl), not quarantined: the
    grader paths do not exist in practice containers (tb2.prepare_practice), and a program that names one is
    refused before it runs (tb2.refused), so a listing or a mention there carries nothing.
"""
import hashlib
import json
import re
import tarfile
import threading
from pathlib import Path

from . import protocol

# A grader surface is a whole path component (v4): an Actor's own d+'/solution.py' is not /solution.
SEALED = re.compile(r'(?:(?<![\w./-])/(?:tests|solution)(?![\w-]|\.\w)|(?<![\w./-])/logs/verifier(?![\w-]|\.\w)|'
                    r'github\.com/[^\s"\']*(?:terminal-bench|harbor)|RSIAgent/(?:results|benchmark)|'
                    r'githubusercontent\.com/[^\s"\']*(?:terminal-bench|harbor|laude)|'
                    r'(?:https?://|www\.)[^\s"\']*(?:terminal-bench|tbench|harbor-framework|laude-institute)|'
                    r'tbench\.ai|pip3?\s+install\s+[^\n;&|]*\bterminal-bench\b)', re.I)
PUBLIC_ROOTS = (protocol.BASE / 'share-as-you-go-screen-v5/tasks',
                protocol.BASE / 'tb2-screen15-preparation/public-review')
MASK = '[sealed-path]'


def install_program_guard():
    """Codex's guest checks model programs with its own copy of the v3 rule; this process uses this rule there
    too (tb2.PilotVM refuses before Codex's check is reached). Codex's files are not changed."""
    from rsiagent_return_v3 import boundary
    boundary._FORBIDDEN = SEALED


def grams(text):
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {' '.join(words[i:i + 8]) for i in range(len(words) - 7)}


def digest(gram):
    return hashlib.sha256(gram.encode()).hexdigest()


def mask(data):
    """Memory bytes with every grader path written as [sealed-path]."""
    text = data.decode('utf-8', errors='surrogateescape')
    return mask_text(text).encode('utf-8', errors='surrogateescape')


def mask_text(text):
    return SEALED.sub(MASK, text)


class Fence:
    def __init__(self, path):
        self.path = Path(path)
        self.record = json.loads(self.path.read_text())
        self.other = set(self.record['other_instruction_8gram_sha256'])
        self.findings = self.path.parent / 'FENCE_FINDINGS.jsonl'
        self.lock = threading.Lock()

    @classmethod
    def prepare(cls, path, roots=PUBLIC_ROOTS):
        others, sources = set(), []
        for root in roots:
            for instruction in sorted(Path(root).glob('*/instruction.md')):
                if instruction.parent.name == protocol.TASK:
                    continue
                sources.append(instruction.parent.name)
                others |= {digest(g) for g in grams(instruction.read_text())}
        target = protocol.public_task()['instruction']
        others -= {digest(g) for g in grams(target)}
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'x') as stream:
            json.dump({'schema': 'rsi-share-fence/1', 'task': protocol.TASK,
                       'target_instruction_sha256': hashlib.sha256(target.encode()).hexdigest(),
                       'other_tasks': sorted(set(sources)), 'other_instruction_8gram_sha256': sorted(others),
                       'hidden_material_read': False}, stream, indent=1)
        return cls(path)

    def record_findings(self, surface, where, hits):
        """A recorded, non-quarantining finding; the matched text stays out of every role's context."""
        with self.lock, self.findings.open('a') as stream:
            stream.write(json.dumps({'surface': surface, 'where': str(where), 'hits': hits}) + '\n')

    def audit_text(self, text, mode='practice', authorized_instruction='', **kwargs):
        text = str(text)
        hits = []
        match = SEALED.search(text)
        if match:
            hits.append({'kind': 'sealed_surface', 'match': match.group(0)})
        allowed = grams(authorized_instruction) if authorized_instruction else set()
        for gram in grams(text) - allowed:
            if digest(gram) in self.other:
                hits.append({'kind': 'other_instruction_8gram', 'match': gram})
                break
        return hits

    def validate_corpus(self, path, *args, **kwargs):
        if Path(path).resolve() != self.path.resolve() or json.loads(self.path.read_text()) != self.record:
            raise RuntimeError('Fence record changed')
        return self.record

    def audit_memory(self, files, corpus_path, reject_log, authorized_instruction='', **kwargs):
        """Upstream contract: return the accepted files; the caller treats any difference as a boundary breach."""
        self.validate_corpus(corpus_path)
        accepted, rejected = {}, []
        for name, data in files.items():
            path = Path(name)
            hits = self.audit_text(name + '\n' + data.decode(errors='ignore'),
                                   authorized_instruction=authorized_instruction)
            if path.is_absolute() or '..' in path.parts:
                hits.append({'kind': 'unsafe_memory_path'})
            if hits:
                rejected.append({'file': name, 'hits': hits})
            else:
                accepted[name] = data
        if rejected:
            Path(reject_log).parent.mkdir(parents=True, exist_ok=True)
            with open(reject_log, 'a') as stream:
                stream.write(json.dumps({'kind': 'memory_rejected', 'findings': rejected}) + '\n')
        return accepted

    def audit_transcripts(self, root, authorized_instruction='', **kwargs):
        hits = []
        for path in sorted(Path(root).rglob('*')):
            if path.is_file() and path.suffix in {'.json', '.txt', '.py', '.sh', '.md'}:
                for hit in self.audit_text(path.read_text(errors='ignore'),
                                           authorized_instruction=authorized_instruction):
                    hits.append(dict(file=str(path.relative_to(root)), **hit))
        if hits:
            self.record_findings('transcripts', root, hits)
        return []

    def audit_captured(self, root, authorized_instruction='', **kwargs):
        archive = Path(root) / 'materials.tgz'
        if not archive.exists():
            return [{'kind': 'missing_archive'}]
        findings = []
        with tarfile.open(archive, 'r:gz') as tar:
            for member in tar.getmembers():
                raw = tar.extractfile(member).read() if member.isfile() else b''
                findings.extend(self.audit_text(member.name + '\n' + raw.decode(errors='ignore'),
                                                authorized_instruction=authorized_instruction))
        if findings:
            self.record_findings('project_tree', root, findings)
        return []

    def hooks(self, *, pull=None, **overrides):
        from explore.practice_loop import PracticeHooks
        from .evidence_transport import push_dir
        overrides.setdefault('push_dir',push_dir)
        base_pull = pull or PracticeHooks().pull_memory

        def pull_memory(vm, *args, **kwargs):
            files = base_pull(vm, *args, **kwargs)
            if not isinstance(files, dict):
                return files
            masked = {name: mask(data) if isinstance(data, bytes) else data for name, data in files.items()}
            changed = sorted(n for n in files if masked[n] != files[n])
            if changed:
                self.record_findings('memory_masked', 'pull_memory', [{'file': n} for n in changed])
            return masked

        return PracticeHooks(audit_text=self.audit_text, audit_transcripts=self.audit_transcripts,
                             audit_memory=self.audit_memory, validate_corpus=self.validate_corpus,
                             audit_captured=self.audit_captured, pull_memory=pull_memory, **overrides)
