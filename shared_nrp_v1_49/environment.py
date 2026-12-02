"""Core40 six-guest startup smoke, with the exact formal role quotas."""
import time
from concurrent.futures import ThreadPoolExecutor
from shared_nrp_v1.environment import SharedEnvironment
from .resources import resource_scope

def smoke(resources,runtime,image):
    run='smoke-opus';resources.register(run,'opus',2048)
    envs=[];began=time.monotonic()
    try:
        roles=[('actor','preflight-a'),('actor','preflight-a'),('actor','preflight-b'),
               ('actor','preflight-b'),('writer',None),('verifier',None)]
        for i,(role,flow) in enumerate(roles):
            e=SharedEnvironment('smoke',f'opus-{i}',runtime,image,resources=resources,run_id=run,memory_mb=2048)
            envs.append(e)
            with resource_scope(role,flow):e.start(None,{})
        peak=resources.snapshot()
        if peak['containers']!=6 or peak['memory_mb']!=12288:raise RuntimeError('Six-guest role smoke admission failed')
        with ThreadPoolExecutor(6) as pool:
            checks=list(pool.map(lambda e:e.execute("python -c 'x=bytearray(64*1024*1024);print(len(x))'"),envs))
        if any(r['exit_code']!=0 or '67108864' not in r['output'] for r in checks):
            raise RuntimeError('Six-guest execution smoke failed')
        return {'passed':True,'model_calls':0,'peak_containers':6,'reserved_memory_mb':12288,
                'vm_cpu':6,'vm_memory_gib':10,'role_counts':{'actor':4,'writer':1,'verifier':1},
                'elapsed_seconds':time.monotonic()-began}
    finally:
        for e in envs:e.close()
        resources.finish(run)
