"""Headless simulation: a bot plays hero's seat. Validates engine, bots,
analysis and DB. Usage: python -m trainer.sim [hands] [hero_style]"""
import os
import sys
import time
import random
from .game import Game, Seat
from .bots import Bot
from .analysis import review_hand, aggregate
from .db import DB


def run(n_hands=300, hero_style="tag", n_players=8, db_path=None, seed=42):
    rng = random.Random(seed)
    styles = ["tag", "lag", "fish", "maniac", "nit", "tag", "fish"]
    seats = [Seat(0, "Hero", 10000, is_hero=True)]
    for i in range(1, n_players):
        st = styles[(i - 1) % len(styles)]
        seats.append(Seat(i, f"{st.capitalize()}{i}", 10000, bot=Bot(st, rng)))
    hero_bot = Bot(hero_style, rng)
    g = Game(seats, bb=100, rng=rng)
    db = DB(db_path) if db_path else None
    recs = []
    t0 = time.perf_counter()
    for _ in range(n_hands):
        g.new_hand(reset_stacks=10000)
        while not g.over:
            assert g.to_act == 0
            hero = g.seats[0]
            kind, to = hero_bot.decide(g, hero)
            g.record_hero_choice(kind, to)
            g.act(0, kind, to)
        rec = g.record
        # chip conservation
        assert sum(s["won"] for s in rec["seats"]) == sum(s["invested"] for s in rec["seats"]), rec
        assert sum(s.stack for s in g.seats) == 10000 * n_players
        rv = review_hand(rec)
        recs.append((rec, rv))
        if db:
            db.save_hand(rec, rv)
    dt = time.perf_counter() - t0
    stats = aggregate(recs)
    return stats, dt


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    style = sys.argv[2] if len(sys.argv) > 2 else "tag"
    players = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    stats, dt = run(n, style, n_players=players, db_path=os.environ.get("SIM_DB"))
    print(f"{n} hands in {dt:.2f}s ({n/dt:.0f} hands/s) hero={style}")
    for k in ("vpip", "pfr", "three_bet", "fold_to_3bet", "ats", "cbet", "fold_to_cbet", "af", "wtsd", "wsd",
              "wwsf", "bb_per_100", "mistakes_per_100"):
        print(f"  {k:16s} {stats[k]}")
    print("  positions:", {k: (v['hands'], v['vpip'], v['pfr']) for k, v in stats["positions"].items()})
    print("  leaks:")
    for l in stats["leaks"]:
        print("   -", l.get("stat", ""), l.get("value", ""), l["text"])
    print("  top mistakes:", stats["top_mistakes"])
