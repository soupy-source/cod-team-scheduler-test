"""SQLite persistence. All application reads and writes are keyed by Discord guild."""
import copy
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ROLES = ("Main AR", "Flex", "Entry SMG", "Support SMG")
PLAYER_SLOTS = ("player1", "player2", "player3", "player4")
SLOTS = (*PLAYER_SLOTS, "coach")
SEEDS = [
    ("Scrims", "🎮", 4, "preferred", 120),
    ("VOD Review", "🎬", 3, "required", 60),
    ("Rotation / Drill Practice", "🔁", 4, "preferred", 60),
    ("S&D Practice", "💣", 4, "not-needed", 60),
    ("Ranked / Team Queue", "🏆", 2, "not-needed", 30),
    ("Tournament / Challengers Cup", "🏅", 4, "required", 120),
]

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS guild (
    gid INTEGER PRIMARY KEY, revision INTEGER NOT NULL, config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS draft (
    gid INTEGER NOT NULL REFERENCES guild, kind TEXT NOT NULL, revision INTEGER NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(gid,kind));
CREATE TABLE IF NOT EXISTS member (
    gid INTEGER NOT NULL REFERENCES guild, uid INTEGER NOT NULL, name TEXT NOT NULL, zone TEXT,
    baseline_rev INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(gid,uid));
CREATE TABLE IF NOT EXISTS roster_history (
    gid INTEGER NOT NULL REFERENCES guild, instant TEXT NOT NULL, assignment TEXT NOT NULL,
    PRIMARY KEY(gid,instant));
CREATE TABLE IF NOT EXISTS activity (
    gid INTEGER NOT NULL REFERENCES guild, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(gid,id));
CREATE TABLE IF NOT EXISTS baseline (
    gid INTEGER NOT NULL, uid INTEGER NOT NULL, id TEXT NOT NULL, day INTEGER NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL, types TEXT NOT NULL, zone TEXT NOT NULL,
    PRIMARY KEY(gid,uid,id), FOREIGN KEY(gid,uid) REFERENCES member);
CREATE TABLE IF NOT EXISTS timeoff (
    gid INTEGER NOT NULL, uid INTEGER NOT NULL, id TEXT NOT NULL, first TEXT NOT NULL, last TEXT NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL, zone TEXT NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY(gid,uid,id), FOREIGN KEY(gid,uid) REFERENCES member);
CREATE TABLE IF NOT EXISTS weekly (
    gid INTEGER NOT NULL, uid INTEGER NOT NULL, week TEXT NOT NULL, status TEXT NOT NULL,
    windows TEXT NOT NULL, PRIMARY KEY(gid,uid,week), FOREIGN KEY(gid,uid) REFERENCES member);
"""

class Changed(ValueError):
    pass

def key():
    return uuid4().hex[:16]

def solo_roster(slots):
    return all(slot in slots for slot in PLAYER_SLOTS) and len({
        slots[slot]["id"] for slot in PLAYER_SLOTS
    }) == 1

def validate_roster(cfg):
    slots = cfg["slots"]
    if set(slots) not in (set(PLAYER_SLOTS), set(SLOTS)):
        raise ValueError("Fill all four player slots. You may leave the coach empty.")
    players = {slots[slot]["id"] for slot in PLAYER_SLOTS}
    if len(players) not in (1, 4):
        raise ValueError("Choose four different players, or use one account for all four in a solo test.")
    if "coach" in slots and slots["coach"]["id"] in players:
        raise ValueError("Choose a different member as coach or select Leave coach empty.")
    if not cfg["managers"]:
        raise ValueError("Choose at least one manager. A player or coach may also manage.")

def default(name):
    return dict(team=name[:50] if len(name)>1 else "Team", short="", primary="#5865F2",
                secondary="", logo="server", footer="", nick="", active=False, slots={}, managers=[],
                admins=[], channel=None, zone="UTC", weekstart=0, step=30,
                reminder_day=None, reminder_min=None, follow="dm", roles=list(ROLES))

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db

    def ensure(self, gid, name):
        with self.db(True) as db:
            created = db.execute("INSERT OR IGNORE INTO guild VALUES(?,0,?)", (gid,json.dumps(default(name)))).rowcount
            if created:
                for name, emoji, players, coach, minutes in SEEDS:
                    data = dict(name=name, emoji=emoji, players=players, coach=coach, minutes=minutes,
                                color="", active=True)
                    db.execute("INSERT INTO activity VALUES(?,?,?)", (gid,key(),json.dumps(data)))
        return bool(created)

    def current(self, gid):
        with self.db() as db:
            row = db.execute("SELECT * FROM guild WHERE gid=?", (gid,)).fetchone()
            return row["revision"], json.loads(row["config"])

    def draft(self, gid, kind):
        rev, config = self.current(gid)
        with self.db() as db:
            row = db.execute("SELECT * FROM draft WHERE gid=? AND kind=?", (gid,kind)).fetchone()
        if row and json.loads(row["data"])["base"] == rev:
            return row["revision"], json.loads(row["data"])
        return (row["revision"] if row else 0), dict(base=rev, stage=0, config=copy.deepcopy(config))

    def checkpoint(self, gid, kind, version, data):
        with self.db(True) as db:
            live = db.execute("SELECT revision FROM guild WHERE gid=?", (gid,)).fetchone()[0]
            row = db.execute("SELECT revision FROM draft WHERE gid=? AND kind=?", (gid,kind)).fetchone()
            if data["base"] != live or (row[0] if row else 0) != version:
                raise Changed("Another editor saved changes. Reopen this command to resume.")
            db.execute("INSERT OR REPLACE INTO draft VALUES(?,?,?,?)", (gid,kind,version+1,json.dumps(data)))
        return version+1

    def activate(self, gid, kind, version, data):
        cfg = data["config"]
        slots = cfg["slots"]
        validate_roster(cfg)
        if not cfg["channel"] or cfg["reminder_min"] is None:
            raise ValueError("Choose a channel and reminder time before activation.")
        cfg = dict(cfg, active=True)
        with self.db(True) as db:
            draft = db.execute("SELECT revision FROM draft WHERE gid=? AND kind=?", (gid,kind)).fetchone()
            if not draft or draft[0] != version:
                raise Changed("The setup draft changed. Reopen the command.")
            old = db.execute("SELECT revision,config FROM guild WHERE gid=?", (gid,)).fetchone()
            if old[0] != data["base"]:
                raise Changed("Settings changed. Reopen the command to use the latest version.")
            for p in slots.values():
                db.execute("""INSERT INTO member(gid,uid,name) VALUES(?,?,?)
                    ON CONFLICT(gid,uid) DO UPDATE SET name=excluded.name""",(gid,p["id"],p["name"]))
            if json.loads(old[1])["slots"] != slots:
                db.execute("INSERT INTO roster_history VALUES(?,?,?)",
                           (gid,datetime.now(timezone.utc).isoformat(),json.dumps(slots)))
            db.execute("UPDATE guild SET revision=revision+1,config=? WHERE gid=?", (json.dumps(cfg),gid))
            db.execute("DELETE FROM draft WHERE gid=? AND kind=?", (gid,kind))
        return cfg

    def load(self, gid):
        with self.db() as db:
            cfg = json.loads(db.execute("SELECT config FROM guild WHERE gid=?", (gid,)).fetchone()[0])
            def rows(table):
                return [dict(r) for r in db.execute(f"SELECT * FROM {table} WHERE gid=? ORDER BY rowid", (gid,))]
            acts = {r["id"]:json.loads(r["data"]) for r in rows("activity")}
            members = {r["uid"]:r for r in rows("member")}
            windows = [dict(r,types=json.loads(r["types"])) for r in rows("baseline")]
            weekly = {(r["uid"],r["week"]):dict(r,windows=json.loads(r["windows"])) for r in rows("weekly")}
            return dict(cfg=cfg, acts=acts, members=members, windows=windows, off=rows("timeoff"), weekly=weekly)

    def save_windows(self, gid, uid, version, zone, windows):
        with self.db(True) as db:
            updated = db.execute("""UPDATE member SET zone=?,baseline_rev=baseline_rev+1
                                    WHERE gid=? AND uid=? AND baseline_rev=?""", (zone,gid,uid,version))
            if not updated.rowcount:
                raise Changed("The baseline changed. Open /baseline to review it again.")
            active = {r[0] for r in db.execute("SELECT id FROM activity WHERE gid=? AND json_extract(data,'$.active')=1",(gid,))}
            old = {r[0]:json.loads(r[1]) for r in db.execute("SELECT id,types FROM baseline WHERE gid=? AND uid=?",(gid,uid))}
            db.execute("DELETE FROM baseline WHERE gid=? AND uid=?", (gid,uid))
            for w in windows:
                if not set(w["types"]) <= active.union(old.get(w["id"],[])):
                    raise ValueError("An activity changed. Reopen /baseline to choose current activities.")
                db.execute("INSERT INTO baseline VALUES(?,?,?,?,?,?,?,?)",
                           (gid,uid,w["id"],w["day"],w["start"],w["end"],json.dumps(w["types"]),zone))

    def save_off(self,gid,uid,entry,previous=None):
        with self.db(True) as db:
            if previous:
                existing=db.execute("SELECT * FROM timeoff WHERE gid=? AND uid=? AND id=?",(gid,uid,previous["id"])).fetchone()
                if not existing or dict(existing)!=previous:
                    raise Changed("Time off changed. Open /timeoff to review the latest dates.")
                db.execute("DELETE FROM timeoff WHERE gid=? AND uid=? AND id=?", (gid,uid,previous["id"]))
            if entry:
                db.execute("INSERT INTO timeoff VALUES(?,?,?,?,?,?,?,?,?)",
                           (gid,uid,*[entry[k] for k in ("id","first","last","start","end","zone","reason")]))

    def activity(self,gid,aid,value,previous):
        with self.db(True) as db:
            row = db.execute("SELECT data FROM activity WHERE gid=? AND id=?", (gid,aid)).fetchone()
            if (json.loads(row[0]) if row else None) != previous:
                raise Changed("Activities changed. Reopen /admin activities.")
            existing = [json.loads(r[0]) for r in db.execute("SELECT data FROM activity WHERE gid=? AND id<>?",(gid,aid))]
            if value:
                if value["active"] and len([a for a in existing if a["active"]])>=8:
                    raise ValueError("Eight activities are already active. Deactivate one first.")
                if any(a["name"].casefold()==value["name"].casefold() for a in existing):
                    raise ValueError("Another activity already uses this name.")
                if not value["active"] and not any(a["active"] for a in existing):
                    raise ValueError("Keep at least one activity active.")
                db.execute("""INSERT INTO activity VALUES(?,?,?) ON CONFLICT(gid,id)
                              DO UPDATE SET data=excluded.data""",(gid,aid,json.dumps(value)))
            else:
                used=db.execute("""SELECT 1 FROM baseline,json_each(baseline.types) t
                                    WHERE gid=? AND t.value=? LIMIT 1""",(gid,aid)).fetchone()
                snapshots=db.execute("SELECT windows FROM weekly WHERE gid=?",(gid,))
                if used or any(aid in w["types"] for r in snapshots for w in json.loads(r[0])):
                    raise ValueError("Saved windows use this activity. Deactivate it to preserve them.")
                if not any(a["active"] for a in existing):
                    raise ValueError("Keep at least one activity active.")
                db.execute("DELETE FROM activity WHERE gid=? AND id=?", (gid,aid))
