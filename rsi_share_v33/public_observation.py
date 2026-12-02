"""Conservative pre-grade facts from public programs, never a causal adoption label."""
from pathlib import Path
from rsiagent_return_v3.records import sha, tree


def collect(actor_root, bank):
    actor_root=Path(actor_root);bank=Path(bank);files=tree(bank)
    programs=[];references=[]
    # Only executable public artifacts. Do not open transcript, HTTP or PRIVATE state.
    for path in sorted(actor_root.glob('iter_*/program.*')):
        if not path.is_file() or path.is_symlink():continue
        text=path.read_text(errors='replace');relative=str(path.relative_to(actor_root))
        if '/home/user/.memory' in text or '~/.memory' in text:
            programs.append(dict(path=relative,sha256=sha(path)))
        for name in files:
            if '/home/user/.memory/'+name in text or '~/.memory/'+name in text:
                references.append(dict(memory_path=name,program_path=relative,program_sha256=sha(path)))
    return dict(scope='public executable artifacts and frozen bank manifest only',
                available_memory_files=files,programs_referring_to_memory_directory=programs,
                literal_memory_file_references=references,read_success_confirmed=None,
                adaptation_for_own_task_confirmed=None,causal_benefit_confirmed=None,
                appearance_or_read_is_not_adoption=True,private_history_opened=False,
                grade_values_read=False,prompts_or_memory_content_changed=False)
