"""v2.1.1 mechanical contracts. No model calls, retries, or semantic decisions."""
import copy

class ContractError(ValueError):
    pass

def strings(value, field, *, nonempty=False):
    if not isinstance(value, list) or any(not isinstance(x, str) or not x for x in value) or (nonempty and not value):
        raise ContractError(field + ': expected string array')
    return value

def exposure_view(exposures):
    """Every known dispatch remains addressable; entries are deduplicated, events are not."""
    entries, dispatches = {}, []
    for x in exposures:
        rid=x['entry']['revision_id']; entries[rid]=copy.deepcopy(x['entry'])
        dispatches.append({'id':x['id'],'request_id':x['request_id'], 'revision_id':rid,
                           'claim_key':x['entry']['claim_key']})
    return dispatches, list(entries.values())

def evidence_groups(public):
    """Atomic action/observation groups, newest first; never retain an orphan check pair."""
    groups={}; order=[]
    for e in public:
        call=e.get('metadata',{}).get('call_id')
        k=call or e['id']
        if k not in groups: groups[k]=[];order.append(k)
        groups[k].append(e)
    return [groups[k] for k in reversed(order)]

def normalize_proposal(proposal, scope, public, exposures, visible):
    if not isinstance(proposal,dict): raise ContractError('object required')
    if set(proposal)-{'operations','checks'}: raise ContractError('unknown top-level fields')
    if any(not isinstance(proposal.get(k),list) for k in ('operations','checks')):
        raise ContractError('operations/checks arrays required; missing is not empty')
    result=copy.deepcopy(proposal); by_id={e['id']:e for e in public}
    revisions={e['revision_id']:e for e in visible}
    revisions.update({x['entry']['revision_id']:x['entry'] for x in exposures})
    for op in result['operations']:
        if not isinstance(op,dict): raise ContractError('operation object required')
        if op.get('op') not in {'add','revise','retract'}: raise ContractError('operation enum')
        if op['op']=='retract':
            entry=revisions.get(op.get('expected_revision'))
            if not entry: raise ContractError('unknown retraction revision')
            if 'claim_key' in op and op['claim_key']!=entry['claim_key']: raise ContractError('retraction claim mismatch')
            op['claim_key']=entry['claim_key']
        else:
            for k in ('claim_key','claim','procedure','check'):
                if not isinstance(op.get(k),str) or not op[k].strip(): raise ContractError('operation '+k)
            if 'scope_keys' in op:
                keys=strings(op.pop('scope_keys'),'scope_keys',nonempty=True)
                if 'scope' in op or any(k not in scope for k in keys): raise ContractError('ambiguous/unknown scope')
                if 'families' not in keys: raise ContractError('scope must retain demonstrated family')
                op['scope']=copy.deepcopy(scope)
            supplied=op.get('scope')
            if not isinstance(supplied,dict) or not supplied or 'families' not in supplied:
                raise ContractError('scope must retain demonstrated family')
            if any(k not in scope or type(v) is not type(scope[k]) or v!=scope[k] for k,v in supplied.items()):
                raise ContractError('scope value differs from demonstrated typed identity')
            # Minimal method only narrows to all demonstrated identity fields. Broadening
            # across family/platform/architecture requires a separate future intervention.
            op['scope']=copy.deepcopy(scope)
        strings(op.get('evidence_refs'),'operation refs',nonempty=True)
        if not isinstance(op.get('evidence_quotes'),dict): raise ContractError('operation quotes')
        strings(op.get('tags',[]),'tags');strings(op.get('dependencies',[]),'dependencies')
        if any(k in op for k in ('semantic_verified','source_id','revision_id')): raise ContractError('program-owned identity')
        if op['op']!='add':
            rid=op.get('expected_revision'); entry=revisions.get(rid)
            if not entry or entry['claim_key']!=op['claim_key']: raise ContractError('unknown parent revision')
            if 'entry_id' in op and op['entry_id']!=entry['id']: raise ContractError('parent identity mismatch')
            op['entry_id']=entry['id']
    for c in result['checks']:
        if not isinstance(c,dict) or type(c.get('adopted')) is not bool: raise ContractError('check adopted boolean')
        if c.get('result') not in {'support','refute','unknown'}: raise ContractError('check result enum')
        if not isinstance(c.get('claim_key'),str): raise ContractError('claim key string')
        refs=strings(c.get('evidence_refs'),'check refs',nonempty=True)
        if not isinstance(c.get('evidence_quotes'),dict): raise ContractError('check quotes')
        action=by_id.get(c.get('action_ref'))
        if not action or action['kind']!='action' or action['id'] not in refs: raise ContractError('actual action required')
        call=action.get('metadata',{}).get('call_id')
        if not call or not any(by_id.get(r,{}).get('kind')=='observation' and
            by_id[r].get('metadata',{}).get('call_id')==call for r in refs):
            raise ContractError('action and observation must share actual generating request')
        requested=c.pop('revision_id',None)
        if requested or c.get('exposure_id') or c['adopted']:
            candidates=[x for x in exposures if x['request_id']==call and x['entry']['claim_key']==c['claim_key']
                        and (not requested or x['entry']['revision_id']==requested)]
            if c.get('exposure_id'): candidates=[x for x in candidates if x['id']==c['exposure_id']]
            if len(candidates)!=1: raise ContractError('no unique exposure in the action-generating request')
            c['exposure_id']=candidates[0]['id']
    return result

def verdict_indices(verdict, operations, checks):
    if not isinstance(verdict,dict): raise ContractError('verdict object')
    out=[]
    for key,items in [('accepted_operations',operations),('accepted_checks',checks)]:
        ids=verdict.get(key)
        if not isinstance(ids,list) or any(type(i)is not int or not 0<=i<len(items) for i in ids) or len(ids)!=len(set(ids)):
            raise ContractError('invalid/duplicate verifier indices: '+key)
        out.append(ids)
    return out

def admit_items(proposal, scope, public, exposures, visible):
    """Reject bad siblings separately; retain a lossless original-index map."""
    if not isinstance(proposal,dict) or any(not isinstance(proposal.get(k),list) for k in ('operations','checks')):
        raise ContractError('operations/checks arrays required; missing is not empty')
    admitted={'operations':[],'checks':[]}; mapping={'operations':[],'checks':[]}; rejected=[]
    for field in ('operations','checks'):
        for i,item in enumerate(proposal[field]):
            one={'operations':[],'checks':[]};one[field]=[item]
            try:
                valid=normalize_proposal(one,scope,public,exposures,visible)[field][0]
            except (ValueError,TypeError,KeyError) as exc:
                rejected.append({'kind':field,'original_index':i,'reason':str(exc)});continue
            admitted[field].append(valid);mapping[field].append(i)
    return admitted,mapping,rejected
