# -*- coding: utf-8 -*-
"""Seele · 存储层：只追加、状态机、每日备份。

三条铁律
1. 只追加不删除：状态用 status 表达，永不 DELETE。
2. 状态转移白名单：非法转移直接抛错，不带着脏状态继续跑。
3. 每天备份：DB 文件按天复制，保留 N 份。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time

SCHEMA = """
pragma journal_mode=WAL;
pragma synchronous=NORMAL;

create table if not exists drives(
  scope text primary key,
  curiosity real not null default 0.30,
  social real not null default 0.20,
  expression real not null default 0.25,
  play real not null default 0.30,
  achievement real not null default 0.15,
  sleepy real not null default 0.10,
  energy real not null default 80.0,
  mood real not null default 80.0,
  updated_at real not null default 0,
  last_tick_at real not null default 0,
  last_talk_at real not null default 0
);

create table if not exists thoughts(
  id integer primary key autoincrement,
  scope text not null,
  created_at real not null,
  depth text not null default 'shallow',
  drive text not null default '',
  thought text not null default '',
  surface text not null default '',
  inner text not null default '',
  next_step text not null default '',
  seed_a text not null default '',
  seed_b text not null default '',
  collide_from text not null default '',
  self_critique text not null default '',
  value real not null default 0.5,
  freshness real not null default 0.6,
  score real not null default 0,
  status text not null default 'candidate',
  attempts integer not null default 0,
  delivered_at real not null default 0,
  outcome text not null default ''
);
create index if not exists idx_thoughts on thoughts(scope, status, created_at desc);

create table if not exists outcomes(
  id integer primary key autoincrement,
  scope text not null,
  created_at real not null,
  thought_id integer not null default 0,
  engaged integer not null default 0,
  ignored integer not null default 0,
  delay_sec real not null default 0,
  reply_len integer not null default 0
);

create table if not exists send_log(
  id integer primary key autoincrement,
  created_at real not null,
  scope text not null,
  thought_id integer not null default 0,
  surface text not null default '',
  ok integer not null default 0,
  err text not null default ''
);

create table if not exists learn(
  key text primary key,
  value real not null default 0,
  updated_at real not null default 0
);
"""

TRANSITIONS = {
    "candidate": {"hold", "queued", "dropped"},
    "hold": {"queued", "dropped"},
    "queued": {"sent", "hold", "dropped"},
    "sent": {"done"},
    "done": set(),
    "dropped": set(),
}


class StateError(RuntimeError):
    """非法状态转移。宁可报错也不许带脏状态继续。"""


class Store:
    def __init__(self, path: str, backup_keep: int = 14):
        self.path = path
        self.backup_keep = backup_keep
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        con = self._c()
        con.executescript(SCHEMA)
        con.commit()
        con.close()

    def _c(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    # ---------------- 备份
    def backup(self) -> str:
        try:
            day = time.strftime("%Y%m%d")
            dst = self.path + "." + day + ".bak"
            if os.path.exists(dst):
                return dst
            shutil.copy2(self.path, dst)
            d = os.path.dirname(self.path)
            base = os.path.basename(self.path)
            baks = sorted(f for f in os.listdir(d)
                          if f.startswith(base + ".") and f.endswith(".bak"))
            for old in baks[: max(0, len(baks) - self.backup_keep)]:
                try:
                    os.remove(os.path.join(d, old))
                except OSError:
                    pass
            return dst
        except Exception:  # noqa: BLE001
            return ""

    # ---------------- 驱动
    def drives(self, scope: str) -> dict:
        con = self._c()
        try:
            row = con.execute("select * from drives where scope=?", (scope,)).fetchone()
            if row is None:
                con.execute("insert into drives(scope,updated_at) values(?,?)",
                            (scope, time.time()))
                con.commit()
                row = con.execute("select * from drives where scope=?", (scope,)).fetchone()
            return dict(row)
        finally:
            con.close()

    def save_drives(self, scope: str, values: dict) -> None:
        cols = ("curiosity", "social", "expression", "play", "achievement",
                "sleepy", "energy", "mood")
        sets = ", ".join(c + "=?" for c in cols if c in values)
        if not sets:
            return
        args = [float(values[c]) for c in cols if c in values]
        con = self._c()
        try:
            con.execute("update drives set " + sets + ", updated_at=? where scope=?",
                        args + [time.time(), scope])
            con.commit()
        finally:
            con.close()

    def touch(self, scope: str, field: str = "last_tick_at") -> None:
        if field not in ("last_tick_at", "last_talk_at"):
            return
        con = self._c()
        try:
            con.execute("update drives set " + field + "=? where scope=?",
                        (time.time(), scope))
            con.commit()
        finally:
            con.close()

    # ---------------- 念头
    def add_thought(self, scope: str, d: dict) -> int:
        con = self._c()
        try:
            cur = con.execute(
                "insert into thoughts(scope,created_at,depth,drive,thought,surface,inner,"
                "next_step,seed_a,seed_b,collide_from,self_critique,value,freshness,"
                "score,status) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scope, time.time(), d.get("depth", "shallow"), d.get("drive", ""),
                    d.get("thought", ""), d.get("surface", ""), d.get("inner", ""),
                    d.get("next_step", ""), d.get("seed_a", ""), d.get("seed_b", ""),
                    d.get("collide_from", ""), d.get("self_critique", ""),
                    float(d.get("value", 0.55)), float(d.get("freshness", 0.6)),
                    float(d.get("score", 0)), d.get("status", "candidate"),
                ),
            )
            con.commit()
            return int(cur.lastrowid)
        finally:
            con.close()

    def get_thought(self, tid: int):
        con = self._c()
        try:
            row = con.execute("select * from thoughts where id=?", (tid,)).fetchone()
            return dict(row) if row else None
        finally:
            con.close()

    def set_status(self, tid: int, new: str, outcome: str = "") -> None:
        con = self._c()
        try:
            row = con.execute("select status from thoughts where id=?", (tid,)).fetchone()
            if row is None:
                raise StateError("念头 " + str(tid) + " 不存在")
            old = row["status"]
            if new == old:
                return
            if new not in TRANSITIONS.get(old, set()):
                raise StateError("非法状态转移 " + old + " -> " + new)
            sets, args = "status=?", [new]
            if outcome:
                sets += ", outcome=?"
                args.append(outcome)
            if new == "sent":
                sets += ", delivered_at=?"
                args.append(time.time())
            args.append(tid)
            con.execute("update thoughts set " + sets + " where id=?", args)
            con.commit()
        finally:
            con.close()

    def set_score(self, tid: int, score: float) -> None:
        con = self._c()
        try:
            con.execute("update thoughts set score=? where id=?", (float(score), tid))
            con.commit()
        finally:
            con.close()

    def recent(self, scope: str, limit: int = 10, status: str = "") -> list:
        con = self._c()
        try:
            if status:
                rows = con.execute(
                    "select * from thoughts where scope=? and status=? order by id desc limit ?",
                    (scope, status, limit)).fetchall()
            else:
                rows = con.execute(
                    "select * from thoughts where scope=? order by id desc limit ?",
                    (scope, limit)).fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()

    def count_today(self, scope: str, kind: str) -> int:
        start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        con = self._c()
        try:
            if kind in ("shallow", "deep"):
                row = con.execute(
                    "select count(*) c from thoughts where scope=? and depth=? and created_at>=?",
                    (scope, kind, start)).fetchone()
            else:
                row = con.execute(
                    "select count(*) c from thoughts where scope=? and delivered_at>=?",
                    (scope, start)).fetchone()
            return int(row["c"])
        finally:
            con.close()

    def last_sent_at(self, scope: str) -> float:
        con = self._c()
        try:
            row = con.execute(
                "select max(delivered_at) m from thoughts where scope=? and delivered_at>0",
                (scope,)).fetchone()
            return float(row["m"] or 0)
        finally:
            con.close()

    def recent_surfaces(self, scope: str, days: int = 30) -> list:
        con = self._c()
        try:
            rows = con.execute(
                "select surface from thoughts where scope=? and created_at>=? "
                "and surface<>'' order by id desc limit 300",
                (scope, time.time() - days * 86400)).fetchall()
            return [r["surface"] for r in rows]
        finally:
            con.close()

    def unanswered_streak(self, scope: str) -> int:
        con = self._c()
        try:
            rows = con.execute(
                "select id from thoughts where scope=? and delivered_at>0 "
                "order by delivered_at desc limit 6", (scope,)).fetchall()
            streak = 0
            for r in rows:
                hit = con.execute(
                    "select count(*) c from outcomes where thought_id=? and (engaged=1 or ignored=1)",
                    (r["id"],)).fetchone()["c"]
                if hit:
                    break
                streak += 1
            return streak
        finally:
            con.close()

    def last_sent_thought(self, scope: str):
        con = self._c()
        try:
            row = con.execute(
                "select * from thoughts where scope=? and delivered_at>0 "
                "and status in ('sent','done') order by delivered_at desc limit 1",
                (scope,)).fetchone()
            return dict(row) if row else None
        finally:
            con.close()

    def add_outcome(self, scope: str, tid: int, engaged: bool, ignored: bool,
                    delay: float = 0.0, reply_len: int = 0) -> None:
        con = self._c()
        try:
            con.execute(
                "insert into outcomes(scope,created_at,thought_id,engaged,ignored,"
                "delay_sec,reply_len) values(?,?,?,?,?,?,?)",
                (scope, time.time(), tid, 1 if engaged else 0,
                 1 if ignored else 0, float(delay), int(reply_len)))
            con.commit()
        finally:
            con.close()

    def has_outcome(self, tid: int) -> bool:
        con = self._c()
        try:
            row = con.execute(
                "select count(*) c from outcomes where thought_id=?", (tid,)).fetchone()
            return bool(row["c"])
        finally:
            con.close()

    def log_send(self, scope: str, tid: int, surface: str, ok: bool, err: str = "") -> None:
        con = self._c()
        try:
            con.execute(
                "insert into send_log(created_at,scope,thought_id,surface,ok,err) "
                "values(?,?,?,?,?,?)",
                (time.time(), scope, tid, surface, 1 if ok else 0, err[:300]))
            con.commit()
        finally:
            con.close()

    # ---------------- 学习参数
    def learn_get(self, key: str, default: float = 0.0) -> float:
        con = self._c()
        try:
            row = con.execute("select value from learn where key=?", (key,)).fetchone()
            return float(row["value"]) if row else default
        finally:
            con.close()

    def learn_set(self, key: str, value: float) -> None:
        con = self._c()
        try:
            con.execute(
                "insert into learn(key,value,updated_at) values(?,?,?) "
                "on conflict(key) do update set value=excluded.value, "
                "updated_at=excluded.updated_at",
                (key, float(value), time.time()))
            con.commit()
        finally:
            con.close()

    def decay_stale(self, scope: str, max_age_days: float = 3.0) -> int:
        cutoff = time.time() - max_age_days * 86400
        n = 0
        for st in ("candidate", "hold"):
            for t in self.recent(scope, limit=40, status=st):
                if t["created_at"] < cutoff:
                    try:
                        self.set_status(t["id"], "dropped", outcome="过期")
                        n += 1
                    except Exception:  # noqa: BLE001
                        pass
        return n
