"""Civil-time availability is evaluated on real UTC instants, including repeated DST hours."""
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from store import SLOTS

UTC=timezone.utc
TICK=timedelta(minutes=15)
PROJECTED={"confirmed","baseline, unconfirmed"}

def clock(n):
    return f"{n//60:02}:{n%60:02}"

def week_of(cfg, now=None, offset=0):
    local=(now or datetime.now(UTC)).astimezone(ZoneInfo(cfg["zone"])).date()
    return local-timedelta(days=(local.weekday()-cfg["weekstart"])%7)+timedelta(weeks=offset)

def midnight(day, zone):
    return datetime.combine(day,time(),ZoneInfo(zone)).astimezone(UTC)

def entry_covers(entry, instant, activity=None):
    local=instant.astimezone(ZoneInfo(entry["zone"]))
    d=local.date()
    minute=local.hour*60+local.minute
    start,end=entry["start"],entry["end"]
    if end<=start and minute<end:
        d-=timedelta(days=1)
        minute+=1440
    if not start<=minute<(end if end>start else end+1440):
        return False
    if activity is None:
        return entry["first"]<=d.isoformat()<=entry["last"]
    return entry["day"]==d.weekday() and activity in entry["types"]

class Week:
    def __init__(self, data, start):
        self.data=data
        self.start=start
        cfg=data["cfg"]
        self.begin=midnight(start,cfg["zone"])
        self.end=midnight(start+timedelta(weeks=1),cfg["zone"])
        self.people=[cfg["slots"][slot] for slot in SLOTS if slot in cfg["slots"]]
        self.profiles=[]
        self.members={}
        for person in self.people:
            uid=person["id"]
            if uid in self.members:
                self.members[uid]["role"] += ", " + person["role"]
            else:
                self.members[uid] = dict(person)
            weekly=data["weekly"].get((uid,start.isoformat()),{})
            off=[o for o in data["off"] if o["uid"]==uid]
            baseline=[w for w in data["windows"] if w["uid"]==uid]
            self.profiles.append((weekly,off,baseline))
        self.cache={}

    def states(self, instant, aid):
        results=[]
        for weekly,off,baseline in self.profiles:
            if weekly.get("status")=="out" or any(entry_covers(w,instant) for w in off):
                results.append("out")
                continue
            confirmed=weekly.get("status") in {"confirmed","changed"}
            windows=weekly["windows"] if confirmed else baseline
            if any(entry_covers(w,instant,aid) for w in windows):
                results.append("confirmed" if confirmed else "baseline, unconfirmed")
            else:
                results.append("unavailable" if windows or confirmed else "no baseline")
        return tuple(results)

    def responses(self):
        result=[]
        for weekly,off,baseline in self.profiles:
            if off and all(any(entry_covers(o,t) for o in off) for t in ticks(self.begin,self.end)):
                result.append("out")
            elif weekly.get("status") in {"confirmed","changed","out"}:
                result.append(weekly["status"])
            else:
                result.append("baseline, unconfirmed" if baseline else "no response · missing baseline")
        return result

    def member_responses(self):
        """One response per real account, with every role that account occupies."""
        return {p["id"]: (self.members[p["id"]], state)
                for p, state in zip(self.people, self.responses())}

    def blocks(self, aid):
        if aid in self.cache:
            return self.cache[aid]
        result=[]
        cfg=self.data["cfg"]
        step=timedelta(minutes=cfg["step"])
        for offset in range(7):
            day=self.start+timedelta(days=offset)
            t=midnight(day,cfg["zone"])
            limit=midnight(day+timedelta(days=1),cfg["zone"])
            while t<limit:
                end=min(t+step,limit)
                samples=[self.states(x,aid) for x in ticks(t,end)]
                states=tuple(combine(group) for group in zip(*samples))
                if result and result[-1].day==day and result[-1].states==states:
                    result[-1].end=end
                else:
                    result.append(Block(day,t,end,states))
                t=end
        self.cache[aid]=result
        return result

    def ranked(self, aid, day=None, after=None):
        a=self.data["acts"][aid]
        blocks=self.blocks(aid)
        if after is not None:
            scale=self.data["cfg"]["step"]*60
            seconds=(after-self.begin).total_seconds()
            cutoff=self.begin+timedelta(seconds=math.ceil(seconds/scale)*scale)
            blocks=[Block(b.day,max(cutoff,b.start),b.end,b.states) for b in blocks if b.end>cutoff]
        candidates=[]
        for index,first in enumerate(blocks):
            if not first.count or (day and first.day!=day):
                continue
            candidates.append(first)
            states=first.states
            for following in blocks[index+1:]:
                if (day and following.day!=day) or not following.count:
                    break
                states=tuple(throughout(x,y) for x,y in zip(states,following.states))
                joined=Block(first.day,first.start,following.end,states)
                if joined.count<min(first.count,a["players"]):
                    break
                candidates.append(joined)
        def rank(b):
            coach=b.coach_state
            return (b.qualifies(a),
                    b.count, b.minutes>=a["minutes"],
                    sum(s=="confirmed" for s in b.states[:4]),
                    (coach in PROJECTED) if a["coach"]!="not-needed" else False,
                    b.minutes)
        selected=[]
        for candidate in sorted(candidates,key=rank,reverse=True):
            if not any(candidate.start<b.end and b.start<candidate.end for b in selected):
                selected.append(candidate)
        return selected

def throughout(x,y):
    if x==y:
        return x
    if x in PROJECTED and y in PROJECTED:
        return "baseline, unconfirmed"
    return "partial / unavailable for full block"

def ticks(begin,end):
    t=begin
    while t<end:
        yield t
        t+=TICK

def combine(group):
    if "out" in group:
        return "out"
    if "no baseline" in group:
        return "no baseline"
    if "unavailable" in group:
        return "unavailable"
    if "baseline, unconfirmed" in group:
        return "baseline, unconfirmed"
    return "confirmed"

@dataclass
class Block:
    day: date
    start: datetime
    end: datetime
    states: tuple
    @property
    def count(self):
        return sum(s in PROJECTED for s in self.states[:4])
    @property
    def minutes(self):
        return int((self.end-self.start).total_seconds()/60)
    @property
    def coach_state(self):
        return self.states[4] if len(self.states)>4 else "unassigned"

    def qualifies(self,activity):
        return (self.count>=activity["players"] and self.minutes>=activity["minutes"]
                and (activity["coach"]!="required" or self.coach_state in PROJECTED))

def coach_text(state):
    return {"unassigned":"Coach unassigned","confirmed":"Coach Available · confirmed","baseline, unconfirmed":"Coach Unconfirmed · in baseline",
            "no baseline":"Coach Unconfirmed · no baseline","out":"Coach Unavailable · out",
            "unavailable":"Coach Unavailable · outside window",
            "partial / unavailable for full block":"Coach Unavailable for full block · see day detail"}[state]

def auth(cfg, actor, level, manage_guild=False):
    admin=manage_guild or actor in cfg["admins"]
    manager=admin or actor in cfg["managers"]
    roster=actor in [p["id"] for p in cfg["slots"].values()]
    return {"admin":admin,"manager":manager,"team":manager or roster,"personal":roster}[level]

def can_edit(cfg,actor,target,manage_guild=False):
    roster={p["id"] for p in cfg["slots"].values()}
    return target in roster and (actor==target or auth(cfg,actor,"manager",manage_guild))
