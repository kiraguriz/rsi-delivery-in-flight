"""TB2-specific information fence, replacing the upstream OSWorld corpus hook.

Only public source/receiver instructions are hashed. Hidden tests and reference
solutions are not read to construct this fence and never enter any role.
"""
import hashlib
import json
import re
import tarfile
from pathlib import Path
from .protocol import SOURCE,TARGET,public_task
from .records import claim,event,sha
from .transport import InfrastructureFailure

_FORBIDDEN = re.compile(r'(?:(?<![\w./-])/(?:tests|solution)(?:/|\b)|(?<![\w./-])/logs/verifier(?:/|\b)|'
                        r'github\.com/[^\s"\x27]*(?:terminal-bench|harbor)|'
                        r'RSIAgent/(?:results|benchmark))',re.I)

def shingles(text):
    words=re.findall(r'\w+',text.lower())
    return {hashlib.sha256(' '.join(words[i:i+12]).encode()).hexdigest()
            for i in range(max(0,len(words)-11))}

class Fence:
    def __init__(self,path):
        self.path=Path(path)
        self.record=json.loads(self.path.read_text())
        self.target=set(self.record['receiver_shingle_hashes'])

    @classmethod
    def prepare(cls,path):
        target=public_task(TARGET)
        claim(path,dict(schema='tb2-public-fence/1',source=SOURCE,receiver=TARGET,
              receiver_public_sha256=hashlib.sha256(target['instruction'].encode()).hexdigest(),
              receiver_shingle_hashes=sorted(shingles(target['instruction'])),
              hidden_material_read=False))
        return cls(path)

    def audit_text(self,text,**kwargs):
        text=str(text)
        hits=[]
        if _FORBIDDEN.search(text):hits.append({'kind':'sealed_evaluator_surface'})
        if TARGET in text or self.target.intersection(shingles(text)):
            hits.append({'kind':'receiver_content_in_source_learning'})
        return hits

    def validate_corpus(self,path,*args,**kwargs):
        if Path(path).resolve()!=self.path.resolve() or json.loads(self.path.read_text())!=self.record:
            raise InfrastructureFailure('Public instruction fence changed')
        return self.record

    def audit_memory(self,files,corpus_path,reject_log,**kwargs):
        self.validate_corpus(corpus_path)
        rejected=[]
        for name,data in files.items():
            path=Path(name)
            hits=self.audit_text(name+'\n'+data.decode(errors='ignore'))
            if path.is_absolute() or '..' in path.parts: hits.append({'kind':'unsafe_memory_path'})
            if hits: rejected.append(dict(file=name,hits=hits))
        if rejected:
            event(reject_log,'memory_quarantined',findings=rejected)
            raise InfrastructureFailure('Source memory failed receiver/evaluator boundary')
        return files

    def audit_transcripts(self,root,**kwargs):
        hits=[]
        for p in sorted(Path(root).rglob('*')):
            if p.is_file() and p.suffix in {'.json','.txt','.py','.sh','.md'}:
                for h in self.audit_text(p.read_text(errors='ignore')):
                    hits.append(dict(file=str(p.relative_to(root)),**h))
        return hits

    def audit_captured(self,root,**kwargs):
        findings=[]
        archive=Path(root)/'materials.tgz'
        if not archive.exists():return [{'kind':'missing_archive'}]
        with tarfile.open(archive,'r:gz') as t:
            for m in t.getmembers():
                raw=t.extractfile(m).read() if m.isfile() else b''
                findings.extend(self.audit_text(m.name+'\n'+raw.decode(errors='ignore')))
        return findings

    def hooks(self):
        from explore.practice_loop import PracticeHooks
        return PracticeHooks(audit_text=self.audit_text,audit_transcripts=self.audit_transcripts,
                audit_memory=self.audit_memory,validate_corpus=self.validate_corpus,
                audit_captured=self.audit_captured)

def guard_program(code):
    if _FORBIDDEN.search(code):
        raise InfrastructureFailure('Model attempted to access a sealed evaluator surface')
