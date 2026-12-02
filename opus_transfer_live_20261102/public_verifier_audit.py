"""Select only the verifier's public verdict/findings, never its private transcript."""
from . import protocol as p
from .analyze import read, save, sha


def main():
    summary = read(p.HERE / 'analysis/summary.json')
    rows = []
    for row in summary['positions']:
        reports = []
        root = p.OUTPUT / 'positions' / row['id'] / 'actor'
        for file in sorted(root.glob('iter_*/verify2.json')):
            envelope = read(file)
            reports.append(dict(file=str(file), sha256=sha(file), iteration=file.parent.name,
                                verdict=envelope.get('verdict'), public_findings=envelope.get('findings')))
        checks = []
        for file in sorted(root.glob('iter_*/checks.json')):
            data = read(file)
            checks.append(dict(file=str(file), total=len(data.get('results', [])),
                passed=sum(x.get('passed') is True for x in data.get('results', [])),
                rejected=len(data.get('rejections', [])),
                pass_with_stderr=[dict(desc=x.get('desc'), output=x.get('output')) for x in data.get('results', [])
                                 if x.get('passed') and 'No such file or directory' in x.get('output', '')]))
        final = reports[-1]['verdict'] if reports else None
        rows.append(dict(position=row['id'], native_reward=row['reward'], final_public_verdict=final,
                         reports=reports, checks=checks,
                         pass_native_fail=(final == 'pass' and row['reward'] == 0)))
    result = dict(read_after_score_unblinding=True, private_transcripts_excluded=True, positions=rows)
    save(p.HERE / 'analysis/PUBLIC_VERIFIER_AUDIT.json', result)
    for row in rows:
        print(row['position'], 'native', row['native_reward'], 'public verdicts',
              [r['verdict'] for r in row['reports']], 'disagreement', row['pass_native_fail'])


if __name__ == '__main__':
    main()
