"""One bounded read-only official model-metadata request. No message/count/generation."""
import json
import os
from pathlib import Path
import stat
import urllib.error
import urllib.request

from claude_platform_v1.client import load_config, _key, _NoRedirect
from rsiagent_return_v3.records import claim, utc
from .transport import HERE


def main():
    cfg = load_config(HERE / 'haiku-5-5.toml')
    key_path = Path(cfg['key']['file']).expanduser()
    claim(HERE / 'METADATA_CHECK_SCOPE.json', dict(utc=utc(), authorization='用户要求检查既有 Claude 官方 API Haiku 5.5 配置',
          max_http=1, timeout_seconds=30, max_model_tokens=0, message_calls=0, vm_starts=0,
          endpoint='/v1/models/claude-haiku-5-5', mutation=False))
    key = _key(cfg)
    headers = {'Authorization': 'Bearer ' + key, 'anthropic-version': cfg['api_version']}
    workspace = os.environ.get(cfg['key']['workspace_env'], '').strip()
    if workspace:
        headers['anthropic-workspace-id'] = workspace
    req = urllib.request.Request(cfg['base_url'] + '/models/' + cfg['model'], method='GET', headers=headers)
    result = dict(utc=utc(), url=req.full_url, model=cfg['model'], api_version=cfg['api_version'],
                  key_file_present=key_path.is_file(), key_file_mode=oct(stat.S_IMODE(key_path.stat().st_mode)),
                  profile_sha256=cfg['sha256'], generation_calls=0, model_tokens=0)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=30) as response:
            data = json.loads(response.read(1024 * 1024))
            result.update(status=response.status, metadata={k: data[k] for k in
                ('id', 'type', 'display_name', 'lifecycle', 'max_input_tokens', 'max_tokens', 'capabilities') if k in data})
            result['passed'] = response.status == 200 and data.get('id') == cfg['model']
    except BaseException as exc:
        result.update(passed=False, error_type=type(exc).__name__, status=getattr(exc, 'code', None))
    claim(HERE / 'MODEL_METADATA_CHECK.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'metadata'}, ensure_ascii=False))
    print(json.dumps(result.get('metadata', {}), ensure_ascii=False))


if __name__ == '__main__':
    main()
