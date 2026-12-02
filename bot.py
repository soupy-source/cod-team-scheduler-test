"""Discord gateway entry point. Run with python bot.py."""
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional
import discord
from discord import app_commands
from store import Store
from ui import Session, embed, private
from server_setup import Setup, settings
from personal import Personal
from activities import Activities
from views import TeamView

log=logging.getLogger("scheduler")

class Scheduler(discord.Client):
    def __init__(self,path):
        super().__init__(intents=discord.Intents(guilds=True),allowed_mentions=discord.AllowedMentions.none())
        self.store=Store(path)
        self.tree=app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()

    async def on_ready(self):
        for guild in self.guilds:
            self.store.ensure(guild.id,guild.name)
        log.info("Online in %d server(s).",len(self.guilds))

    async def on_guild_join(self,guild):
        if self.store.ensure(guild.id,guild.name):
            try:
                owner=await self.fetch_user(guild.owner_id)
                await owner.send(f"CoD Team Scheduler joined {guild.name}. A server administrator can run /setup-server to choose branding, roster and channel.")
            except discord.HTTPException:
                log.info("Owner could not be notified. /setup-server remains available.")

def register(bot):
    tree=bot.tree
    admin=app_commands.Group(name="admin",description="Team configuration and status",guild_only=True)
    baseline=app_commands.Group(name="baseline",description="View and edit personal availability",guild_only=True)
    reminders=app_commands.Group(name="reminders",description="Reminder settings and manual channel test",guild_only=True)
    for group in (admin,baseline,reminders):
        tree.add_command(group)

    async def session(i,name,level="team",target=None,setup=False):
        if not i.guild:
            raise ValueError("Run this command inside your team's Discord server.")
        await i.response.defer(ephemeral=True,thinking=True)
        bot.store.ensure(i.guild.id,i.guild.name)
        s=Session(bot,i,name,level,target,setup)
        s.check(i)
        return s

    @tree.error
    async def error(i,exc):
        actual=getattr(exc,"original",exc)
        if isinstance(actual,ValueError):
            await private(i,str(actual))
        else:
            log.error("Command failed",exc_info=(type(actual),actual,actual.__traceback__))
            await private(i,"The command could not finish. Reopen it to check what was saved and retry.")

    @tree.command(name="setup-server",description="Configure or resume this server’s team scheduler")
    @app_commands.guild_only()
    async def setup_server(i:discord.Interaction):
        s=await session(i,"/setup-server","admin",setup=True)
        await Setup(s,"setup").show(i)

    @admin.command(name="branding",description="Preview and change team identity and colours")
    async def branding(i:discord.Interaction):
        s=await session(i,"/admin branding","admin")
        await Setup(s,"branding").show(i)

    @admin.command(name="roster",description="Edit player slots, roles, coach and manager access")
    async def roster(i:discord.Interaction):
        s=await session(i,"/admin roster","manager")
        _,c=bot.store.current(i.guild_id)
        if i.permissions.manage_guild or i.permissions.administrator or i.user.id in c["admins"]:
            s.level="admin"
        await Setup(s,"roster").show(i)

    @admin.command(name="activities",description="Edit team practice types, quorum and coach requirements")
    async def activities(i:discord.Interaction):
        await Activities(await session(i,"/admin activities","manager")).menu(i)

    @admin.command(name="status",description="Review activation, baselines and recent responses")
    async def status(i:discord.Interaction):
        s=await session(i,"/admin status","admin",setup=True)
        _,c=bot.store.current(i.guild_id)
        if not c["active"]:
            _,d=bot.store.draft(i.guild_id,"setup")
            return await s.page(i,"Server setup in progress",f"Saved wizard step {d['stage']+1} of 6. Run /setup-server to resume.")
        s.setup=False
        s.check(i)
        await TeamView(s).manager(i,True)

    async def person(i,cmd,member):
        s=await session(i,cmd,"team",member.id if member else i.user.id)
        return Personal(s)

    @tree.command(name="setup",description="Set up a personal timezone and normal practice week")
    @app_commands.guild_only()
    async def setup(i:discord.Interaction,member:Optional[discord.Member]=None):
        await (await person(i,"/setup",member)).setup(i)

    @baseline.command(name="view",description="See your normal week in your timezone")
    async def baseline_view(i:discord.Interaction,member:Optional[discord.Member]=None):
        await (await person(i,"/baseline view",member)).baseline(i)

    def baseline_command(action):
        async def handle(i:discord.Interaction,member:Optional[discord.Member]=None):
            await (await person(i,"/baseline "+action,member)).edit(i,action)
        baseline.command(name=action,description=action.capitalize()+" a normal practice window")(handle)
    for action in ("add","edit","remove"):
        baseline_command(action)

    @tree.command(name="out",description="Enter full-day or partial time off")
    @app_commands.guild_only()
    async def out(i:discord.Interaction,member:Optional[discord.Member]=None):
        await (await person(i,"/out",member)).out(i)

    @tree.command(name="timeoff",description="Review, edit or cancel upcoming time off")
    @app_commands.guild_only()
    async def timeoff(i:discord.Interaction,member:Optional[discord.Member]=None):
        await (await person(i,"/timeoff",member)).timeoff(i)

    @tree.command(name="schedule",description="See the week’s strongest overlaps by practice type and day")
    @app_commands.guild_only()
    async def schedule(i:discord.Interaction,week:Literal["current","next"]="current",public:bool=False):
        s=await session(i,"/schedule")
        await TeamView(s,1 if week=="next" else 0).schedule(i,public)

    @tree.command(name="who",description="Check four player roles and coach coverage on a chosen day")
    @app_commands.guild_only()
    async def who(i:discord.Interaction):
        s=await session(i,"/who")
        view=TeamView(s)
        data=s.store.load(s.gid)
        from zoneinfo import ZoneInfo
        view.day=datetime.now(ZoneInfo(data["cfg"]["zone"])).date()
        await view.schedule(i)

    @tree.command(name="manager",description="See response status, ranked windows and your next action")
    @app_commands.guild_only()
    async def manager(i:discord.Interaction):
        await TeamView(await session(i,"/manager","manager")).manager(i)

    @reminders.command(name="settings",description="See and edit the scheduling channel, timezone and reminder options")
    async def reminder_settings(i:discord.Interaction):
        s=await session(i,"/reminders settings","manager")
        _,c=bot.store.current(s.gid)
        await s.page(i,"Reminder settings",settings(c),builder=lambda v:v.button("Edit settings",lambda j:Setup(s,"settings").show(j)))

    @reminders.command(name="test",description="Post a branded manual test in the scheduling channel")
    async def reminder_test(i:discord.Interaction):
        s=await session(i,"/reminders test","manager")
        w,_,pending,_,_=TeamView(s).report()
        cfg=w.data["cfg"]
        ids=[discord.Object(id=p["id"]) for p in pending]
        body="Check your usual hours with /baseline view or add time off with /out. This is a manual test for the week of "+str(w.start)+"."
        await i.channel.send(" ".join(f"<@{p.id}>" for p in ids) or None,
            embed=embed(cfg,i.guild,"Practice availability · test",body),view=TestButtons(bot),
            allowed_mentions=discord.AllowedMentions(users=ids,roles=False,everyone=False,replied_user=False))
        await s.page(i,"Test reminder posted",f"<#{cfg['channel']}> · {len(ids)} unconfirmed roster member(s) mentioned.")

class TestButtons(discord.ui.View):
    def __init__(self,bot):
        super().__init__(timeout=None)
        self.bot=bot
    async def open(self,i,cmd):
        try:
            await i.response.defer(ephemeral=True,thinking=True)
            s=Session(self.bot,i,cmd,"personal",i.user.id)
            s.check(i)
            p=Personal(s)
            if cmd=="/out":
                await p.out(i)
            else:
                await p.baseline(i)
        except ValueError as exc:
            await private(i,str(exc))
    @discord.ui.button(label="Review baseline",custom_id="scheduler:pilot:baseline",style=discord.ButtonStyle.primary)
    async def review(self,i:discord.Interaction,button:discord.ui.Button):
        await self.open(i,"/baseline view")
    @discord.ui.button(label="Add time off",custom_id="scheduler:pilot:out")
    async def add_off(self,i:discord.Interaction,button:discord.ui.Button):
        await self.open(i,"/out")

def main():
    token=os.environ.get("DISCORD_TOKEN","").strip()
    if not token:
        raise SystemExit("Set DISCORD_TOKEN in the service's secret settings before starting.")
    provider=os.environ.get("RAILWAY_ENVIRONMENT_ID")
    mount=os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    if provider and not mount and os.path.ismount("/data"):
        mount="/data"
    if provider and not mount:
        raise SystemExit("Attach the persistent volume at /data, then redeploy.")
    path=Path(os.environ.get("DATABASE_PATH") or (Path(mount or "data")/"scheduler.sqlite3"))
    if provider and not path.resolve().is_relative_to(Path(mount).resolve()):
        raise SystemExit("DATABASE_PATH must be located on the mounted Railway volume.")
    bot=Scheduler(path)
    register(bot)
    async def start():
        async with bot:
            bot.add_view(TestButtons(bot))
            await bot.start(token)
    import asyncio
    logging.basicConfig(level=logging.INFO)
    asyncio.run(start())

if __name__=="__main__":
    main()
