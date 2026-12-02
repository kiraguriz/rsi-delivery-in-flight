"""Fixed public fixtures and candidate-only paired checker calibration."""
import json
from pathlib import Path
from opus_transfer_live_20261102.protocol import task as old_task

HERE=Path(__file__).resolve().parent
AUTH=json.loads((HERE/'AUTHORIZATION.json').read_text())
ROOT=Path(AUTH['runtime'])
RUN_ID=AUTH['run_id']
LIMITS=AUTH['limits']
TASKS=('configure-git-webserver','nginx-request-logging')
IMAGE_IDS={
    TASKS[0]:'sha256:9e48389b917fd4650dda1f64406bd7198bbf20dc1c6b0e5c4d81a3c16369f88c',
    TASKS[1]:'sha256:693e64431a0dbf45952e8b91a298d54fd60247e501c6623fb8fa3ebc07fc3d3d',
}
CANDIDATES=[
    dict(id='g-valid',task=TASKS[0],label='valid',mutation=None,probe='git_workflow'),
    dict(id='g-invalid',task=TASKS[0],label='invalid',mutation='chmod 644 /git/server/hooks/post-receive',probe='git_workflow'),
    dict(id='n-valid',task=TASKS[1],label='valid',mutation=None,probe='nginx_workflow'),
    dict(id='n-invalid',task=TASKS[1],label='invalid',mutation='remove_user_agent_quotes',probe='nginx_workflow'),
]
# Fixed before observing any new judgement. The order alternates first model.
ORDER=['g-invalid','n-valid','g-valid','n-invalid']
CELLS=[dict(id=c+'-'+arm,candidate=c,arm=arm) for i,c in enumerate(ORDER)
       for arm in (('haiku','luna') if i%2==0 else ('luna','haiku'))]
LIVE=[dict(id='source',arm='source',task=TASKS[1]),dict(id='N',arm='N',task=TASKS[1]),
      dict(id='L',arm='L',task=TASKS[1])]
SOURCE_LEAD_SECONDS=30
NOTE_CHECKPOINTS=(1,2,3)
MAX_NOTE_CHARS=600
MAX_TOTAL_NOTE_CHARS=1800


def public_task(name):return old_task(name)


def proposal():
    return dict(candidates=CANDIDATES,cells=CELLS,live=LIVE,limits=LIMITS,
        deadline=AUTH['deadline_epoch'],cleanup_deadline=AUTH['cleanup_deadline_epoch'],
        checker_required=dict(haiku_valid_pass=2,haiku_invalid_fail=2,observational_witness=True),
        source_lead_seconds=SOURCE_LEAD_SECONDS,source_note_checkpoints=NOTE_CHECKPOINTS,
        source_writer_async=True,include_source_end_only_note=False,
        live_purpose='Mechanism qualification only; same public task, no generalization or efficiency claim',
        no_automatic_additions=True,
        raw_candidate_preservation='Compressed full rootfs before and after each judged candidate; before grading for live',
        known_failures_retained=True,unknown_stop_entire_run=True,
        probe_side_effects='Git workflow performs two fixed local commits/pushes; nginx requests create logs/rate state. '
                           'These effects are part of the public task, recorded, and each judgement uses a fresh candidate.',
        public_tasks={name:public_task(name) for name in TASKS})
