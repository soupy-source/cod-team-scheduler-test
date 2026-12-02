from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import discord
from schedule import Week, PROJECTED, coach_text, midnight, week_of
from server_setup import settings
from ui import clean, embed, option, private

def stamp(t,style="t"):
    return f"<t:{int(t.timestamp())}:{style}>"

def span(b):
    return f"{stamp(b.start,'f')} – {stamp(b.end,'f') if b.end.date()!=b.start.date() else stamp(b.end)}"

def names(w,b):
    return [f"{clean(p['name'])} ({p['role']})" for p in w.people]

def detail(w,b):
    labels=names(w,b)
    included=[f"{labels[n]} · {s}" for n,s in enumerate(b.states[:4]) if s in PROJECTED]
    missing=[f"{labels[n]} · {s}" for n,s in enumerate(b.states[:4]) if s not in PROJECTED]
    lines=[f"{span(b)} · **{b.count}/4 players**",", ".join(included) or "No playing window"]
    if missing:
        lines.append("Missing · "+", ".join(missing))
    coach = coach_text(b.coach_state)
    lines.append(f"{labels[4]} · {coach}" if len(labels)>4 else coach)
    return "\n".join(lines)

def compact(w,b):
    missing=", ".join(p["role"] for p,s in zip(w.people[:4],b.states[:4]) if s not in PROJECTED)
    confirmed=sum(x=="confirmed" for x in b.states[:4])
    return f"{span(b)} · **{b.count}/4 players** ({confirmed} confirmed)"+(f" · missing {missing}" if missing else "")+" · "+coach_text(b.coach_state)

class TeamView:
    def __init__(self,s,offset=0):
        self.s=s
        self.offset=offset
        self.aid=None
        self.day=None
        self.page=0

    def read(self):
        data=self.s.store.load(self.s.gid)
        wk=Week(data,week_of(data["cfg"],offset=self.offset))
        active={k:v for k,v in data["acts"].items() if v["active"]}
        if self.aid not in active:
            self.aid=next(iter(active))
        return data,wk,active

    async def schedule(self,i,public=False):
        if not i.response.is_done() and i.type==discord.InteractionType.component:
            await i.response.defer()
        data,w,active=self.read()
        a=active[self.aid]
        days=[w.start+timedelta(days=n) for n in range(7)]
        if self.day not in days:
            self.day=None
        byday=self.day is not None
        cfg=data["cfg"]
        body=(f"Week of {w.start:%d %b} · day headings in {cfg['zone']}. Discord times display in your timezone."
              f"\n{a['emoji']} {clean(a['name'])} · {a['color'] or cfg['primary']} · target {a['players']}/4 · {a['minutes']} min · coach {a['coach']}."
              "\nCounts include baseline projections. Each player’s response is shown with their role.")
        if byday:
            blocks=[b for b in w.blocks(self.aid) if b.day==self.day]
            self.page=min(self.page,(len(blocks)-1)//4)
            fields=[(f"Block {n+1}",detail(w,b)) for n,b in enumerate(blocks) if self.page*4<=n<(self.page+1)*4]
            title=f"{self.day:%A %d %b} · {a['name']}"
        else:
            fields=[]
            for day in days:
                best=w.ranked(self.aid,day)
                val=detail(w,best[0]) if best else "0/4 players in a projected window · open day for player and coach status."
                fields.append((day.strftime("%a %d %b"),val))
            title=f"Practice schedule · {a['name']}"
        async def activity(j,vals):
            self.aid=vals[0]
            self.page=0
            await self.schedule(j)
        async def daypick(j,vals):
            self.day=None if vals[0]=="week" else date.fromisoformat(vals[0])
            self.page=0
            await self.schedule(j)
        async def flip(j,d):
            self.page+=d
            await self.schedule(j)
        def controls(v):
            v.menu("Practice type",[option(x["emoji"]+" "+x["name"],k) for k,x in active.items()],activity)
            v.menu("Week overview or day detail",[option("Week overview","week")]+[option(d.strftime("%A %d %b"),str(d)) for d in days],daypick)
            if byday and self.page:
                v.button("Earlier blocks",lambda j:flip(j,-1))
            if byday and (self.page+1)*4<len(blocks):
                v.button("Later blocks",lambda j:flip(j,1))
        await self.s.page(i,title,body,fields=fields,builder=controls,public=public)

    def report(self):
        data,w,active=self.read()
        accounts=w.member_responses()
        pending=[p for p,state in accounts.values() if "unconfirmed" in state or "no response" in state]
        status="\n".join(f"{clean(p['name'])} ({p['role']}) · {state}" for p,state in accounts.values())
        if "coach" not in data["cfg"]["slots"]:
            status+="\nCoach unassigned"
        out=[]
        for o in data["off"]:
            if o["uid"] not in accounts:
                continue
            person,_=accounts[o["uid"]]
            if o["last"]>=w.begin.astimezone(ZoneInfo(o["zone"])).date().isoformat() and o["first"]<=(
                    w.end-timedelta(microseconds=1)).astimezone(ZoneInfo(o["zone"])).date().isoformat():
                out.append(f"{clean(person['name'])} ({person['role']}) · {o['first']} to {o['last']} ({o['zone']})")
        return w,active,pending,status,out

    async def manager(self,i,admin=False):
        if not i.response.is_done() and i.type==discord.InteractionType.component:
            await i.response.defer()
        w,active,pending,status,out=self.report()
        # The first recommendation targets a full-team activity; the selector gives every type equal access.
        a=active[self.aid]
        best=w.ranked(self.aid,after=datetime.now(timezone.utc))[:3]
        if not best:
            action="Collect missing baselines or ask the team for another practice window."
        elif not best[0].qualifies(a):
            action=f"Review the best {best[0].count}/4 block. The target is {a['players']}/4 for {a['minutes']} min, coach {a['coach']}."
        elif pending:
            action=f"Check the proposed {best[0].count}/4 block with {len(pending)} unconfirmed member(s)."
        else:
            action="Pick the first qualifying block and post the team summary."
        fields=[("This week’s responses",status),("Time off this week",("\n".join(out[:8]) or "None")+
                (f"\n… {len(out)-8} further entries (open time-off list)." if len(out)>8 else ""))]
        with_baseline={win["uid"] for win in w.data["windows"]}
        missing=[clean(p["name"])+" ("+p["role"]+")" for uid,p in w.members.items() if uid not in with_baseline]
        if missing:
            fields.insert(1,("Missing baselines",", ".join(missing)))
        if admin:
            c=w.data["cfg"]
            fields.insert(0,("Server setup",f"Active · {c['team']} · {c['primary']} · logo {c['logo']}\n"+settings(c)))
        for n,b in enumerate(best):
            fields.append((f"{a['name']} · option {n+1}",detail(w,b)))
        fields.append(("Next action",action))
        async def choose(j,v):
            self.aid=v[0]
            await self.manager(j,admin)
        def controls(v):
            v.menu("Rank windows by practice type",[option(a["name"],k) for k,a in active.items()],choose)
            v.button("Nudge non-responders",self.nudge)
            v.button("Post summary",self.post,discord.ButtonStyle.primary)
            if out:
                v.button("All time off",lambda j:self.out_pages(j,out,0))
        await self.s.page(i,"Server status" if admin else "Manager · week of "+str(w.start),
            "Projected attendance includes unconfirmed baselines. Time off is already applied.",fields=fields,builder=controls)

    async def out_pages(self,i,entries,page):
        def nav(v):
            if page:
                v.button("Previous",lambda j:self.out_pages(j,entries,page-1))
            if (page+1)*12<len(entries):
                v.button("More",lambda j:self.out_pages(j,entries,page+1))
            v.button("Manager view",self.manager)
        await self.s.page(i,"Time off this week","\n".join(entries[page*12:page*12+12]),builder=nav)

    async def nudge(self,i):
        await i.response.defer()
        w,_,pending,_,_=self.report()
        ok=[]
        failed=[]
        for p in pending:
            try:
                member=await self.s.guild.fetch_member(p["id"])
                await member.send(embed=embed(w.data["cfg"],self.s.guild,"Practice availability check",
                    f"The manager is checking the week of {w.start}. Open <#{w.data['cfg']['channel']}> and review /baseline or enter time off with /out. Let the manager know if the projected time works."))
                ok.append(clean(p["name"]))
            except discord.HTTPException:
                failed.append(clean(p["name"]))
        await self.s.page(i,"Nudge result","Delivered · "+(", ".join(ok) or "Nobody pending")+
            ("\nCould not reach · "+", ".join(failed) if failed else ""),builder=lambda v:v.button("Manager view",self.manager))

    async def post(self,i):
        await i.response.defer()
        w,active,_,status,out=self.report()
        e=embed(w.data["cfg"],self.s.guild,"Team practice · week of "+str(w.start),"Projected counts include unconfirmed players. Open /schedule for names and all blocks.")
        e.add_field(name="Roster and responses",value=status,inline=False)
        for aid,a in active.items():
            if a["players"]!=4:
                continue
            best=w.ranked(aid,after=datetime.now(timezone.utc))[:2]
            e.add_field(name=a["emoji"]+" "+a["name"],value="\n".join(compact(w,b) for b in best) or "No projected overlap.",inline=False)
        e.add_field(name="Time off this week",value="\n".join(out[:7]) or "None",inline=False)
        await i.channel.send(embed=e,allowed_mentions=discord.AllowedMentions.none())
        for start in range(7,len(out),12):
            await i.channel.send(embed=embed(w.data["cfg"],self.s.guild,"Time off this week","\n".join(out[start:start+12])),allowed_mentions=discord.AllowedMentions.none())
        await self.s.page(i,"Weekly summary posted",f"Week of {w.start} · <#{i.channel_id}>",builder=lambda v:v.button("Manager view",self.manager))
