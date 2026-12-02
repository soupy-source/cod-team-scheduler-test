"""Exercise the installed Discord SDK and inspect outgoing payloads without a token."""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

@unittest.skipUnless(importlib.util.find_spec("discord"),"Install requirements.txt for Discord adapter tests")
class DiscordAdapter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import discord
        import test_scheduler
        from bot import Scheduler, register
        fixture=test_scheduler.Pilot()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.line_up()
        self.app=Scheduler(fixture.path)
        register(self.app)
        self.fixture=fixture
        self.guild=Mock()
        self.guild.id=1
        self.guild.icon=None
        self.guild.name="Personal test"
        self.inter=SimpleNamespace(guild=self.guild,guild_id=1,user=SimpleNamespace(id=100),
            channel_id=501,channel=SimpleNamespace(send=AsyncMock()),
            permissions=SimpleNamespace(manage_guild=False,administrator=False),
            type=discord.InteractionType.application_command,
            message=None,response=SimpleNamespace(is_done=lambda:False,send_message=AsyncMock(),
                send_modal=AsyncMock(),defer=AsyncMock(),edit_message=AsyncMock()),
            edit_original_response=AsyncMock(),followup=SimpleNamespace(send=AsyncMock()))

    async def test_slash_tree_and_intents(self):
        from discord import app_commands
        names={c.qualified_name for c in self.app.tree.walk_commands() if isinstance(c,app_commands.Command)}
        self.assertEqual(names,{"setup-server","setup","out","timeoff","schedule","who","manager",
            "admin branding","admin roster","admin activities","admin status","baseline view",
            "baseline add","baseline edit","baseline remove","reminders settings","reminders test"})
        self.assertTrue(self.app.intents.guilds)
        self.assertFalse(self.app.intents.members or self.app.intents.presences or self.app.intents.message_content)
        for cmd in self.app.tree.get_commands():
            self.assertTrue(cmd.to_dict(self.app.tree)["name"])

    async def test_setup_button_and_modal(self):
        from server_setup import Setup
        from ui import Session
        self.inter.permissions.manage_guild=True
        s=Session(self.app,self.inter,"/setup-server","admin",setup=True)
        await Setup(s,"setup").show(self.inter)
        payload=self.inter.response.send_message.await_args.kwargs
        self.assertTrue(payload["ephemeral"])
        self.assertEqual("North Test",payload["embed"].to_dict()["author"]["name"])
        b=payload["view"].children[0]
        await b.callback(self.inter)
        modal=self.inter.response.send_modal.await_args.args[0]
        self.assertEqual("Team identity",modal.title)
        self.assertEqual(2,len(modal.children))
        s.view.stop()
        modal.stop()

    async def test_public_summary_excludes_private_reasons(self):
        from views import TeamView
        from ui import Session
        from schedule import week_of
        cfg=self.app.store.current(1)[1]
        start=week_of(cfg)
        entry=dict(id="off",first=str(start),last=str(start),start=0,end=1440,zone="UTC",reason="PRIVATE_REASON")
        self.app.store.save_off(1,103,entry)
        s=Session(self.app,self.inter,"/manager","manager")
        await TeamView(s).post(self.inter)
        payload=self.inter.channel.send.await_args.kwargs["embed"].to_dict()
        self.assertIn("North Test",str(payload))
        self.assertIn(str(start),str(payload))
        self.assertNotIn("PRIVATE_REASON",str(payload))
        self.assertNotIn("South Test",str(payload))
        if s.view:
            s.view.stop()

    async def test_solo_roster_control_and_team_views(self):
        from server_setup import Setup
        from store import PLAYER_SLOTS
        from ui import Session
        from views import TeamView
        self.inter.permissions.manage_guild=True
        self.inter.user.display_name="Solo tester"
        s=Session(self.app,self.inter,"/admin roster","admin")
        wizard=Setup(s,"roster")
        async def press(label):
            control=next(b for b in s.view.children if getattr(b,"label",None)==label)
            await control.callback(self.inter)
        await wizard.show(self.inter)
        await press("Leave coach empty")
        await press("Use my account for all four")
        self.assertEqual(set(PLAYER_SLOTS),set(wizard.c["slots"]))
        self.assertTrue(all(p["id"]==100 for p in wizard.c["slots"].values()))
        await press("Review roster")
        self.assertEqual(5,wizard.d["stage"])
        self.app.store.activate(1,"roster",wizard.rev,wizard.d)
        self.fixture.window(100)
        team=TeamView(s)
        _,_,pending,status,_=team.report()
        self.assertEqual([100],[p["id"] for p in pending])
        self.assertIn("Coach unassigned",status)
        for render in (team.schedule,team.manager,team.post):
            await render(self.inter)
        public=self.inter.channel.send.await_args.kwargs["embed"]
        self.assertIn("Solo test",public.author.name)
        self.assertIn("Coach unassigned",str(public.to_dict()))
        if s.view:
            s.view.stop()

    async def test_week_and_manager_render_within_discord_limits(self):
        from views import TeamView
        from ui import Session
        s=Session(self.app,self.inter,"/manager","manager")
        view=TeamView(s)
        for method in [view.schedule,view.manager]:
            await method(self.inter)
            payload=self.inter.response.send_message.await_args.kwargs
            e=payload["embed"]
            self.assertLessEqual(len(e),6000)
            self.assertTrue(all(len(f.value)<=1024 for f in e.fields))
            self.assertLessEqual(len(payload["view"].to_components()),5)
            self.assertNotIn("South Test",str(e.to_dict()))
        s.view.stop()
