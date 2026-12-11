"""Pure ranking over the v1 inventory. Leases and live admission remain authoritative."""
from collections import Counter
from datetime import timedelta
import json


def scope(job):
    if job.placement_mode != "auto":
        return {job.requested_server or job.server_name}
    raw=job.allowed_servers or ""
    try:
        names=json.loads(raw)
    except ValueError:
        names=raw.split(",")
    return {n.strip() for n in names if n.strip()}


def rank(jobs, usage, instant):
    def order(j):
        ready=max(j.created_at, j.scheduled_after or j.created_at, j.created_at+timedelta(seconds=j.launch_hold_s or 0))
        hours=max(0,(instant-ready).total_seconds())//3600
        return (-(j.priority or 0)-hours,usage.get(j.queue,0),len(scope(j)) or 100000,ready,j.id)
    return sorted(jobs,key=order)


def recent_usage(history, instant):
    since=instant-timedelta(days=1)
    usage=Counter()
    for j in history:
        if j.started_at:
            seconds=((j.finished_at or instant)-max(j.started_at,since)).total_seconds()
            usage[j.queue]+=max(seconds,0)*len(j.gpu_list())
    return usage


def matching(job, host):
    kinds=(job.gpu_type or "").lower().split("|")
    return [g for g in host["gpus"] if any(k in g["name"].lower() for k in kinds)
            and g["mem_total"]-g.get("resident_memory_mb",0)>=(job.min_gpu_memory_mb or 0)]


def protect(jobs, snapshots, instant, prior, eligible, min_wait=1800, duration=300):
    """One bounded reservation per host. Release promptly on scope/health changes."""
    # Each reservation has a cooldown as long as its active period. On cooldown
    # smaller jobs get a chance to use GPUs even if an external workload persists.
    owner={}
    updated={}
    for job in jobs:
        if job.cpu_only or job.placement_mode!="auto" or (job.gpu_count or 0)<2:
            continue
        ready=max(job.created_at,job.scheduled_after or job.created_at,job.created_at+timedelta(seconds=job.launch_hold_s or 0))
        if (instant-ready).total_seconds()<min_wait or job.preparation_status in ("migrating","failed"):
            continue
        prev=prior.get(job.id)
        if prev and prev[1]<=instant<prev[1]+timedelta(seconds=duration):
            updated[job.id]=prev
            continue
        allowed=scope(job)
        excluded=job.excluded_servers or ""
        try: denied=set(json.loads(excluded)) if excluded else set()
        except ValueError: denied=set(excluded.split(","))
        options=[]
        for h in snapshots:
            name=h["server"]
            if name in owner or name in denied or allowed and name not in allowed or h.get("stale") or h["status"]!="online" or not h.get("schedule_enabled",True):continue
            cards=matching(job,h)
            indices=sorted(g["gpu_index"] for g in cards)
            if job.require_contiguous and not any(indices[i+job.gpu_count-1]-indices[i]==job.gpu_count-1 for i in range(len(indices)-job.gpu_count+1)):continue
            idle=sum(bool(g.get("schedulable")) for g in cards)
            if len(cards)>=job.gpu_count and idle and eligible(job,name):
                options.append((not (prev and name==prev[0]),-idle,name))
        if options:
            host=min(options)[2]
            expiry=prev[1] if prev and prev[0]==host and prev[1]>instant else instant+timedelta(seconds=duration)
            owner[host]=job.id
            updated[job.id]=(host,expiry)
    return owner,updated
