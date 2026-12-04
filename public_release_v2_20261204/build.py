"""Select, scan and copy the public release of the delivery-in-flight study.

Run from 10_rsiagent_self_improvement:
    python3 public_release_v2_20261204/build.py scan          # selection and scan report only
    python3 public_release_v2_20261204/build.py copy OUT_DIR  # copy the selected files to OUT_DIR

Tier A: record directories linked from paper drafts 3 and 4 and from the status section of the
root AGENTS.md, plus the run packages; every tracked file is a candidate.
Tier B: other directories that tier-A code imports; only top-level *.py and *.toml files.
Every candidate is scanned; a file that trips a block rule is left out and listed.
"""
import json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.chdir(ROOT)
DIRS = {d for d in os.listdir('.') if os.path.isdir(d) and not d.startswith('.')}
EXTRA_A = {
    'bline_predict_v2_20261118', 'bline_predict_v2_result_v1_20261119', 'ledger_index_v1_20261129',
    'muse_platform_v1_20261118', 'haiku_error_resend_v1_20261113', 'public_release_v1_20261202',
    'public_release_v2_20261204',
}
LINK = [re.compile(r'\.\./([A-Za-z0-9_\-]+)/'), re.compile(r'`([A-Za-z0-9_\-]+_v\d+[A-Za-z0-9_\-]*)[`/]'),
        re.compile(r'10_rsiagent_self_improvement/([A-Za-z0-9_\-]+)/')]

def tracked(paths):
    out = subprocess.run(['git', 'ls-files', '-z', '--'] + sorted(paths), capture_output=True, text=True).stdout
    return [f for f in out.split('\0') if f]

def tier_a():
    seeds = set(EXTRA_A)
    texts = []
    for d in ('paper_draft_v4_20261202', 'paper_draft_v3_20261124'):
        for f in sorted(os.listdir(d)):
            if f.endswith('.md'):
                texts.append(open(os.path.join(d, f), encoding='utf-8').read())
    agents = open('../AGENTS.md', encoding='utf-8').read()
    texts.append(agents.split('## 当前方向与状态')[1].split('## 研究底线')[0])
    for t in texts:
        for rx in LINK:
            seeds |= {m.group(1) for m in rx.finditer(t)}
    seeds |= {'paper_draft_v4_20261202', 'paper_draft_v3_20261124', 'paper_draft_v2_20261118'}
    return {s for s in seeds if s in DIRS}

IMPORT = re.compile(r'^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)', re.M)
IMPMOD = re.compile(r'import_module\(\s*[\'"]([A-Za-z_][A-Za-z0-9_]*)')

def imports_of(files):
    out = set()
    for f in files:
        if f.endswith('.py'):
            s = open(f, encoding='utf-8', errors='ignore').read()
            out |= {m.group(1) for m in IMPORT.finditer(s)} | {m.group(1) for m in IMPMOD.finditer(s)}
    return out & DIRS

def select():
    a = tier_a()
    files = {f: 'A' for f in tracked(a)}
    seen, stack = set(a), sorted(a)
    while stack:
        d = stack.pop()
        dfiles = [f for f in files if f.startswith(d + '/')] if d in a else \
                 [f for f in tracked([d]) if f.count('/') == 1 and f.endswith(('.py', '.toml'))]
        if d not in a:
            for f in dfiles:
                files[f] = 'B'
        for x in sorted(imports_of(dfiles) - seen):
            seen.add(x)
            stack.append(x)
    return a, files

KEY = re.compile(r'(sk-ant-[A-Za-z0-9_\-]{20,}|sk-[A-Za-z0-9]{32,}|AIza[0-9A-Za-z_\-]{30,}|ghp_[A-Za-z0-9]{30,}|xox[bp]-[A-Za-z0-9\-]{20,})')
EMAIL = re.compile(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}')
EMAIL_OK = re.compile(r'(noreply@anthropic\.com|@users\.noreply\.github\.com|@example\.(com|org|invalid)|@localhost)$')
BLOCK_NAME = re.compile(r'(^|/)(test_outputs\.py|solution\.sh|solve\.sh|run-tests\.sh)$|\.jsonl$|(^|/)(transcripts?|sessions?)/|api[-_]?key|^thesis_expansion_20261019/entry_before/|^public_release_v[12]_202612\d\d/(CHECKLIST|PUBLIC_)')
REASONING = re.compile(r'"(reasoning|reasoning_content|thinking|encrypted_content)"\s*:\s*"[^"]{40,}')
NOTE_TEXT = re.compile(r'"(note_text|note_body|memory_text|experience_text)"\s*:\s*"[^"]{40,}')
HOME = os.path.expanduser('~')  # the original machine's home directory

def scan(files):
    blocked, flags = {}, {'home_path': [], 'user_quote': [], 'large': []}
    for f in sorted(files):
        reasons = []
        if BLOCK_NAME.search(f):
            reasons.append('name')
        try:
            raw = open(f, 'rb').read()
        except OSError:
            reasons.append('unreadable'); blocked[f] = reasons; continue
        if len(raw) > 5_000_000:
            flags['large'].append(f)
        s = raw.decode('utf-8', errors='ignore')
        if KEY.search(s):
            reasons.append('key-like string')
        emails = {e for e in EMAIL.findall(s) if not EMAIL_OK.search(e)}
        if emails:
            reasons.append('email: ' + ', '.join(sorted(emails))[:120])
        if REASONING.search(s):
            reasons.append('model reasoning field')
        if NOTE_TEXT.search(s):
            reasons.append('note text field')
        if reasons:
            blocked[f] = reasons
            continue
        if HOME in s:
            flags['home_path'].append(f)
        if '用户原话' in s or '用户答' in s or '用户说' in s:
            flags['user_quote'].append(f)
    return blocked, flags

def main():
    a, files = select()
    blocked, flags = scan(files)
    kept = sorted(f for f in files if f not in blocked)
    size = sum(os.path.getsize(f) for f in kept)
    report = {
        'tier_a_dirs': sorted(a),
        'tier_b_dirs': sorted({f.split('/')[0] for f in kept if files[f] == 'B'}),
        'files_kept': len(kept), 'bytes_kept': size,
        'blocked': blocked, 'flags': {k: v for k, v in flags.items()},
    }
    json.dump(report, open(os.path.join(HERE, 'SCAN_REPORT.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(kept, open(os.path.join(HERE, 'MANIFEST.json'), 'w', encoding='utf-8'), indent=0)
    print('tier A', len(a), 'tier B', len(report['tier_b_dirs']), 'kept', len(kept), 'bytes', size,
          'blocked', len(blocked), {k: len(v) for k, v in flags.items()})
    if len(sys.argv) > 2 and sys.argv[1] == 'copy':
        out = os.path.abspath(sys.argv[2])
        for f in kept:
            dst = os.path.join(out, f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(f, dst)
        for src, name in (('PUBLIC_README.md', 'README.md'), ('PUBLIC_LICENSE', 'LICENSE'),
                          ('PUBLIC_LICENSE_DOCS.md', 'LICENSE-DOCS.md')):
            shutil.copy2(os.path.join(HERE, src), os.path.join(out, name))
        print('copied to', out)

if __name__ == '__main__':
    main()
