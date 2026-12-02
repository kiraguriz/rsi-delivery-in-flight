"""Trusted host-side enrollment; experimental clients have no admin credential."""
import argparse
import hashlib
import hmac
import json
from pathlib import Path
from .common import canonical,claim,sha

def signature(record,key):
    return hmac.new(key.encode(),canonical(record).encode(),hashlib.sha256).hexdigest()

def key_for(cfg):
    p=Path(cfg['admin_key_path'])
    if p.is_symlink() or p.stat().st_mode & 0o077:raise RuntimeError('Admin credential must be private')
    key=p.read_text().strip()
    if hashlib.sha256(key.encode()).hexdigest()!=cfg['admin_key_sha256']:raise RuntimeError('Wrong enrollment authority')
    return key

def enroll(config_path,approval_path):
    # This is an operator action AFTER obtaining authorization and freezing a new run.
    # It does not confer research authorization, change its budget, or start a process.
    cfg=json.loads(Path(config_path).read_text());p=Path(approval_path).resolve()
    a=json.loads(p.read_text())
    if cfg.get('multitask_budget_path'):
        from .bounded import Boundary
        Boundary(cfg).guard('preflight')
        if a.get('run_id')!=cfg.get('multitask_run_id') or a.get('budget_path')!=cfg['multitask_budget_path']:
            raise RuntimeError('Enrollment outside bound stream12 continuation')
    if a.get('authorized') is not True or not a.get('confirmation',{}).get('user_message'):
        raise RuntimeError('An independently authorized frozen run is required')
    record={'approval_path':str(p),'approval_sha256':sha(p),'session_id':cfg['session_id'],'run_id':a['run_id']}
    packet={'record':record,'signature':signature(record,key_for(cfg))}
    dest=Path(cfg['runtime'])/'inbox'/(hashlib.sha256(canonical(record).encode()).hexdigest()+'.json')
    claim(dest,packet);return dest

def verify_packet(path,cfg):
    packet=json.loads(Path(path).read_text());r=packet['record']
    if r['session_id']!=cfg['session_id'] or not hmac.compare_digest(signature(r,key_for(cfg)),packet['signature']):
        raise RuntimeError('Untrusted run enrollment')
    if sha(r['approval_path'])!=r['approval_sha256']:raise RuntimeError('Enrolled approval changed')
    return r

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--approval',required=True)
    a=p.parse_args();print(enroll(a.config,a.approval))
if __name__=='__main__':main()
