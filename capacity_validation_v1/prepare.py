"""Test and bind the capacity probe before the exclusive runtime window."""
import ast
import io
import json
from pathlib import Path
import unittest
from .telemetry import save,utc
from .validator import HERE,TASKS,sha,load

def prepare():
    if (HERE/'FREEZE.json').exists():raise RuntimeError('Existing freeze is immutable')
    for path in HERE.glob('*.py'):ast.parse(path.read_text(),filename=str(path))
    suite=unittest.defaultTestLoader.loadTestsFromNames([
        'capacity_validation_v1.test_telemetry','capacity_validation_v1.test_validator'])
    output=io.StringIO();result=unittest.TextTestRunner(stream=output,verbosity=2).run(suite)
    (HERE/'VALIDATION.log').write_text(output.getvalue())
    if not result.wasSuccessful():raise RuntimeError('Capacity tests failed')
    record={'utc':utc(),'passed':True,'tests_run':result.testsRun,'failures':len(result.failures),
        'errors':len(result.errors),'fake_full_sequence':True,'live_model_calls':0,'live_container_actions':0,
        'validation_log_sha256':sha(HERE/'VALIDATION.log')}
    save(HERE/'VALIDATION.json',record)
    paths=list(HERE.glob('*.py'))+[HERE/'PLAN.json',HERE/'PLAN.zh-CN.md',HERE/'VALIDATION.log',HERE/'VALIDATION.json',HERE/'TELEMETRY_FREEZE.json']
    paths.extend(TASKS/task/'task.toml' for task in sorted({x['task'] for x in load(HERE/'PLAN.json')['containers']}))
    for p,value in load(HERE/'TELEMETRY_FREEZE.json')['files'].items():
        if sha(p)!=value:raise RuntimeError('Already-running telemetry changed')
    save(HERE/'FREEZE.json',{'utc':utc(),'scope':'capacity_probe_only','files':{str(p):sha(p) for p in sorted(paths)},
        'requires_exclusive_completed_handover':True,'new_model_run_authorized_by_this_freeze':False})
    print(json.dumps({'tests_passed':result.testsRun,'freeze_sha256':sha(HERE/'FREEZE.json'),'frozen_files':len(paths)}))

if __name__=='__main__':prepare()
