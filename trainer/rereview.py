"""Re-grade every stored hand with the current analysis code (adds math
explanations to hands saved before they existed, applies chart changes).

    python3 -m trainer.rereview [--db hands.sqlite]
"""
import argparse
import os
import time
from .analysis import review_hand
from .db import DB


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.dirname(__file__)), "hands.sqlite"))
    a = ap.parse_args()
    db = DB(a.db)
    t = time.time()
    n = 0
    for hid, rec, _old in db.all_raw():
        db.update_review(hid, review_hand(rec))
        n += 1
    print(f"re-reviewed {n} hands in {time.time() - t:.1f}s")


if __name__ == "__main__":
    main()
