from ui import clean, color, form, option, pick_page
from store import key
import discord

class Activities:
    def __init__(self,s):
        self.s=s

    async def menu(self,i):
        data=self.s.store.load(self.s.gid)
        acts=data["acts"]
        async def selected(j,vals):
            aid=vals[0]
            await self.edit(j,aid,acts[aid],acts[aid].copy())
        async def add(j):
            await self.edit(j,key(),None,dict(name="New activity",color="",emoji="🎮",players=4,coach="preferred",minutes=60,active=True))
        opts=[option(a["name"]+("" if a["active"] else " · inactive"),k) for k,a in acts.items()]
        await pick_page(self.s,i,"Practice activities","Choose an activity to edit. Existing windows follow its stable ID.",opts,selected,extras=lambda v:v.button("Add activity",add))

    async def edit(self,i,aid,old,a):
        async def style(j):
            async def update(k,vals):
                name,col,em,duration=vals
                if not duration.isdigit() or not 15<=int(duration)<=1440:
                    raise ValueError("Duration must be between 15 and 1440 minutes.")
                a.update(name=name,color=color(col) if col else "",emoji=em,minutes=int(duration))
                await self.edit(k,aid,old,a)
            await form(self.s,j,"Activity details",[("Activity name",a["name"],True,50),("Hex colour · blank for team colour",a["color"],False,7),
                ("Emoji",a["emoji"],True,12),("Typical minutes",a["minutes"],True,4)],update)
        async def change(j,k,val):
            a[k]=val
            await self.edit(j,aid,old,a)
        async def save(j):
            self.s.store.activity(self.s.gid,aid,a,old)
            await self.s.page(j,"Activity saved",f"{a['emoji']} {clean(a['name'])} · {a['players']}/4 · coach {a['coach']} · {a['minutes']} minutes",
                builder=lambda v:v.button("Activities",self.menu))
        async def remove(j):
            async def yes(k):
                self.s.store.activity(self.s.gid,aid,None,old)
                await self.s.page(k,"Activity removed",clean(a["name"]),builder=lambda v:v.button("Activities",self.menu))
            await self.s.page(j,"Remove activity?",clean(a["name"]),builder=lambda v:(v.button("Remove unused activity",yes,discord.ButtonStyle.danger),v.button("Back",self.menu)))
        def controls(v):
            v.menu("Playing quorum",[option(f"{n}/4 players",n) for n in range(1,5)],lambda j,vals:change(j,"players",int(vals[0])))
            v.menu("Coach attendance",[option(x) for x in ("required","preferred","not-needed")],lambda j,vals:change(j,"coach",vals[0]))
            v.button("Edit details",style)
            v.button("Deactivate" if a["active"] else "Reactivate",lambda j:change(j,"active",not a["active"]))
            v.button("Save activity",save,discord.ButtonStyle.success)
            if old:
                v.button("Delete",remove)
        await self.s.page(i,"Edit practice activity",f"{a['emoji']} {clean(a['name'])} · {'active' if a['active'] else 'inactive'}\n{a['players']}/4 players · coach {a['coach']} · {a['minutes']} min · {a['color'] or 'team primary'}",builder=controls)
