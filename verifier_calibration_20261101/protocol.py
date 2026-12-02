from pathlib import Path
from rsi_share_v19.protocol import PROFILE_PATH, PROFILE
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
RUNNER = 'verifier_calibration_20261101'
RUN_ID = 'opus-vercal1'
CORE = 'shared_nrp_v1_36'
LIMITS = dict(budget_usd=0.5,max_requests=200,max_tokens=5_000_000,max_seconds=1800)
AUTHORIZATION = '用户授权三个子代理持续推进：检查员校准、新题筛选、验证经验价值；父代理分配检查员校准上限 $0.5/200 HTTP/500万actual+risk token/30分钟。'
