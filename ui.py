"""Shared Discord components. Each click rechecks the live guild, channel and actor."""
import asyncio
import logging
import re
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlparse
import discord
from schedule import auth, can_edit, clock
from store import DAYS, solo_roster

log=logging.getLogger(__name__)
REGIONS=["UTC","America/New_York","America/Chicago","America/Denver","America/Los_Angeles",
         "America/Phoenix","America/Toronto","America/Vancouver","America/Mexico_City",
         "America/Sao_Paulo","Europe/London","Europe/Paris","Europe/Berlin","Asia/Kolkata",
         "Asia/Tokyo","Australia/Sydney","Pacific/Auckland"]

def clean(s):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(s)))

def color(s):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}",s):
        raise ValueError("Choose a six-digit hex colour, for example #336699.")
    return s.upper()

def zone(s):
    try:
        ZoneInfo(s)
    except (ValueError,ZoneInfoNotFoundError):
        raise ValueError("Choose a listed timezone or enter an IANA name such as Europe/London.") from None
    return s

def logo_url(s):
    if s in ("server","none"):
        return s
    p=urlparse(s)
    if p.scheme!="https" or not p.hostname or p.username or p.password or len(s)>512:
        raise ValueError("Use an HTTPS image URL, server, or none.")
    return s

def embed(cfg,guild,title,body=""):
    e=discord.Embed(title=title[:256],description=body[:4096] or None,color=int(cfg["primary"][1:],16))
    icon=cfg["logo"]
    if icon=="server":
        icon=str(guild.icon.url) if guild.icon else ""
    if icon and icon!="none":
        e.set_thumbnail(url=icon)
    team = cfg["team"][:50]
    if solo_roster(cfg["slots"]):
        team += " · Solo test (1 account, 4 player slots)"
    e.set_author(name=team)
    if cfg["footer"]:
        e.set_footer(text=cfg["footer"])
    return e

def option(label,value=None,description=None):
    return discord.SelectOption(label=str(label)[:100],value=str(value if value is not None else label),
                                description=description[:100] if description else None)

async def private(i,text):
    if i.response.is_done():
        await i.followup.send(text,ephemeral=True)
    else:
        await i.response.send_message(text,ephemeral=True)

class Session:
    def __init__(self,bot,i,command,level,target=None,setup=False):
        self.bot=bot
        self.store=bot.store
        self.actor=i.user.id
        self.guild=i.guild
        self.gid=i.guild_id
        self.level=level
        self.target=target
        self.command=command
        self.setup=setup
        self.view=None
        self.serial=0
        self.lock=asyncio.Lock()
        self.last=time.monotonic()

    def check(self,i):
        if not self.gid or i.guild_id!=self.gid or i.user.id!=self.actor:
            raise ValueError(f"Open {self.command} yourself to use these controls.")
        _,cfg=self.store.current(self.gid)
        manage=i.permissions.manage_guild or i.permissions.administrator
        if not auth(cfg,self.actor,self.level,manage):
            raise ValueError(f"Your account does not have access to this action for {cfg['team']}.")
        if not self.setup and not cfg["active"]:
            raise ValueError("An admin needs to activate /setup-server first.")
        if not self.setup and cfg["active"] and i.channel_id!=cfg["channel"]:
            raise ValueError(f"Use <#{cfg['channel']}> for this team's scheduler.")
        if self.target is not None and not can_edit(cfg,self.actor,self.target,manage):
            raise ValueError("Choose a current roster member you can edit.")
        return cfg

    async def page(self,i,title,body="",*,cfg=None,fields=(),builder=None,public=False):
        cfg=cfg or self.store.current(self.gid)[1]
        e=embed(cfg,self.guild,title,body)
        for name,value in fields:
            e.add_field(name=name[:256],value=value[:1024] or "—",inline=False)
        view=Controls(self,self.serial+1) if builder else None
        if builder:
            builder(view)
        kwargs=dict(embed=e,view=view,allowed_mentions=discord.AllowedMentions.none())
        if public:
            await i.channel.send(**kwargs)
            await private(i,"Posted the schedule in this channel.")
        elif i.response.is_done():
            await i.edit_original_response(**kwargs)
        elif i.type in (discord.InteractionType.component,discord.InteractionType.modal_submit) and i.message:
            await i.response.edit_message(**kwargs)
        else:
            await i.response.send_message(ephemeral=True,**kwargs)
        if self.view:
            self.view.stop()
        self.serial+=1
        self.view=view
        self.last=time.monotonic()
        if view:
            view.origin=i
            if public:
                # The controller only needs an expiry message on private flows.
                view.origin=None

    async def guarded(self,i,serial,fn,*args):
        try:
            async with self.lock:
                self.check(i)
                if serial!=self.serial or time.monotonic()-self.last>900:
                    raise ValueError(f"This screen expired. Run {self.command} to continue.")
                self.last=time.monotonic()
                await fn(i,*args)
        except ValueError as exc:
            await private(i,str(exc))
        except Exception:
            log.exception("Discord action failed on %s",self.command)
            await private(i,f"Couldn't finish this action. Open {self.command} to check the saved state and retry.")

class Controls(discord.ui.View):
    def __init__(self,s,serial):
        super().__init__(timeout=840)
        self.s=s
        self.serial=serial
        self.origin=None

    async def on_timeout(self):
        if self.origin and self.serial==self.s.serial:
            try:
                await self.origin.edit_original_response(content=f"This screen expired. Run {self.s.command} to resume.",view=None)
            except discord.HTTPException:
                pass

    def button(self,label,callback,style=discord.ButtonStyle.secondary,row=None):
        b=discord.ui.Button(label=label[:80],style=style,row=row)
        async def clicked(i):
            await self.s.guarded(i,self.serial,callback)
        b.callback=clicked
        self.add_item(b)

    def picker(self,item,callback):
        async def selected(i):
            await self.s.guarded(i,self.serial,callback,list(item.values))
        item.callback=selected
        self.add_item(item)

    def menu(self,hint,choices,callback,multiple=False):
        self.picker(discord.ui.Select(placeholder=hint[:150],options=choices,min_values=1,
                    max_values=len(choices) if multiple else 1),callback)

async def form(s,i,title,fields,submit):
    modal=discord.ui.Modal(title=title[:45],timeout=840)
    items=[]
    for label,default,required,limit in fields:
        item=discord.ui.TextInput(label=label[:45],default=str(default or ""),required=required,max_length=limit)
        items.append(item)
        modal.add_item(item)
    serial=s.serial
    async def done(inter):
        await s.guarded(inter,serial,submit,[str(t.value).strip() for t in items])
    modal.on_submit=done
    await i.response.send_modal(modal)

async def zone_picker(s,i,current,callback):
    async def pick(inter,values):
        if values[0]=="custom":
            async def entered(j,v):
                await callback(j,zone(v[0]))
            await form(s,inter,"Timezone",[("IANA name (e.g. Europe/London)",current,True,100)],entered)
        else:
            await callback(inter,values[0])
    opts=[option(z) for z in dict.fromkeys([current]+REGIONS)]+[option("Enter another timezone","custom")]
    await s.page(i,"Choose a timezone",f"Current selection: {current}",builder=lambda v:v.menu("Timezone",opts,pick))

async def choose_time(s,i,title,step,callback,midnight_end=False):
    async def hour(inter,v):
        h=int(v[0])
        if h==24:
            return await callback(inter,1440)
        if step==60:
            return await callback(inter,h*60)
        async def minute(j,values):
            await callback(j,int(values[0]))
        options=[option(clock(h*60+m),h*60+m) for m in range(0,60,step)]
        await s.page(inter,title,"Choose the minute.",builder=lambda w:w.menu("Time",options,minute))
    opts=[option(f"{h:02}:00 hour",h) for h in range(24)]
    if midnight_end:
        opts.append(option("24:00 · end of day",24))
    await s.page(i,title,"Choose the hour in local time.",builder=lambda w:w.menu("Hour",opts,hour))

async def pick_page(s,i,title,body,items,callback,offset=0,extras=None):
    def build(v):
        batch=items[offset:offset+25]
        if batch:
            v.menu("Choose an entry",batch,callback)
        if offset:
            v.button("Previous entries",lambda j:pick_page(s,j,title,body,items,callback,offset-25,extras))
        if offset+25<len(items):
            v.button("More entries",lambda j:pick_page(s,j,title,body,items,callback,offset+25,extras))
        if extras:
            extras(v)
    await s.page(i,title,body,builder=build if items or extras else None)
