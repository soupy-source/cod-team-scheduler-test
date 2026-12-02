"""Personal baseline and time-off flows. Writes occur only after review."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import discord
from schedule import clock, week_of
from store import DAYS, key
from ui import choose_time, clean, form, option, pick_page, zone_picker

def types_text(data,w):
    return ", ".join(data["acts"][aid]["name"] for aid in w["types"] if aid in data["acts"])

def window_line(data,w):
    wrap=" (+1 day)" if w["end"]<=w["start"] else ""
    return f"{clock(w['start'])}–{clock(w['end'])}{wrap} · {types_text(data,w)}"

class Personal:
    def __init__(self,s):
        self.s=s
        self.data=s.store.load(s.gid)
        self.profile=self.data["members"][s.target]
        self.name=clean(self.profile["name"])
        self.zone=self.profile["zone"] or self.data["cfg"]["zone"]
        self.windows=[w.copy() for w in self.data["windows"] if w["uid"]==s.target]
        self.pending=[]
        self.mode="edit"
        self.days=[]

    async def baseline(self,i,page=0):
        lines=[(DAYS[d],[window_line(self.data,w) for w in self.windows if w["day"]==d]) for d in range(7)]
        fields=[]
        for day,entries in lines:
            if not entries:
                fields.append((day,"Unavailable"))
                continue
            for item in entries:
                if fields and fields[-1][0]==day and len(fields[-1][1])+len(item)<960:
                    fields[-1]=(day,fields[-1][1]+"\n"+item)
                else:
                    fields.append((day,item))
        def actions(v):
            v.button("Add window",lambda j:self.edit(j,"add"))
            v.button("Edit window",lambda j:self.edit(j,"edit"))
            v.button("Remove window",lambda j:self.edit(j,"remove"))
            if page:
                v.button("Previous",lambda j:self.baseline(j,page-1))
            if (page+1)*5<len(fields):
                v.button("More days",lambda j:self.baseline(j,page+1))
        await self.s.page(i,f"Baseline · {self.name}",self.zone,fields=fields[page*5:page*5+5],builder=actions)

    async def setup(self,i):
        self.mode="setup"
        self.pending=[]
        async def picked(j,value):
            self.zone=value
            async def days(k,vals):
                self.days=sorted(int(x) for x in vals)
                await self.collect(k)
            await self.s.page(j,"Which days can you practice?",f"{self.name} · {self.zone}\nSet one usual window on each selected day. Add extra windows later with /baseline.",
                builder=lambda v:v.menu("Available days",[option(d,n) for n,d in enumerate(DAYS)],days,True))
        await zone_picker(self.s,i,self.zone,picked)

    async def collect(self,i):
        if not self.days:
            return await self.review(i,self.pending)
        day=self.days.pop(0)
        async def got(j,w):
            self.pending.append(w)
            await self.collect(j)
        await self.window(i,day,got)

    async def window(self,i,day,callback,wid=None):
        title=f"{DAYS[day]} · {self.zone}"
        step=self.data["cfg"]["step"]
        async def start(j,a):
            async def end(k,b):
                if a==b:
                    raise ValueError("Choose different start and end times. For a full day use 00:00 to 24:00.")
                choices=[option(x["name"],aid) for aid,x in self.data["acts"].items() if x["active"]]
                async def activities(q,ids):
                    await callback(q,dict(id=wid or key(),day=day,start=a,end=b,types=ids,zone=self.zone))
                await self.s.page(k,"Choose practice types",f"{title} · {clock(a)}–{clock(b)}"+(" · ends next day" if b<a else ""),
                    builder=lambda v:v.menu("One or more activities",choices,activities,True))
            await choose_time(self.s,j,"End · "+title,step,end,True)
        await choose_time(self.s,i,"Start · "+title,step,start)

    async def edit(self,i,action):
        self.mode=action
        async def day_picker(j,wid=None):
            async def picked(k,vals):
                async def got(q,w):
                    windows=[x for x in self.windows if x["id"]!=wid]+[w]
                    await self.review(q,windows)
                await self.window(k,int(vals[0]),got,wid)
            await self.s.page(j,"Choose a weekday",self.zone,builder=lambda v:v.menu("Day",[option(d,n) for n,d in enumerate(DAYS)],picked))
        if action=="add":
            return await day_picker(i)
        async def selected(j,vals):
            if action=="remove":
                return await self.review(j,[w for w in self.windows if w["id"]!=vals[0]])
            await day_picker(j,vals[0])
        options=[option(f"{DAYS[w['day']]} · {window_line(self.data,w)}",w["id"]) for w in self.windows]
        await pick_page(self.s,i,"Select a baseline window",self.zone if options else "No saved windows. Add one with /baseline add.",options,selected)

    async def review(self,i,windows,page=0):
        entries=[f"{DAYS[w['day']]} · {window_line(self.data,w)}" for w in sorted(windows,key=lambda w:(w["day"],w["start"]))]
        body="\n".join(entries[page*8:page*8+8]) or "No windows · unavailable all week."
        async def save(j):
            self.s.store.save_windows(self.s.gid,self.s.target,self.profile["baseline_rev"],self.zone,windows)
            await self.s.page(j,f"Baseline saved · {self.name}",f"{len(windows)} window(s) · {self.zone}\n{body}\nPreviously confirmed weeks keep their saved hours.",
                builder=lambda v:v.button("View or edit baseline",lambda k:Personal(self.s).baseline(k)))
        def controls(v):
            v.button("Save baseline",save,discord.ButtonStyle.success)
            v.button("Start over",self.setup if self.mode=="setup" else lambda j:self.edit(j,self.mode))
            if page:
                v.button("Previous",lambda j:self.review(j,windows,page-1))
            if (page+1)*8<len(entries):
                v.button("More windows",lambda j:self.review(j,windows,page+1))
        await self.s.page(i,f"Review baseline · {self.name}",f"{self.zone}\n{body}",builder=controls)

    async def timeoff(self,i):
        off=[o for o in self.data["off"] if o["uid"]==self.s.target and
             o["last"]>=datetime.now(ZoneInfo(o["zone"])).date().isoformat()]
        off.sort(key=lambda o:(o["first"],o["start"]))
        async def select(j,values):
            o=next(a for a in off if a["id"]==values[0])
            async def cancel(k):
                self.s.store.save_off(self.s.gid,self.s.target,None,o)
                await self.s.page(k,"Time off cancelled",self.off_text(o))
            await self.s.page(j,"Time off · "+self.name,self.off_text(o),
                builder=lambda v:(v.button("Edit dates or hours",lambda k:self.out(k,o)),
                                  v.button("Cancel this time off",cancel,discord.ButtonStyle.danger)))
        options=[option(f"{o['first']} – {o['last']} · {clock(o['start'])}–{clock(o['end'])}",o["id"]) for o in off]
        await pick_page(self.s,i,"Upcoming time off · "+self.name,
            "Choose an entry to see the private reason, edit, or cancel." if options else "No upcoming time off.",
            options,select,extras=lambda v:v.button("Add time off",self.out))

    @staticmethod
    def off_text(o):
        hours="All day" if (o["start"],o["end"])==(0,1440) else clock(o["start"])+"–"+clock(o["end"])+" each day"
        return f"{o['first']} – {o['last']} · {hours} · {o['zone']}"+("\nPrivate reason · "+clean(o["reason"]) if o["reason"] else "")

    async def out(self,i,previous=None):
        z=previous["zone"] if previous else self.zone
        today=datetime.now(ZoneInfo(z)).date()
        entry=dict(id=previous["id"] if previous else key(),zone=z,start=0,end=1440,reason=previous["reason"] if previous else "")
        async def range_set(j,a,b):
            if b<a or b<today:
                raise ValueError("Choose a range that ends today or later, with the end on or after the start.")
            entry.update(first=a.isoformat(),last=b.isoformat())
            async def partial(k):
                async def start(q,m):
                    async def end(t,n):
                        if n<=m:
                            raise ValueError("Choose an end later that day. Split overnight time off into two entries.")
                        entry.update(start=m,end=n)
                        await detail(t)
                    await choose_time(self.s,q,"Time off ends",self.data["cfg"]["step"],end,True)
                await choose_time(self.s,k,"Time off starts",self.data["cfg"]["step"],start)
            await self.s.page(j,"Choose hours",f"{a} – {b} · {z}",builder=lambda v:
                (v.button("Full day",detail),v.button("Partial hours",partial)))
        async def detail(j):
            async def reason(k):
                async def set_reason(q,vals):
                    entry["reason"]=vals[0]
                    await detail(q)
                await form(self.s,k,"Private time-off reason",[("Optional reason",entry["reason"],False,240)],set_reason)
            async def save(k):
                self.s.store.save_off(self.s.gid,self.s.target,entry,previous)
                from schedule import Week, entry_covers, ticks
                data=self.s.store.load(self.s.gid)
                affected=[]
                for (uid,w),record in data["weekly"].items():
                    if uid!=self.s.target or record["status"] not in ("confirmed","changed"):
                        continue
                    wk=Week(data,date.fromisoformat(w))
                    if any(entry_covers(entry,t) for t in ticks(wk.begin,wk.end)):
                        affected.append(w)
                warning="\nOverrides saved weekly availability for "+", ".join(affected) if affected else ""
                await self.s.page(k,"Time off saved · "+self.name,self.off_text(entry)+warning,
                    builder=lambda v:v.button("Manage time off",lambda q:Personal(self.s).timeoff(q)))
            await self.s.page(j,"Review time off · "+self.name,self.off_text(entry),
                builder=lambda v:(v.button("Save time off",save,discord.ButtonStyle.success),v.button("Private reason",reason)))
        async def custom(j):
            async def dates(k,v):
                try:
                    a=date.fromisoformat(v[0])
                    b=date.fromisoformat(v[1]) if v[1] else a
                except ValueError:
                    raise ValueError("Enter a calendar date like 2027-04-23, or choose a date from the menu.") from None
                await range_set(k,a,b)
            await form(self.s,j,"Time-off dates",[("Start date · YYYY-MM-DD",previous["first"] if previous else today.isoformat(),True,10),
                ("End date · blank for one day",previous["last"] if previous else "",False,10)],dates)
        async def pick(j,vals):
            a=date.fromisoformat(vals[0])
            await range_set(j,a,a)
        def controls(v):
            dates=[today+timedelta(days=n) for n in range(14)]
            v.menu("Single day",[option(d.strftime("%a %d %b %Y"),d.isoformat()) for d in dates],pick)
            v.button("Date range or another date",custom)
        await self.s.page(i,"Time off · "+self.name,"Choose a date or enter a longer range. Dates use "+z+".",builder=controls)
