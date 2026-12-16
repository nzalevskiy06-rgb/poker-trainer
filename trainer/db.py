"""SQLite storage. Schema inspired by PyPoker (hand / seat / action) plus a
raw JSON blob so nothing is lost, plus the per-hand review JSON."""
import json
import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS hands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, n_players INT, bb INT, button INT,
  board TEXT, showdown INT, street_reached TEXT,
  hero_position TEXT, hero_cards TEXT, hero_class TEXT,
  hero_net INT, hero_won INT,
  raw TEXT, review TEXT
);
CREATE TABLE IF NOT EXISTS seats (
  hand_id INT, idx INT, name TEXT, is_hero INT, position TEXT, bot TEXT,
  cards TEXT, start_stack INT, invested INT, won INT, net INT, folded INT, hand_name TEXT
);
CREATE TABLE IF NOT EXISTS actions (
  hand_id INT, n INT, street TEXT, seat INT, type TEXT, amount INT, to_amt INT, pot_after INT, forced INT
);
CREATE INDEX IF NOT EXISTS idx_seats_hand ON seats(hand_id);
CREATE INDEX IF NOT EXISTS idx_actions_hand ON actions(hand_id);
"""


class DB:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.conn:
            self.conn.executescript(SCHEMA)

    def save_hand(self, rec, review):
        from .cards import card_str, hand_class
        hero = next(s for s in rec["seats"] if s["is_hero"])
        with self.lock, self.conn:
            cur = self.conn.execute(
                "INSERT INTO hands (ts,n_players,bb,button,board,showdown,street_reached,hero_position,"
                "hero_cards,hero_class,hero_net,hero_won,raw,review) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rec["ts"], rec["n_players"], rec["bb"], rec["button"],
                 " ".join(card_str(c) for c in rec["board"]), int(rec["showdown"]), rec["street_reached"],
                 hero["position"], " ".join(card_str(c) for c in hero["cards"]), hand_class(*hero["cards"]),
                 hero["net"], hero["won"], json.dumps(rec), json.dumps(review)))
            hid = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO seats VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(hid, s["idx"], s["name"], int(s["is_hero"]), s["position"], s["bot"],
                  " ".join(card_str(c) for c in s["cards"]), s["start_stack"], s["invested"], s["won"],
                  s["net"], int(s["folded"]), s["hand_name"]) for s in rec["seats"]])
            self.conn.executemany(
                "INSERT INTO actions VALUES (?,?,?,?,?,?,?,?,?)",
                [(hid, a["n"], a["street"], a["seat"], a["type"], a["amount"], a["to"], a["pot_after"],
                  int(a["forced"])) for a in rec["actions"]])
        return hid

    def list_hands(self, limit=100, offset=0):
        with self.lock:
            rows = self.conn.execute(
                "SELECT id,ts,n_players,hero_position,hero_cards,hero_class,hero_net,bb,showdown,"
                "street_reached,board,review FROM hands ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            rv = json.loads(d.pop("review") or "{}")
            d["mistakes"] = rv.get("n_mistakes", 0)
            d["summary"] = rv.get("summary", "")
            d["net_bb"] = round(d["hero_net"] / d["bb"], 2)
            out.append(d)
        return out

    def get_hand(self, hid):
        with self.lock:
            r = self.conn.execute("SELECT raw, review FROM hands WHERE id=?", (hid,)).fetchone()
        if not r:
            return None
        return {"id": hid, "raw": json.loads(r["raw"]), "review": json.loads(r["review"] or "{}")}

    def update_review(self, hid, review):
        with self.lock, self.conn:
            self.conn.execute("UPDATE hands SET review=? WHERE id=?", (json.dumps(review), hid))

    def all_raw(self):
        with self.lock:
            rows = self.conn.execute("SELECT id, raw, review FROM hands ORDER BY id").fetchall()
        return [(r["id"], json.loads(r["raw"]), json.loads(r["review"] or "{}")) for r in rows]

    def merge_from(self, path):
        """Add the hands from another trainer database that this one lacks (matched by deal time).
        Returns how many were added."""
        other = sqlite3.connect(path)
        other.row_factory = sqlite3.Row
        try:
            rows = other.execute("SELECT ts, raw, review FROM hands ORDER BY id").fetchall()
        finally:
            other.close()
        with self.lock:
            have = {round(r[0], 3) for r in self.conn.execute("SELECT ts FROM hands")}
        added = 0
        for r in rows:
            key = round(r["ts"], 3)
            if key in have:
                continue
            self.save_hand(json.loads(r["raw"]), json.loads(r["review"] or "{}"))
            have.add(key)
            added += 1
        return added

    def count(self):
        with self.lock:
            return self.conn.execute("SELECT COUNT(*) FROM hands").fetchone()[0]

    def clear(self):
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM actions")
            self.conn.execute("DELETE FROM seats")
            self.conn.execute("DELETE FROM hands")
