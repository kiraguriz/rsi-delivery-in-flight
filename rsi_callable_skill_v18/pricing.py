"""Reviewed route-local Standard/30-minute cache pricing; shared sources unchanged.

Checked 2026-10-29 from the official model and prompt-caching documentation:
https://developers.openai.com/api/docs/models/gpt-6-luna
https://developers.openai.com/api/docs/guides/prompt-caching
https://developers.openai.com/api/reference/python/resources/responses/methods/create

The model page lists short cache writes at $0.125/M, and doubles input/cache
rates above 272K input. Thus long 30m writes are $0.25/M. The cache guide calls
30m the omitted-TTL default. service_tier=default explicitly selects Standard;
omitting it would select auto and could inherit a project's Fast default.
"""
import copy
import dataclasses
import hashlib
from pathlib import Path

CHECKED='2026-10-29'
SOURCES=(
    'https://developers.openai.com/api/docs/models/gpt-6-luna',
    'https://developers.openai.com/api/docs/guides/prompt-caching',
    'https://developers.openai.com/api/reference/python/resources/responses/methods/create')
LONG_CACHE_WRITE_USD_PER_MILLION=0.25


class PricingError(ValueError):pass


def overlay(profile):
    """Copy only the missing long cache-write price, retain source hash/path."""
    if getattr(profile,'name',None)!='gpt-6-luna':return profile
    prices=copy.deepcopy(profile.prices)
    if prices.get('currency')!='USD' or prices.get('per_tokens')!=1000000:
        raise PricingError('Reviewed overlay requires USD per million tokens')
    if prices.get('long_context_above')!=272000 or prices.get('long',{}).get('input')!=0.20:
        raise PricingError('Long-context price basis changed; review required')
    if prices['long'].get('cache_write') is None:
        prices['long']['cache_write']=LONG_CACHE_WRITE_USD_PER_MILLION
    elif prices['long']['cache_write']!=LONG_CACHE_WRITE_USD_PER_MILLION:
        raise PricingError('Long cache-write rate differs from reviewed overlay')
    params=copy.deepcopy(profile.params)
    if params.get('service_tier','default')!='default':
        raise PricingError('Round requires explicit Standard service tier')
    params['service_tier']='default'
    validate_request(params)
    return dataclasses.replace(profile,prices=prices,params=params)


def metadata(profile):
    source=Path(__file__).resolve()
    return dict(schema='skill-route-price-overlay/1',checked=CHECKED,sources=list(SOURCES),
        path=str(source),sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        original_profile_path=profile.path,original_profile_sha256=profile.sha256,
        only_price_replacement={'long.cache_write':LONG_CACHE_WRITE_USD_PER_MILLION},
        basis='0.125 USD/M short 30m cache writes times 2 long-context multiplier',
        request_service_tier='default',prompt_cache_ttl='30m (omitted API default)',
        risk_input_reservation='full context_window, not measured count or input_hard_cap',
        nondefault_returned_service_tier='reject, retain unknown cash reservation')


def validate_request(body):
    """Reject any alternate tier/TTL before network; inspect structured controls."""
    if body.get('service_tier','default')!='default':raise PricingError('Non-Standard service tier is outside frozen pricing')
    def walk(value):
        if isinstance(value,dict):
            if 'prompt_cache_retention' in value:
                raise PricingError('Legacy prompt_cache_retention is outside frozen pricing')
            for key,item in value.items():
                if key in ('prompt_cache_options','prompt_cache_breakpoint'):
                    if not isinstance(item,dict):raise PricingError('Invalid cache controls')
                    if item.get('ttl','30m')!='30m':raise PricingError('Only default 30m cache writes are priced')
                walk(item)
        elif isinstance(value,list):
            for item in value:walk(item)
    walk(body)


def response_issue(response):
    """Missing tier is compatible with explicit Standard request; contrary tier is not."""
    tier=response.get('service_tier') if isinstance(response,dict) else None
    if tier not in (None,'default'):return 'Returned non-Standard service tier: '+str(tier)
    return None
