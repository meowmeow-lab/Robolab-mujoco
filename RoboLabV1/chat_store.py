"""Local session history. Never persist transport tokens, credentials or frame data."""
from contextlib import contextmanager, closing
import json
import sqlite3
import time
import uuid


@contextmanager
def database(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "conversations.sqlite3", timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(
                id TEXT PRIMARY KEY, title TEXT, touched INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS turns(
                id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                goal TEXT NOT NULL, agent INTEGER NOT NULL, task TEXT UNIQUE,
                summary TEXT NOT NULL DEFAULT '[]', verified INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS history_by_session ON turns(session,id);
        """)
        with db:
            yield db


def session(db, sid):
    if not isinstance(sid,str) or not db.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone():
        raise ValueError("会话不存在，请刷新页面")


def manage(folder, body):
    action, sid = body.get("action"), body.get("id")
    with database(folder) as db:
        if action in ("delete", "rename", "open", "sync"):
            session(db, sid)
            if action == "delete":
                experiments=folder/"experiments.sqlite3"
                if experiments.is_file() and not experiments.is_symlink():
                    db.execute("ATTACH DATABASE ? AS xp",(str(experiments),))
                    db.execute("DELETE FROM xp.trials WHERE batch IN (SELECT id FROM xp.batches WHERE sid=?)",(sid,))
                    db.execute("DELETE FROM xp.batches WHERE sid=?",(sid,))
                db.execute("DELETE FROM sessions WHERE id=?", (sid,))
                sid = None
            elif action == "rename":
                title = body.get("title")
                if not isinstance(title,str) or not 1 <= len(title.strip()) <= 60:
                    raise ValueError("会话名称应为 1 到 60 个字符")
                db.execute("UPDATE sessions SET title=? WHERE id=?", (title.strip(),sid))
        elif action in ("new","restore"):
            sid = None
        else:
            raise ValueError("无效的会话操作")
        if not sid and action != "new":
            recent = db.execute("SELECT id FROM sessions ORDER BY touched DESC LIMIT 1").fetchone()
            sid = recent[0] if recent else None
        if not sid:
            sid = uuid.uuid4().hex
            db.execute("INSERT INTO sessions VALUES (?,NULL,?)", (sid,time.time_ns()))
        db.execute("UPDATE sessions SET touched=? WHERE id=?", (time.time_ns(),sid))
        sessions = [dict(row) for row in db.execute(
            "SELECT id,coalesce(title,'新对话') AS title FROM sessions ORDER BY touched DESC")]
        turns = [dict(goal=r["goal"],agent=bool(r["agent"]),task=r["task"],
                      events=json.loads(r["summary"]),verified=bool(r["verified"]))
                 for r in db.execute("SELECT * FROM turns WHERE session=? ORDER BY id",(sid,))]
        return dict(id=sid,sessions=sessions,turns=turns)


def memory(folder, sid):
    with database(folder) as db:
        session(db, sid)
        rows=db.execute("SELECT task FROM turns WHERE session=? AND agent=1 AND verified=1 ORDER BY id DESC LIMIT 4",(sid,))
        return [r[0] for r in rows][::-1]


class Turn:
    def __init__(self, folder, body):
        self.folder=folder
        self.events=[]
        self.sid=body["session"]
        goal=body["task"].strip()
        with database(folder) as db:
            session(db,self.sid)
            title=" ".join(goal.split())[:32]
            db.execute("UPDATE sessions SET title=coalesce(title,?),touched=? WHERE id=?",
                       (title,time.time_ns(),self.sid))
            self.id=db.execute("INSERT INTO turns(session,goal,agent) VALUES(?,?,?)",
                               (self.sid,goal,int(body.get("agent") is True))).lastrowid

    def record(self,event):
        tool=event.get("tool")
        if tool not in ("start","observe","rank","submit","approval","approved","repair","repaired",
                        "reject","fault","verify","finish","memory","dispatch","pick_place"):
            return
        result=event["result"]
        if tool=="start":
            # Retain only the route label and fallback reason for replayed cards.
            result={k:result[k] for k in ("planner_backend","planner_fallback") if k in result}
        self.events.append(dict(tool=tool,result=result,ok=event["ok"],args=event.get("args",{})))
        if tool in ("start","approval","approved","finish"):
            verified=(tool=="finish" and event["ok"] and result.get("exit_code")==0
                      and bool(result.get("verified")) and result["verified"]==result.get("plan")
                      and any(e["tool"]=="approved" and e["result"]==result["verified"] for e in self.events)
                      and any(e["tool"]=="verify" and e["ok"] and e["args"].get("expected")==result["verified"] for e in self.events))
            with database(self.folder) as db:
                db.execute("UPDATE turns SET task=?,summary=?,verified=? WHERE id=? AND session=?",
                           (event["task_id"],json.dumps(self.events,ensure_ascii=False),int(verified),self.id,self.sid))
