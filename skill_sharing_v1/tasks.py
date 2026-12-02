"""Host-only deterministic task fixtures. NEVER mount this module into an actor.

Only materialize_public's output is actor-visible. References and hidden fixtures
stay on the host; a fresh spec object is returned to avoid shared mutations.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

TASK_IDS = ("source_A", "source_B", "dev_A", "dev_B", "holdout_A1", "holdout_A2",
            "holdout_B1", "holdout_B2", "holdout_AB1", "holdout_AB2")

_COMMON = """Write /work/solution.py. Invocation: python /work/solution.py INPUT_DIR OUTPUT_JSON.
In this environment INPUT_DIR is /public/data and OUTPUT_JSON is /work/output.json:
python /work/solution.py /public/data /work/output.json
The task description is /public/task.md; the sample result is /public/public_expected.json.
Your submission includes solution.py and UTF-8 .py/.json/.txt/.md dependencies
under /work (including memory/skill_A.py if present). Grading copies them into a
fresh isolated environment; no symlinks are followed. Each file is limited to
256 KiB and the submission total to 2 MiB. The program need not be self-contained.
Read only the supplied INPUT_DIR and submitted dependencies; write one UTF-8 JSON object to OUTPUT_JSON.
Use Python standard library only. Inputs are UTF-8; CSV has a header and JSONL
has one object per nonempty line. Config is config.json. Missing files are not
part of the input domain. Do not depend on the sample's values, names or dates.
The same program will run on separate unseen inputs satisfying these rules.
Output fields must match the specified schema exactly. JSON object key order
does not matter; all output lists must use the specified ascending lexical order.
Durations are integer seconds. All timestamps use ISO 8601 seconds with an explicit
UTC offset or Z; no fractional seconds. Invalid timestamps include missing offsets.
Intervals are [start,end); end <= start is invalid. Parse and validate BEFORE
clipping to the config window; empty intersections are valid but contribute zero.
Decimal outputs (money and weighted means) are STRINGS with exactly two decimal
places, rounded once on the final aggregate using ROUND_HALF_UP. No numeric tolerance.
Unless a task explicitly describes malformed fields, other fields have their stated
types and valid values. Empty input tables and zero-length output lists are valid.
The public sample is data/ and its output is public_expected.json. You may use it
for self-checking, but your program must implement the rules for arbitrary inputs.
"""

_VERSION = """Version resolution: group by the stated business key. Choose the largest
nonnegative integer version, then the largest source priority (config.priorities).
All sources are listed there. Among rows tied on BOTH rank components, identical
semantic contents collapse. A deleted row's semantic contents are only deleted=true;
its other values are ignored. If multiple distinct contents remain, report the key
as a conflict and exclude it from active AND deleted outputs. Otherwise apply the
selected row, including deletion; never fall back to an older valid/nondeleted row.
Do not let input file/row order break a tie. Ignore lower-ranked disagreements.
"""

_DETAILS = {
"source_A": """Task: device state interval summary. Files: records.csv with
device_id,start,end,value (value is a finite decimal string), config.json with
window_start/window_end. Same-device valid intervals never overlap, but may touch.
For every device_id appearing in the CSV, clip valid intervals, sum seconds, and
calculate sum(value*seconds)/sum(seconds). Invalid time rows count once in invalid;
their values contribute nothing. Include devices with zero seconds and mean null.
Output: {"devices":[{"device_id":str,"seconds":int,"weighted_mean":str|null}],
"invalid":int}. Sort devices by device_id.
""",
"source_B": _VERSION + """Task: latest directory. Files: left.jsonl and right.jsonl;
each row has item_id:str, version:int, source:str, deleted:bool, payload:object.
All versions valid; payload equality is structural JSON equality (all values strings).
Resolve by item_id. Output {"active":[{"item_id":str,"payload":object}],
"deleted":[str],"conflicts":[str]}; active sorted by item_id, other lists lexical.
""",
"dev_A": """Task: daily reservation duration. records.jsonl rows have resource_id,
begin,finish (strings). config has window_start/window_end and report_offset_minutes
(integer fixed offset; no DST). Clip valid intervals then split at report-local
midnights. Different reservations add even when overlapping. Emit only positive
daily totals. Invalid time rows count once in invalid. Output
{"daily":[{"resource_id":str,"date":"YYYY-MM-DD","seconds":int}],"invalid":int}.
Sort daily by (resource_id,date). Do not emit empty dates or zero totals.
""",
"dev_B": _VERSION + """Task: inventory merge. snapshot.csv and delta.jsonl have
warehouse_id,sku,version,source,deleted,quantity. CSV version/quantity are integer
strings and deleted is 0/1; JSONL uses integers/booleans. Quantities are nonnegative.
Resolve by (warehouse_id,sku); quantity is the nondeleted semantic content.
Output {"stock":[{"warehouse_id":str,"sku":str,"quantity":int,"is_new":bool}],
"deleted":[{"warehouse_id":str,"sku":str}],
"conflicts":[{"warehouse_id":str,"sku":str}]}.
is_new means the key never appeared in snapshot, even a deleted snapshot row counts.
Sort each list by (warehouse_id,sku).
""",
"holdout_A1": """Task: daily service billing. customers.json is a list of
{customer_id:str,services:[{start:str,end:str}]} with unique customer IDs. Config has
window_start/window_end, report_offset_minutes and rates mapping YYYY-MM-DD to
finite nonnegative decimal hourly rate strings, covering every contributing date.
Per customer, clip valid intervals and take their UNION, so overlap is billed once.
Split that union at report-local midnight; amount = seconds*hourly_rate/3600,
rounded after each customer/day aggregate. Invalid service intervals count once
globally. Output {"daily":[{"customer_id":str,"date":str,"seconds":int,
"amount":str}],"invalid":int}, sorted (customer_id,date), positive seconds only.
""",
"holdout_A2": """Task: net device uptime. running.csv and maintenance.csv each have
device_id,start,end. Config has window_start/window_end. For each device appearing
in EITHER file (including invalid rows), union clipped running intervals, union
clipped maintenance intervals, and subtract their intersection from running.
Output {"devices":[{"device_id":str,"seconds":int,"status":str}],
"invalid":{"running":int,"maintenance":int}}. Sort devices by device_id.
Status: no_running if clipped running union is empty; fully_covered if running
is positive but net is zero; positive otherwise. Count invalid rows per file.
""",
"holdout_B1": _VERSION + """Task: price reconciliation. a.csv,b.csv,c.csv have
product_id,currency,version,source,deleted,price. deleted is 0/1; version is a string
of one or more ASCII digits (leading zeros allowed). Currency must be nonempty.
A row with empty currency or invalid version is invalid and excluded before
resolution, counted ONCE. Otherwise price is finite nonnegative decimal with at
most two fractional digits on nondeleted rows; deleted rows may have blank price.
Resolve by (product_id,currency); prices compare as decimals, so 10.0 equals 10.00.
Output {"prices":[{"product_id":str,"currency":str,"price":str}],
"deleted":[{"product_id":str,"currency":str}],
"conflicts":[{"product_id":str,"currency":str}],"invalid":int}.
All lists sort by (product_id,currency). Render price as two-place decimal string.
""",
"holdout_B2": _VERSION + """Task: customer/order reconciliation. customers.jsonl
has customer_id,region,version:int,source,deleted:bool,segment:str. Resolve by
(customer_id,region), segment is the nondeleted semantic content. orders.csv has
order_id,customer_id,region,amount (finite nonnegative decimal, at most 2 decimals).
Deduplicate orders by order_id: same customer_id,region and decimal amount is
identical. If an order_id has distinct contents, exclude ALL its rows and put the
ID in order_conflicts. For each remaining unique order, join resolved customer.
Group matched orders by segment (count orders and sum amounts). Unmatched reasons
are conflict if customer key conflicted, deleted if selected deleted, missing if
key never existed. Output {"segments":[{"segment":str,"orders":int,"amount":str}],
"unmatched":[{"order_id":str,"reason":str}],"order_conflicts":[str]}.
Sort segments by segment, unmatched by order_id, conflicts lexical. No empty groups.
""",
"holdout_AB1": _VERSION + """Task: revised booking daily duration. bookings.jsonl
has booking_id,resource_id,version:int,source,deleted:bool,start,end. Resolve by
booking_id FIRST; nondeleted contents are resource_id,start,end AS RAW STRINGS
(even equivalent timestamp spellings differ). Then validate selected timestamps;
invalid selected bookings do not fall back. Config has window_start/window_end
and report_offset_minutes. Clip, split at local midnight and sum by resource/day;
different bookings add even if overlapping. Output {"daily":[{"resource_id":str,
"date":str,"seconds":int}],"deleted":[str],"conflicts":[str],"invalid":[str]}.
Sort daily by (resource_id,date), all booking-ID lists lexical. Positive totals only.
""",
"holdout_AB2": _VERSION + """Task: uptime after maintenance revisions. directory.csv
has unique device_id,group. running.csv has device_id,start,end. maintenance.jsonl
has maintenance_id,device_id,version:int,source,deleted:bool,start,end. Resolve by
maintenance_id FIRST; nondeleted contents are device_id,start,end AS RAW STRINGS.
Validate selected active maintenance and each running row, clip to config window,
then for each device take running union minus maintenance union. Group net seconds
using directory; include ALL directory groups even with zero seconds.
unknown_devices lists device IDs outside directory appearing in ANY running row
(even invalid), or selected ACTIVE VALID maintenance (even if clipped to zero).
Deleted/conflicted/invalid maintenance does not add unknown device IDs.
Output {"groups":[{"group":str,"seconds":int}],"unknown_devices":[str],
"invalid_running":int,"invalid_maintenance":[str],"maintenance_conflicts":[str],
"deleted_maintenance":[str]}. Sort groups by group; all string lists lexical.
Config has window_start/window_end; invalid_maintenance contains maintenance IDs.
"""
}


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _csv(rows, fields):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _jl(rows):
    return "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)


def _time(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.microsecond:
        raise ValueError("explicit offset, integer seconds required")
    return dt.astimezone(timezone.utc)


def _interval(row, cfg, start="start", end="end"):
    try:
        a, b = _time(row[start]), _time(row[end])
        if b <= a:
            raise ValueError("nonpositive interval")
    except (ValueError, TypeError):
        return None
    return max(a, _time(cfg["window_start"])), min(b, _time(cfg["window_end"]))


def _union(intervals):
    merged = []
    for a, b in sorted(x for x in intervals if x and x[0] < x[1]):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def _seconds(intervals):
    return sum(int((b-a).total_seconds()) for a, b in intervals if a < b)


def _net(running, maintenance):
    run, maint = _union(running), _union(maintenance)
    overlap = sum(max(0, int((min(b,d)-max(a,c)).total_seconds()))
                  for a,b in run for c,d in maint)
    return _seconds(run) - overlap


def _daily(intervals, cfg):
    result = defaultdict(int)
    tz = timezone(timedelta(minutes=cfg["report_offset_minutes"]))
    for a,b in intervals:
        a,b = a.astimezone(tz), b.astimezone(tz)
        while a < b:
            nxt = datetime.combine(a.date()+timedelta(days=1), datetime.min.time(), tz)
            stop = min(b, nxt)
            result[a.date().isoformat()] += int((stop-a).total_seconds())
            a = stop
    return dict(result)


def _money(value):
    return str(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _resolve(rows, key, content, priorities):
    grouped = defaultdict(list)
    for row in rows:
        grouped[key(row)].append(row)
    active, deleted, conflicts = {}, [], []
    for k, items in grouped.items():
        rank = max((int(r["version"]), priorities[r["source"]]) for r in items)
        top = [r for r in items if (int(r["version"]), priorities[r["source"]]) == rank]
        variants = {json.dumps(None if r["deleted"] else content(r), sort_keys=True) for r in top}
        if len(variants) > 1:
            conflicts.append(k)
        elif top[0]["deleted"]:
            deleted.append(k)
        else:
            active[k] = top[0]
    return active, sorted(deleted), sorted(conflicts)


def _rows(files, name):
    text = files[name]
    return list(csv.DictReader(io.StringIO(text))) if name.endswith(".csv") else [json.loads(x) for x in text.splitlines() if x.strip()]


def _reference(task_id, files):
    cfg = json.loads(files["config.json"])
    if task_id == "source_A":
        totals, values, invalid = defaultdict(int), defaultdict(Decimal), 0
        for r in _rows(files,"records.csv"):
            k = r["device_id"]
            totals[k] += 0
            iv = _interval(r,cfg)
            if iv is None:
                invalid += 1
            else:
                n = max(0, int((iv[1]-iv[0]).total_seconds()))
                totals[k] += n
                values[k] += Decimal(r["value"])*n
        return {"devices":[{"device_id":k,"seconds":n,"weighted_mean":_money(values[k]/n) if n else None} for k,n in sorted(totals.items())],"invalid":invalid}
    if task_id in ("dev_A","holdout_A1"):
        daily, invalid = [], 0
        if task_id == "dev_A":
            groups = defaultdict(list)
            for r in _rows(files,"records.jsonl"):
                iv = _interval(r,cfg,"begin","finish")
                invalid += iv is None
                if iv is not None:
                    groups[r["resource_id"]].append(iv)
            idfield = "resource_id"
        else:
            groups = {}
            for customer in json.loads(files["customers.json"]):
                ivs = [_interval(r,cfg) for r in customer["services"]]
                invalid += sum(x is None for x in ivs)
                groups[customer["customer_id"]] = _union(ivs)
            idfield = "customer_id"
        for k, ivs in sorted(groups.items()):
            for day,n in sorted(_daily(ivs,cfg).items()):
                row = {idfield:k,"date":day,"seconds":n}
                if task_id == "holdout_A1":
                    row["amount"] = _money(Decimal(n)*Decimal(cfg["rates"][day])/3600)
                daily.append(row)
        return {"daily":daily,"invalid":invalid}
    if task_id == "holdout_A2":
        groups = {"running":defaultdict(list),"maintenance":defaultdict(list)}
        invalid, devices = {}, set()
        for name in groups:
            invalid[name] = 0
            for r in _rows(files,name+".csv"):
                devices.add(r["device_id"])
                iv = _interval(r,cfg)
                invalid[name] += iv is None
                if iv is not None:
                    groups[name][r["device_id"]].append(iv)
        out = []
        for k in sorted(devices):
            run,maint = groups["running"][k],groups["maintenance"][k]
            n = _net(run,maint)
            status = "no_running" if not _union(run) else "fully_covered" if not n else "positive"
            out.append({"device_id":k,"seconds":n,"status":status})
        return {"devices":out,"invalid":invalid}
    if task_id == "source_B":
        rows = _rows(files,"left.jsonl")+_rows(files,"right.jsonl")
        active,deleted,conflicts = _resolve(rows,lambda r:r["item_id"],lambda r:r["payload"],cfg["priorities"])
        return {"active":[{"item_id":k,"payload":r["payload"]} for k,r in sorted(active.items())],"deleted":deleted,"conflicts":conflicts}
    if task_id == "dev_B":
        snap = _rows(files,"snapshot.csv")
        for r in snap:
            r.update(version=int(r["version"]),quantity=int(r["quantity"]),deleted=r["deleted"]=="1")
        key = lambda r:(r["warehouse_id"],r["sku"])
        old = {key(r) for r in snap}
        active,deleted,conflicts = _resolve(snap+_rows(files,"delta.jsonl"),key,lambda r:r["quantity"],cfg["priorities"])
        kd = lambda k:{"warehouse_id":k[0],"sku":k[1]}
        return {"stock":[dict(kd(k),quantity=r["quantity"],is_new=k not in old) for k,r in sorted(active.items())],"deleted":[kd(k) for k in deleted],"conflicts":[kd(k) for k in conflicts]}
    if task_id == "holdout_B1":
        valid,invalid = [],0
        for name in ("a.csv","b.csv","c.csv"):
            for r in _rows(files,name):
                if not r["currency"] or re.fullmatch(r"[0-9]+",r["version"]) is None:
                    invalid += 1
                else:
                    r["deleted"] = r["deleted"]=="1"
                    if not r["deleted"]:
                        r["price"] = _money(r["price"])
                    valid.append(r)
        key = lambda r:(r["product_id"],r["currency"])
        active,deleted,conflicts = _resolve(valid,key,lambda r:r["price"],cfg["priorities"])
        kd = lambda k:{"product_id":k[0],"currency":k[1]}
        return {"prices":[dict(kd(k),price=r["price"]) for k,r in sorted(active.items())],"deleted":[kd(k) for k in deleted],"conflicts":[kd(k) for k in conflicts],"invalid":invalid}
    if task_id == "holdout_B2":
        key = lambda r:(r["customer_id"],r["region"])
        active,deleted,conflicts = _resolve(_rows(files,"customers.jsonl"),key,lambda r:r["segment"],cfg["priorities"])
        orders = defaultdict(dict)
        for r in _rows(files,"orders.csv"):
            r["amount"] = _money(r["amount"])
            orders[r["order_id"]][(r["customer_id"],r["region"],r["amount"])] = r
        sums, counts, unmatched, bad = defaultdict(Decimal),defaultdict(int),[],[]
        for oid, variants in sorted(orders.items()):
            if len(variants)>1:
                bad.append(oid)
                continue
            r = next(iter(variants.values()))
            k = key(r)
            if k in active:
                segment = active[k]["segment"]
                sums[segment] += Decimal(r["amount"])
                counts[segment] += 1
            else:
                unmatched.append({"order_id":oid,"reason":"conflict" if k in conflicts else "deleted" if k in deleted else "missing"})
        return {"segments":[{"segment":s,"orders":counts[s],"amount":_money(v)} for s,v in sorted(sums.items())],"unmatched":unmatched,"order_conflicts":bad}
    if task_id == "holdout_AB1":
        active,deleted,conflicts = _resolve(_rows(files,"bookings.jsonl"),lambda r:r["booking_id"],lambda r:[r["resource_id"],r["start"],r["end"]],cfg["priorities"])
        totals,invalid = defaultdict(int),[]
        for k,r in sorted(active.items()):
            iv = _interval(r,cfg)
            if iv is None:
                invalid.append(k)
            else:
                for day,n in _daily([iv],cfg).items():
                    totals[r["resource_id"],day] += n
        return {"daily":[{"resource_id":k[0],"date":k[1],"seconds":n} for k,n in sorted(totals.items())],"deleted":deleted,"conflicts":conflicts,"invalid":invalid}
    if task_id == "holdout_AB2":
        directory = {r["device_id"]:r["group"] for r in _rows(files,"directory.csv")}
        run,maint = defaultdict(list),defaultdict(list)
        unknown,invalid,invalid_run = set(),[],0
        for r in _rows(files,"running.csv"):
            k = r["device_id"]
            if k not in directory:
                unknown.add(k)
            iv = _interval(r,cfg)
            invalid_run += iv is None
            if iv is not None:
                run[k].append(iv)
        active,deleted,conflicts = _resolve(_rows(files,"maintenance.jsonl"),lambda r:r["maintenance_id"],lambda r:[r["device_id"],r["start"],r["end"]],cfg["priorities"])
        for k,r in sorted(active.items()):
            iv = _interval(r,cfg)
            if iv is None:
                invalid.append(k)
            else:
                maint[r["device_id"]].append(iv)
                if r["device_id"] not in directory:
                    unknown.add(r["device_id"])
        totals = dict.fromkeys(directory.values(),0)
        for k,group in directory.items():
            totals[group] += _net(run[k],maint[k])
        return {"groups":[{"group":g,"seconds":n} for g,n in sorted(totals.items())],"unknown_devices":sorted(unknown),"invalid_running":invalid_run,"invalid_maintenance":invalid,"maintenance_conflicts":conflicts,"deleted_maintenance":deleted}
    raise KeyError(task_id)


def _fixture(task_id, variant):
    """Small deterministic fixtures; variants include new ties, clipping and empties."""
    index = TASK_IDS.index(task_id)
    base = datetime(2027+index, 2+variant, 10, tzinfo=timezone.utc)
    def stamp(minutes, offset=0):
        return (base+timedelta(minutes=minutes)).astimezone(timezone(timedelta(minutes=offset))).isoformat()
    cfg = {"window_start":stamp(0),"window_end":stamp(2880),"report_offset_minutes":60 if variant%2 else -120,
           "priorities":{"primary":3,"secondary":2,"backup":1},
           "rates":{(base.date()+timedelta(days=d)).isoformat():str(2+d+variant)+".25" for d in (-1,0,1,2)}}
    files = {"config.json":_dump(cfg)}
    def interval(k,a,b,**kw):
        return dict(device_id=k,start=stamp(a,60),end=stamp(b,-120),**kw)
    def record(k,v=1,source="primary",deleted=False,**kw):
        return dict(item_id=k,version=v,source=source,deleted=deleted,**kw)
    span = 30*(variant+1)
    if task_id in ("source_A","dev_A","holdout_A1","holdout_A2","holdout_AB2"):
        running = [interval("alpha",-30,90),interval("alpha",90,180+span),interval("beta",1440,1500),
                   dict(device_id="broken",start="not-a-date",end=stamp(60)),interval("boundary",2880,2940)]
        if variant == 1:
            running += [interval("reverse",20,10),dict(device_id="naive",start=stamp(0)[:19],end=stamp(30))]
        if variant == 2:
            running += [interval("gamma",2700,3000),interval("gamma",0,60)]
        if variant == 3:
            running = []
        if task_id == "source_A":
            rows = [dict(r,value=str(i+1)+".25") for i,r in enumerate(running)]
            files["records.csv"] = _csv(rows,["device_id","start","end","value"])
        if task_id == "dev_A":
            rows = [dict(resource_id=r["device_id"],begin=r["start"],finish=r["end"]) for r in running]
            if variant != 3:
                rows += [dict(resource_id="night",begin=stamp(1300),finish=stamp(1600))]
            files["records.jsonl"] = _jl(rows)
        if task_id == "holdout_A1":
            customers = [{"customer_id":"client-z","services":[{"start":stamp(-90),"end":stamp(1500)}, {"start":stamp(60),"end":stamp(1800+span)}, {"start":"bad","end":stamp(80)}]},
                         {"customer_id":"client-a","services":[{"start":stamp(2870),"end":stamp(3000)}]}]
            if variant == 1:
                customers += [{"customer_id":"empty","services":[]}]
            if variant == 2:
                customers[0]["services"] += [{"start":stamp(10),"end":stamp(10)}]
            if variant == 3:
                customers = []
            files["customers.json"] = _dump(customers)
        if task_id == "holdout_A2":
            maintenance = [interval("alpha",0,90),interval("alpha",60,120),interval("beta",1400,1600), interval("only-maintenance",20,80)]
            if variant == 1:
                maintenance += [dict(device_id="broken",start="bad",end=stamp(100))]
            if variant == 2:
                running += [interval("alpha",120,250)]
            if variant == 3:
                maintenance = [interval("alone",0,30)]
            files["running.csv"] = _csv(running,["device_id","start","end"])
            files["maintenance.csv"] = _csv(maintenance,["device_id","start","end"])
        if task_id == "holdout_AB2":
            files["directory.csv"] = _csv([{"device_id":"alpha","group":"east"},{"device_id":"beta","group":"east"},{"device_id":"idle","group":"west"}],["device_id","group"])
            files["running.csv"] = _csv(running,["device_id","start","end"])
            mr = [dict(maintenance_id="m1",version=1,source="primary",deleted=False,**interval("alpha",0,120)),
                  dict(maintenance_id="m1",version=2,source="backup",deleted=False,**interval("alpha",60,150)),
                  dict(maintenance_id="m2",version=1,source="primary",deleted=True,**interval("beta",1440,1500)),
                  dict(maintenance_id="m3",version=1,source="primary",deleted=False,device_id="unknown",start="bad",end=stamp(100))]
            if variant == 1:
                mr += [dict(maintenance_id="m4",version=1,source="primary",deleted=False,**interval("remote",2900,3000))]
            if variant == 2:
                mr += [dict(maintenance_id="tie",version=2,source="primary",deleted=False,**interval("alpha",0,30)),dict(maintenance_id="tie",version=2,source="primary",deleted=True,**interval("alpha",0,30))]
            if variant == 3:
                mr = []
            files["maintenance.jsonl"] = _jl(mr)
    else:
        rows = [record("kept",payload={"label":"old"}),record("kept",2,"backup",payload={"label":"new"}),
                record("gone",payload={"label":"old"}),record("gone",2,deleted=True,payload={}),
                record("tie",payload={"label":"x"}),record("tie",payload={"label":"y"}),
                record("priority",source="backup",payload={"label":"lower"}),record("priority",payload={"label":"winner"})]
        if variant == 1:
            rows += [record("duplicate",payload={"label":"same"})]*2
        if variant == 2:
            rows += [record("gone",3,payload={"label":"restored"}),record("tie",2,payload={"label":"resolved"})]
        if variant == 3:
            rows = []
        if variant%2:
            rows.reverse()
        if task_id == "source_B":
            files["left.jsonl"],files["right.jsonl"] = _jl(rows[::2]),_jl(rows[1::2])
        if task_id == "dev_B":
            quantities = {"x":3,"y":4,"old":10,"new":20,"lower":30,"winner":40,"same":5,"restored":6,"resolved":7,"":0}
            converted = [dict(warehouse_id="north" if r["item_id"]!="priority" else "south",sku=r["item_id"],version=r["version"],source=r["source"],deleted=r["deleted"],quantity=quantities[r["payload"].get("label","")]+variant) for r in rows]
            snap,delta = converted[::2],converted[1::2]
            delta += [dict(warehouse_id="west",sku="new",version=1,source="backup",deleted=False,quantity=7)] if variant!=3 else []
            csvsnap = [dict(r,deleted=int(r["deleted"])) for r in snap]
            files["snapshot.csv"] = _csv(csvsnap,["warehouse_id","sku","version","source","deleted","quantity"])
            files["delta.jsonl"] = _jl(delta)
        if task_id == "holdout_B1":
            prices = [dict(product_id=r["item_id"],currency="USD",version=str(r["version"]),source=r["source"],deleted=int(r["deleted"]),price="" if r["deleted"] else "10.00" if r["payload"]["label"]!="y" else "11.00") for r in rows]
            if variant != 3:
                prices += [dict(product_id="bad",currency="",version="bad",source="backup",deleted=0,price="1.00"),dict(product_id="bad-version",currency="EUR",version="-1",source="primary",deleted=0,price="2.00"),dict(product_id="decimal",currency="EUR",version="01",source="primary",deleted=0,price="10.0"),dict(product_id="decimal",currency="EUR",version="1",source="primary",deleted=0,price="10.00")]
            for i,name in enumerate(("a.csv","b.csv","c.csv")):
                files[name] = _csv(prices[i::3],["product_id","currency","version","source","deleted","price"])
        if task_id == "holdout_B2":
            customers = [dict(customer_id=r["item_id"],region="EU",version=r["version"],source=r["source"],deleted=r["deleted"],segment=r["payload"].get("label","")) for r in rows]
            orders = [dict(order_id="o-"+k,customer_id=k,region="EU",amount="10.05") for k in ("kept","gone","tie","absent","priority")]
            orders += [orders[0].copy(),dict(order_id="bad-order",customer_id="kept",region="EU",amount="1.00"),dict(order_id="bad-order",customer_id="kept",region="EU",amount="2.00")]
            if variant == 1:
                orders += [dict(order_id="region-miss",customer_id="kept",region="US",amount="0.01")]
            if variant == 3:
                orders = []
            files["customers.jsonl"] = _jl(customers)
            files["orders.csv"] = _csv(orders,["order_id","customer_id","region","amount"])
        if task_id == "holdout_AB1":
            bookings = [dict(booking_id=r["item_id"],resource_id="room-"+r["payload"].get("label","none"),version=r["version"],source=r["source"],deleted=r["deleted"],start=stamp(1300),end=stamp(1600+span)) for r in rows]
            if variant != 3:
                bookings += [dict(booking_id="invalid",resource_id="unused",version=1,source="primary",deleted=False,start="bad",end=stamp(30)),dict(booking_id="overlap",resource_id="room-new",version=1,source="backup",deleted=False,start=stamp(1400),end=stamp(1500))]
            files["bookings.jsonl"] = _jl(bookings)
    return files


def spec(task_id):
    """Return fresh host-only spec; hidden cases MUST NOT be serialized to actor."""
    if task_id not in TASK_IDS:
        raise KeyError(task_id)
    public = _fixture(task_id,0)
    split = "source" if task_id.startswith("source") else "development" if task_id.startswith("dev") else "holdout"
    family = "AB" if "_AB" in task_id else "A" if "_A" in task_id else "B"
    hidden = []
    for v in (1,2,3):
        files = _fixture(task_id,v)
        hidden.append({"id":f"hidden_{v}","files":files,"expected":_reference(task_id,files)})
    return {"id":task_id,"family":family,"split":split,"prompt":_COMMON+"\n"+_DETAILS[task_id],
            "public_files":public,"public_expected":_reference(task_id,public),"hidden_cases":hidden}


def materialize_public(task_id, dest):
    """Write only an allowlisted public projection, never reference/hidden material."""
    target = Path(dest)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("public destination must be empty")
    target.mkdir(parents=True,exist_ok=True)
    task = spec(task_id)
    (target/"task.md").write_text(task["prompt"],encoding="utf-8")
    (target/"data").mkdir()
    for name,text in task["public_files"].items():
        (target/"data"/name).write_text(text,encoding="utf-8")
    (target/"public_expected.json").write_text(_dump(task["public_expected"]),encoding="utf-8")
    return target


def materialize_private(task_id, dest):
    """Host scoring fixtures. Destination must never be copied/mounted to actor."""
    target = Path(dest)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("private destination must be empty")
    target.mkdir(parents=True,exist_ok=True)
    task = spec(task_id)
    cases = [{"id":"public","files":task["public_files"],"expected":task["public_expected"]}]+task["hidden_cases"]
    for case in cases:
        folder = target/case["id"]
        (folder/"data").mkdir(parents=True)
        for name,text in case["files"].items():
            (folder/"data"/name).write_text(text,encoding="utf-8")
        (folder/"expected.json").write_text(_dump(case["expected"]),encoding="utf-8")
    return target
