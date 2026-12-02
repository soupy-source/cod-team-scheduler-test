"""Resumable, version-checked setup and administration in private Discord interactions."""
import re
import discord
from store import DAYS, PLAYER_SLOTS, SLOTS, solo_roster, validate_roster
from schedule import clock
from ui import Session, choose_time, clean, color, form, logo_url, option, private, zone_picker, pick_page

SWATCHES={"Blurple":"#5865F2","Crimson":"#B52E42","Teal":"#008F85","Gold":"#CB921B"}
STAGES=("Team identity","Branding","Live preview","Roster and access","Scheduling settings","Review")
START={"setup":0,"branding":0,"roster":3,"settings":4}

def comp(cfg):
    lines=[]
    for i,slot in enumerate(SLOTS):
        p=cfg["slots"].get(slot)
        lines.append(f"{'Coach' if slot=='coach' else 'Player '+str(i+1)} · "+
                     (f"{clean(p['name'])} ({p['role']})" if p else
                      "Unassigned (optional)" if slot=="coach" else "Choose a member"))
    if solo_roster(cfg["slots"]):
        lines.append("Solo test: one account supplies availability for all four player roles.")
    for label,ids in (("Manager",cfg["managers"]),("Bot admin",cfg["admins"])):
        lines.append(f"{label} · "+(", ".join(f"<@{u}>" for u in ids) or "Server permissions only"))
    return "\n".join(lines)

def settings(cfg):
    day=cfg["reminder_day"]
    reminder="Choose a day and time" if day is None or cfg["reminder_min"] is None else f"{DAYS[day]} {clock(cfg['reminder_min'])}"
    return (f"Channel · "+(f"<#{cfg['channel']}>" if cfg["channel"] else "Choose a channel")+
            f"\nTimezone · {cfg['zone']}\nWeek starts · {DAYS[cfg['weekstart']]}\nSlots · {cfg['step']} minutes"+
            f"\nWeekly reminder · {reminder}\nFollow-up · 24 h, {cfg['follow'].upper()} (automatic cycle begins in Phase 2)")

class Setup:
    def __init__(self,s,kind):
        self.s=s
        self.kind=kind
        self.rev,self.d=s.store.draft(s.gid,kind)
        if self.d["stage"]==0 and kind in ("roster","settings"):
            self.d["stage"]=START[kind]
        self.c=self.d["config"]

    def save(self):
        self.rev=self.s.store.checkpoint(self.s.gid,self.kind,self.rev,self.d)

    async def go(self,i,stage):
        self.d["stage"]=stage
        self.save()
        await self.show(i)

    async def show(self,i):
        stage=self.d["stage"]
        c=self.c
        if stage==0:
            async def identity(j):
                async def apply(k,v):
                    if not 2<=len(v[0])<=50:
                        raise ValueError("Team name must contain 2–50 characters.")
                    c.update(team=v[0],short=v[1])
                    await self.go(k,1)
                await form(self.s,j,"Team identity",[("Team name",c["team"],True,50),("Short name",c["short"],False,10)],apply)
            await self.s.page(i,"Team identity",f"Team name · {clean(c['team'])}",cfg=c,builder=lambda v:v.button("Set team identity",identity))
        elif stage==1:
            await self.brand(i)
        elif stage==2:
            rgb=[int(c["primary"][j:j+2],16) for j in (1,3,5)]
            warning="\nThe primary colour is very light or dark. Check the sidebar in your Discord theme." if max(rgb)<50 or min(rgb)>210 else ""
            async def accept(j):
                await self.go(j,5 if self.kind=="branding" else 3)
            def controls(v):
                v.button("Looks good — continue",accept,discord.ButtonStyle.success)
                v.button("Change branding",lambda j:self.go(j,1))
            await self.s.page(i,f"{c['short'] or c['team']} · Practice schedule",
                "Sample schedule header · 4/4 players in baseline · Coach Unconfirmed"+
                f"\nPrimary {c['primary']} · Accent {c['secondary'] or 'team primary'}"+warning,
                cfg=c,builder=controls)
        elif stage==3:
            await self.roster(i)
        elif stage==4:
            await self.scheduling(i)
        else:
            await self.review(i)

    async def brand(self,i):
        c=self.c
        async def details(j):
            async def apply(k,vals):
                c.update(logo=logo_url(vals[0]),footer=vals[1],nick=vals[2])
                await self.go(k,1)
            await form(self.s,j,"Logo and footer",[
                ("Logo: server / none / HTTPS image URL",c["logo"],True,512),
                ("Footer or motto",c["footer"],False,120),("Bot nickname (blank uses team name)",c["nick"],False,32)],apply)
        def palette(field):
            async def selected(j,values):
                if values[0]=="custom":
                    async def apply(k,vals):
                        c[field]=color(vals[0])
                        await self.go(k,1)
                    return await form(self.s,j,"Custom colour",[("Hex colour #RRGGBB",c[field],True,7)],apply)
                c[field]="" if values[0]=="none" else values[0]
                await self.go(j,1)
            return selected
        def build(v):
            opts=[option(k,h) for k,h in SWATCHES.items()]+[option("Custom hex","custom")]
            v.menu("Primary colour",opts,palette("primary"))
            v.menu("Secondary colour",opts+[option("Use primary","none")],palette("secondary"))
            v.button("Logo, nickname and footer",details)
            v.button("Preview branding",lambda j:self.go(j,2),discord.ButtonStyle.primary)
            v.button("Team name",lambda j:self.go(j,0))
        await self.s.page(i,"Branding",f"Primary {c['primary']} · Accent {c['secondary'] or 'team primary'}\nLogo · {clean(c['logo'])}",cfg=c,builder=build)

    async def roster(self,i):
        c=self.c
        async def slot(j,values):
            name=values[0]
            many=name in ("managers","admins")
            async def picked(k,users):
                if any(u.bot or not isinstance(u,discord.Member) or u.guild.id!=self.s.gid for u in users):
                    raise ValueError("Choose a human member of this server.")
                if many:
                    c[name]=[u.id for u in users]
                    return await self.go(k,3)
                u=users[0]
                async def assigned(inter,role):
                    c["slots"][name]=dict(id=u.id,name=u.display_name,role=role)
                    await self.go(inter,3)
                if name=="coach":
                    return await assigned(k,"Coach")
                await self.s.page(k,f"Role for {clean(u.display_name)}","Choose the current role.",cfg=c,
                    builder=lambda v:v.menu("Player role",[option(r) for r in c["roles"]],lambda q,a:assigned(q,a[0])))
            async def fallback(k):
                async def resolve(q,values):
                    ids=re.split(r"[ ,]+",values[0].strip())
                    if len(ids)> (5 if many else 1) or not all(x.isdigit() for x in ids):
                        raise ValueError("Enter the Discord user ID for each selected person.")
                    await q.response.defer()
                    try:
                        users=[await self.s.guild.fetch_member(int(x)) for x in ids]
                    except discord.NotFound:
                        raise ValueError("That member could not be found in this server.") from None
                    await picked(q,users)
                await form(self.s,k,"Select by Discord ID",[("User IDs (separate multiple IDs with spaces)","",True,120)],resolve)
            def choose(v):
                v.picker(discord.ui.UserSelect(placeholder="Choose server member(s)",max_values=5 if many else 1),picked)
                v.button("Enter IDs instead",fallback)
            await self.s.page(j,"Choose "+name,"For the ID fallback, enable Settings → Advanced → Developer Mode, then right-click a member and copy their user ID.",cfg=c,builder=choose)
        async def next_step(j):
            slots=c["slots"]
            validate_roster(c)
            dest=5 if self.kind=="roster" else 4
            if len({slots[k]["role"] for k in PLAYER_SLOTS})<4:
                await self.s.page(j,"Confirm duplicate roles",comp(c),cfg=c,builder=lambda v:
                    (v.button("Keep duplicate roles",lambda k:self.go(k,dest)),v.button("Edit roles",self.roster)))
            else:
                await self.go(j,dest)
        async def solo(j):
            user = j.user
            for player_slot, role in zip(PLAYER_SLOTS, c["roles"]):
                c["slots"][player_slot] = dict(id=user.id, name=user.display_name, role=role)
            if c["slots"].get("coach", {}).get("id") == user.id:
                c["slots"].pop("coach")
            if not c["managers"]:
                c["managers"] = [user.id]
            await self.go(j,3)
        async def clear_coach(j):
            c["slots"].pop("coach", None)
            await self.go(j,3)
        opts=[option(f"Player {n+1}" if s!="coach" else "Coach (optional)",s) for n,s in enumerate(SLOTS)]
        opts.append(option("Manager(s)","managers"))
        if self.s.level=="admin":
            opts.append(option("Designated bot admin(s)","admins"))
        def controls(v):
            v.menu("Assign slot or access",opts,slot)
            v.button("Review roster",next_step,discord.ButtonStyle.primary)
            v.button("Use my account for all four",solo)
            if "coach" in c["slots"]:
                v.button("Leave coach empty",clear_coach)
            if self.s.level=="admin" and c["admins"]:
                async def clear(j):
                    c["admins"]=[]
                    await self.go(j,3)
                v.button("Clear designated admins",clear)
        await self.s.page(i,"Roster and access",comp(c),cfg=c,builder=controls)

    async def scheduling(self,i):
        c=self.c
        async def setvalue(j,k,val):
            c[k]=val
            await self.go(j,4)
        async def pick(j,values):
            field=values[0]
            if field=="zone":
                return await zone_picker(self.s,j,c["zone"],lambda k,z:setvalue(k,field,z))
            if field=="reminder_min":
                return await choose_time(self.s,j,"Local reminder time",15,lambda k,m:setvalue(k,field,m))
            if field in ("weekstart","reminder_day"):
                opts=[option(d,n) for n,d in enumerate(DAYS)]
            elif field=="step":
                opts=[option(f"{n} minutes",n) for n in (15,30,60)]
            else:
                opts=[option("Direct message","dm"),option("Scheduling channel","channel")]
            await self.s.page(j,"Scheduling settings","Choose a value.",cfg=c,builder=lambda v:v.menu("Value",opts,
                lambda k,x:setvalue(k,field,x[0] if field=="follow" else int(x[0]))))
        async def channel(j,items):
            await setvalue(j,"channel",items[0].id)
        async def next_step(j):
            if not c["channel"] or c["reminder_day"] is None or c["reminder_min"] is None:
                raise ValueError("Choose the scheduling channel and the reminder day and time.")
            await self.go(j,5)
        def controls(v):
            v.picker(discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text],placeholder="Scheduling channel"),channel)
            v.menu("Edit a setting",[option(k,val) for k,val in [
                ("Timezone","zone"),("Week start","weekstart"),("Slot granularity","step"),("Reminder day","reminder_day"),
                ("Reminder time","reminder_min"),("Follow-up mode","follow")]],pick)
            v.button("Review settings",next_step,discord.ButtonStyle.primary)
        await self.s.page(i,"Scheduling settings",settings(c),cfg=c,builder=controls)

    def channel_warnings(self):
        ch=self.s.guild.get_channel(self.c["channel"])
        if not ch or not self.s.guild.me:
            return ["Resolve selected channel"]
        perm=ch.permissions_for(self.s.guild.me)
        return [label for key,label in (("view_channel","View Channel"),("send_messages","Send Messages"),
            ("embed_links","Embed Links"),("attach_files","Attach Files")) if not getattr(perm,key)]

    async def review(self,i):
        c=self.c
        missing=self.channel_warnings()
        async def activate(j):
            current=self.channel_warnings()
            if any(x!="Attach Files" for x in current):
                raise ValueError("Fix the channel permissions or choose another channel, then reopen this review.")
            if self.kind=="roster" and self.s.level!="admin":
                actual=self.s.store.current(self.s.gid)[1]
                if actual["admins"]!=self.c["admins"]:
                    raise ValueError("This draft includes a bot admin change. A server admin must finish it.")
            await j.response.defer()
            saved=self.s.store.activate(self.s.gid,self.kind,self.rev,self.d)
            msg="Saved team settings."
            try:
                await self.s.guild.me.edit(nick=(saved["nick"] or (saved["team"][:22]+" Scheduler"))[:32])
            except discord.HTTPException:
                msg+=" The bot could not set its nickname. Grant Change Nickname and check role permissions."
            if self.kind=="setup":
                from ui import embed
                try:
                    await self.s.guild.get_channel(saved["channel"]).send(embed=embed(saved,self.s.guild,"Practice scheduling is open",
                        "Run /setup to choose your timezone and normal practice hours. Use /schedule to see overlaps and /out for time off."),
                        allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    msg+=" The welcome message failed. Check channel permissions and rerun /setup-server."
            await self.s.page(j,"Team settings saved",msg,cfg=saved)
        def controls(v):
            v.button("Activate scheduler" if self.kind=="setup" else "Save changes",activate,discord.ButtonStyle.success)
            v.button("Go back and edit",lambda j:self.go(j,START[self.kind]))
        body=comp(c)+"\n\n"+settings(c)+f"\nPrimary {c['primary']} · Accent {c['secondary'] or 'team primary'}\nLogo · {clean(c['logo'])}"
        if missing:
            body+="\nMissing channel permissions · "+", ".join(missing)
        await self.s.page(i,"Review team settings",body,cfg=c,builder=controls)
