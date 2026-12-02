"""Each sampling iteration is billed once; top-level usage excludes compaction."""
from claude_platform_v1.accounting import usage_cost as single_cost


def usage_cost(raw, prices):
    if not isinstance(raw, dict) or raw.get('iterations') is None:
        return single_cost(raw, prices)
    iterations = raw['iterations']
    if not isinstance(iterations, list) or not iterations:
        return None
    parts = []
    for row in iterations:
        if not isinstance(row, dict) or row.get('type') not in ('message', 'compaction'):
            return None
        value = single_cost(row, prices)
        if value is None:
            return None
        parts.append(dict(type=row['type'], **value))
    return dict(input_tokens=sum(v['input_tokens'] for v in parts),
                output_tokens=sum(v['output_tokens'] for v in parts),
                total_tokens=sum(v['total_tokens'] for v in parts),
                estimated_usd=round(sum(v['estimated_usd'] for v in parts), 9),
                tier=parts[0]['tier'] if len({v['tier'] for v in parts}) == 1 else 'per_iteration',
                iterations=parts, top_level_added=False)
