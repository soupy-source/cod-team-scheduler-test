import copy
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from schedule import Week, auth, can_edit, coach_text, entry_covers, midnight, week_of
from store import Changed, PLAYER_SLOTS, ROLES, SLOTS, Store, key, solo_roster

WEEK=date(2027,1,4)
UTC=timezone.utc

class Pilot(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"pilot.sqlite3"
        self.store=Store(self.path)
        self.teams={1:"North Test",2:"South Test"}
        for g,team in self.teams.items():
            self.store.ensure(g,team)
            vr,d=self.store.draft(g,"setup")
            cfg=d["config"]
            cfg.update(channel=500+g,managers=[100*g],zone="UTC",reminder_day=2,reminder_min=600,
                       primary="#008F85" if g==1 else "#CC8844")
            for n,(slot,role) in enumerate(zip(SLOTS,(*ROLES,"Coach"))):
                cfg["slots"][slot]=dict(id=101 if n==0 else 100*g+1+n,name=f"{team} {role}",role=role)
            vr=self.store.checkpoint(g,"setup",vr,d)
            self.store.activate(g,"setup",vr,d)
        self.scrim,self.vod=list(self.store.load(1)["acts"])[:2]

    def window(self,uid,start=1080,end=1260,types=None,day=0,zone="UTC"):
        w=dict(id=key(),day=day,start=start,end=end,types=types or [self.scrim],zone=zone)
        version=self.store.load(1)["members"][uid]["baseline_rev"]
        self.store.save_windows(1,uid,version,zone,[w])
        return w

    def line_up(self):
        for u in range(101,106):
            self.window(u)

    def wk(self):
        return Week(self.store.load(1),WEEK)

    def absence(self,uid=103,start=0,end=1440,reason="private test"):
        o=dict(id=key(),first=str(WEEK),last=str(WEEK),start=start,end=end,zone="UTC",reason=reason)
        self.store.save_off(1,uid,o)
        return o

    def snapshot(self,uid,wins,status="confirmed"):
        with self.store.db(True) as db:
            db.execute("INSERT OR REPLACE INTO weekly VALUES(?,?,?,?,?)",(1,uid,str(WEEK),status,json.dumps(wins)))

    def test_two_guilds_same_user_separate_settings_and_baselines(self):
        self.window(101)
        other=self.store.load(2)
        self.assertEqual([],other["windows"])
        self.assertEqual("#CC8844",other["cfg"]["primary"])
        self.assertTrue(set(other["acts"]).isdisjoint(self.store.load(1)["acts"]))
        self.assertNotIn("North Test",json.dumps(other["cfg"]))

    def test_tentative_full_squad_coach_status_separate(self):
        self.line_up()
        b=self.wk().ranked(self.scrim)[0]
        self.assertEqual((4,180),(b.count,b.minutes))
        self.assertEqual(("baseline, unconfirmed",)*5,b.states)
        self.assertIn("Unconfirmed",coach_text(b.states[-1]))

    def test_timeoff_overrides_confirmation_and_names_missing_role(self):
        self.line_up()
        w=self.window(103)
        self.snapshot(103,[w])
        self.absence(start=1110,end=1200)
        week=self.wk()
        sample=next(b for b in week.blocks(self.scrim) if b.states[2]=="out" and b.count==3)
        self.assertEqual("Entry SMG",week.people[2]["role"])
        self.assertEqual("baseline, unconfirmed",sample.states[-1])
        self.assertEqual(4,week.states(datetime(2027,1,4,18,0,tzinfo=UTC),self.scrim)[:4].count("baseline, unconfirmed")+1)

    def test_coach_never_adds_player(self):
        self.window(105)
        self.assertFalse(self.wk().ranked(self.scrim))
        self.line_up()
        self.absence(uid=105)
        b=self.wk().ranked(self.scrim)[0]
        self.assertEqual(4,b.count)
        self.assertIn("Unavailable",coach_text(b.states[-1]))

    def test_activity_filter_and_coach_required(self):
        self.line_up()
        for u in (101,102,104):
            self.window(u,types=[self.scrim,self.vod])
        b=self.wk().ranked(self.vod)[0]
        self.assertEqual(3,b.count)
        self.assertEqual("unavailable",b.states[-1])

    def test_preferred_coach_arrival_does_not_split_long_scrim(self):
        self.line_up()
        self.window(105,start=1140,end=1200)
        b=self.wk().ranked(self.scrim)[0]
        self.assertEqual((4,180),(b.count,b.minutes))
        self.assertIn("full block",coach_text(b.states[-1]))

    def test_manager_never_recommends_elapsed_time(self):
        self.line_up()
        remaining=self.wk().ranked(self.scrim,after=datetime(2027,1,4,19,3,tzinfo=UTC))
        self.assertEqual(datetime(2027,1,4,19,30,tzinfo=UTC),remaining[0].start)
        self.assertFalse(self.wk().ranked(self.scrim,after=datetime(2027,1,5,tzinfo=UTC)))

    def test_required_coach_wins_over_longer_unstaffed_review(self):
        for uid in (101,102,103):
            self.window(uid,types=[self.vod])
        self.window(105,start=1140,end=1200,types=[self.vod])
        b=self.wk().ranked(self.vod)[0]
        self.assertEqual((3,60,"baseline, unconfirmed"),(b.count,b.minutes,b.states[-1]))

    def test_duplicate_roster_rejected_and_live_team_untouched(self):
        v,d=self.store.draft(1,"roster")
        d["config"]["slots"]["coach"]["id"]=101
        v=self.store.checkpoint(1,"roster",v,d)
        with self.assertRaises(ValueError):
            self.store.activate(1,"roster",v,d)
        self.assertEqual(105,self.store.current(1)[1]["slots"]["coach"]["id"])

    def save_roster(self, slots):
        version, draft = self.store.draft(1, "roster")
        draft["config"]["slots"] = slots
        version = self.store.checkpoint(1, "roster", version, draft)
        self.store.activate(1, "roster", version, draft)

    def test_four_real_players_without_coach(self):
        slots = self.store.current(1)[1]["slots"]
        coach = slots.pop("coach")
        self.save_roster(slots)
        for uid in range(101,105):
            self.window(uid, types=[self.scrim,self.vod])
        wk = self.wk()
        scrim = wk.ranked(self.scrim)[0]
        self.assertFalse(solo_roster(slots))
        self.assertEqual(4, len(wk.responses()))
        self.assertEqual((4, "Coach unassigned"), (scrim.count, coach_text(scrim.coach_state)))
        self.assertTrue(scrim.qualifies(wk.data["acts"][self.scrim]))
        self.assertFalse(wk.ranked(self.vod)[0].qualifies(wk.data["acts"][self.vod]))
        self.assertFalse(can_edit(wk.data["cfg"],100,coach["id"]))
        self.save_roster(dict(slots, coach=coach))
        self.assertEqual(5, len(self.wk().people))

    def test_one_account_projects_four_slots_and_one_response_after_restart(self):
        cfg = self.store.current(1)[1]
        slots = {slot: dict(id=101,name="Tester",role=role) for slot,role in zip(PLAYER_SLOTS,ROLES)}
        self.save_roster(slots)
        self.assertTrue(solo_roster(slots))
        self.window(101)
        self.store = Store(self.path)
        wk = self.wk()
        self.assertEqual(4, wk.ranked(self.scrim)[0].count)
        self.assertEqual([101], list(wk.member_responses()))
        self.assertEqual(", ".join(ROLES), wk.members[101]["role"])
        self.assertEqual("baseline, unconfirmed", wk.member_responses()[101][1])
        self.absence(uid=101)
        states = self.wk().states(datetime(2027,1,4,19,tzinfo=UTC),self.scrim)
        self.assertEqual(("out",)*4, states)
        self.assertFalse(self.wk().ranked(self.scrim))
        self.save_roster(cfg["slots"])
        self.assertFalse(solo_roster(self.wk().data["cfg"]["slots"]))
        self.assertEqual(5, len(self.wk().member_responses()))
        self.assertFalse(solo_roster(self.store.current(2)[1]["slots"]))

    def test_partial_or_missing_player_rosters_cannot_activate(self):
        for missing in (False,True):
            with self.subTest(missing=missing):
                slots = self.store.current(1)[1]["slots"]
                if missing:
                    slots.pop("player2")
                else:
                    slots["player2"]["id"] = slots["player1"]["id"]
                with self.assertRaises(ValueError):
                    self.save_roster(slots)
                self.assertEqual(102,self.store.current(1)[1]["slots"]["player2"]["id"])

    def test_partial_timeoff_cannot_be_counted_as_full_slot(self):
        self.line_up()
        self.absence(start=1095,end=1110)
        b=next(b for b in self.wk().blocks(self.scrim) if b.start.hour==18 and b.start.minute==0 and b.day==WEEK)
        self.assertEqual((3,"out"),(b.count,b.states[2]))

    def test_weekly_snapshot_survives_edit_and_changed_week_is_independent(self):
        w=self.window(101)
        self.snapshot(101,[w],"changed")
        self.window(101,start=600,end=630)
        now=datetime(2027,1,4,18,30,tzinfo=UTC)
        self.assertEqual("confirmed",self.wk().states(now,self.scrim)[0])
        next_w=Week(self.store.load(1),WEEK+timedelta(weeks=1))
        self.assertEqual("unavailable",next_w.states(now+timedelta(weeks=1),self.scrim)[0])

    def test_time_zone_and_overnight(self):
        self.window(101,start=1380,end=90,zone="America/New_York")
        when=datetime(2027,1,5,5,30,tzinfo=UTC)
        self.assertEqual("baseline, unconfirmed",self.wk().states(when,self.scrim)[0])
        self.assertEqual("unavailable",self.wk().states(when+timedelta(hours=1),self.scrim)[0])

    def test_dst_real_instants(self):
        zone="America/New_York"
        dates=[(date(2026,3,8),23),(date(2026,11,1),25)]
        for d,hours in dates:
            self.assertEqual(hours*3600,(midnight(d+timedelta(days=1),zone)-midnight(d,zone)).total_seconds())
        w=dict(day=6,start=60,end=120,zone=zone,types=[self.scrim])
        for hour in (5,6):
            self.assertTrue(entry_covers(w,datetime(2026,11,1,hour,30,tzinfo=UTC),self.scrim))

    def test_week_start_uses_guild_zone(self):
        cfg=dict(zone="America/Los_Angeles",weekstart=0)
        self.assertEqual(date(2026,12,28),week_of(cfg,datetime(2027,1,4,1,tzinfo=UTC)))
        self.assertEqual(date(2027,1,4),week_of(cfg,datetime(2027,1,4,1,tzinfo=UTC),1))

    def test_permissions_and_departed_member(self):
        cfg=self.store.current(1)[1]
        self.assertTrue(can_edit(cfg,100,101))
        self.assertFalse(can_edit(cfg,101,102))
        self.assertFalse(auth(cfg,200,"manager"))
        self.assertFalse(auth(cfg,999,"team"))
        self.assertTrue(can_edit(cfg,999,101,True))
        self.assertFalse(can_edit(cfg,100,999))

    def test_optimistic_drafts_and_restart(self):
        v,d=self.store.draft(1,"branding")
        d["config"]["primary"]="#ABCDEF"
        new=self.store.checkpoint(1,"branding",v,d)
        with self.assertRaises(Changed):
            self.store.checkpoint(1,"branding",v,d)
        self.store=Store(self.path)
        self.assertEqual(new,self.store.draft(1,"branding")[0])
        self.store.activate(1,"branding",new,d)
        self.assertEqual("#ABCDEF",self.store.current(1)[1]["primary"])
        self.assertEqual("#CC8844",self.store.current(2)[1]["primary"])

    def test_baseline_write_conflict_rollback(self):
        w=self.window(101)
        with self.assertRaises(Changed):
            self.store.save_windows(1,101,0,"UTC",[])
        self.assertEqual(w["id"],self.store.load(1)["windows"][0]["id"])
        with self.assertRaises(ValueError):
            self.store.save_windows(1,101,1,"UTC",[dict(w,types=["wrong-team"])])
        self.assertEqual(1,self.store.load(1)["members"][101]["baseline_rev"])

    def test_activity_delete_guard_and_stable_rename(self):
        self.window(101)
        a=self.store.load(1)["acts"][self.scrim]
        with self.assertRaises(ValueError):
            self.store.activity(1,self.scrim,None,a)
        self.store.activity(1,self.scrim,dict(a,name="League practice"),a)
        self.assertEqual(1,self.wk().ranked(self.scrim)[0].count)

    def test_roster_replacement_preserves_history_and_old_member_windows(self):
        self.window(101)
        v,d=self.store.draft(1,"roster")
        d["config"]["slots"]["player1"]=dict(id=800,name="New player",role="Main AR")
        v=self.store.checkpoint(1,"roster",v,d)
        self.store.activate(1,"roster",v,d)
        self.assertFalse(self.wk().ranked(self.scrim))
        self.assertEqual(101,self.store.load(1)["windows"][0]["uid"])
        with self.store.db() as db:
            hist=[json.loads(r[0]) for r in db.execute("SELECT assignment FROM roster_history WHERE gid=1 ORDER BY instant")]
        self.assertEqual([101,800],[x["player1"]["id"] for x in hist])

    def test_timeoff_edit_cancel_ownership_and_restart(self):
        o=self.absence()
        saved=self.store.load(1)["off"][0]
        with self.assertRaises(Changed):
            self.store.save_off(2,103,None,saved)
        self.store=Store(self.path)
        self.assertEqual("private test",self.store.load(1)["off"][0]["reason"])
        self.store.save_off(1,103,None,saved)
        self.assertFalse(self.store.load(1)["off"])

    def test_full_week_out_resolves_only_that_members_response(self):
        self.line_up()
        o=self.absence()
        prev=self.store.load(1)["off"][0]
        self.store.save_off(1,103,dict(o,last=str(WEEK+timedelta(days=6))),prev)
        self.assertEqual(["baseline, unconfirmed","baseline, unconfirmed","out","baseline, unconfirmed","baseline, unconfirmed"],self.wk().responses())

if __name__=="__main__":
    unittest.main()
