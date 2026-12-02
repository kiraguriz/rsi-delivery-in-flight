"""The B line's tasks: where each one lives and its public side, in the form rsi_original_v1_20261109.protocol.task gives.

Folders as opus_effort_screen_v1_20261106 used them on 2026-11-07 (that screen's practice-like attempts, with the stop
tool and a Haiku Verifier, are where the candidates' p comes from). Only task.toml and instruction.md are read; the
native grader takes the tests from these folders itself. Every task is checked against the shared exclusion list
(cleanup_followup_20261103/TASK_EXCLUSIONS.json) before it is used, and against the machine layout (1 CPU, 2G).

The original is not run on the B line, so a task has no target inputs to keep out of practice containers.
"""
import json
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
EXCLUSIONS = HERE.parent / 'cleanup_followup_20261103' / 'TASK_EXCLUSIONS.json'

TASKS = {
    # name: (folder under BASE, short name for run ids, earlier no-note results by Actor effort: the 11/07 screen's at
    # low / medium for the B line's points; Luna high from opus_effort_screen_v1_20261106's table for the max screen's)
    'llm-inference-batching-scheduler': ('nonsecurity-screen2/tasks/llm-inference-batching-scheduler', 'sched',
                                         dict(low='1/4', medium='1/4')),
    'largest-eigenval': ('tb2-screen15-preparation/tasks/largest-eigenval', 'eig', dict(low='1/4', medium='1/4')),
    'tune-mjcf': ('tb2-screen15-preparation/tasks/tune-mjcf', 'mjcf', dict(low='1/4', medium='3/4')),
    'code-from-image': ('nonsecurity-screen2/tasks/code-from-image', 'cfi', dict(low='4/4', medium='3/4')),
    'pytorch-model-cli': ('tb2-screen15-preparation/tasks/pytorch-model-cli', 'ptcli', dict(low='3/4', medium='4/4')),
    # Candidates of the max screen (task_screen_max_v1_20261115): under 75% at Luna high, 1 CPU and 2G, a limit of
    # at most 1,800 s, no shortcut known
    'sparql-university': ('continuous-memory-v2-live4/tasks/sparql-university', 'sparql',
                          dict(high='17/24 (opus-hard-screen7 and opus-sparql-note1)')),
    'raman-fitting': ('nonsecurity-screen1/tasks/raman-fitting', 'raman', dict(high='under 75%')),
    'polyglot-c-py': ('nonsecurity-screen1/tasks/polyglot-c-py', 'poly', dict(high='under 75%')),
    'make-doom-for-mips': ('nonsecurity-screen1/tasks/make-doom-for-mips', 'doom', dict(high='under 75%')),
    'path-tracing': ('nonsecurity-screen1/tasks/path-tracing', 'path', dict(high='0/4 (opus-hard-screen7)')),
}
SHORT = {name: entry[1] for name, entry in TASKS.items()}


def excluded():
    data = json.loads(EXCLUSIONS.read_text())
    return set(data['security']['tasks']) | set(data['bio']['tasks']) | set(
        t if isinstance(t, str) else t.get('task') for t in data.get('pending_user_decision', {}).get('tasks', []))


def task(name):
    """The public side of a task: instruction, image, its own time limit. Tests and solution are not read."""
    if name not in TASKS:
        raise ValueError('Not a task of the B line: ' + str(name))
    if name in excluded():
        raise ValueError('On the shared exclusion list: ' + name)
    folder = BASE / TASKS[name][0]
    meta = tomllib.loads((folder / 'task.toml').read_text())
    seconds = int(meta['agent']['timeout_sec'])
    env = meta['environment']
    if seconds != int(meta['verifier']['timeout_sec']) or env.get('cpus') != 1 or env.get('memory') != '2G':
        raise ValueError('Task limits are not what this machine layout assumes: ' + name)
    return dict(task=name, dir=str(folder), metadata=meta, image=env['docker_image'],
                instruction=(folder / 'instruction.md').read_text(), agent_seconds=seconds, target_inputs=())
