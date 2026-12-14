"""Cards, deck, fast 7-card evaluator and Monte Carlo equity.

Card = int 0..51, rank = card >> 2 (0=2 .. 12=A), suit = card & 3 (c d h s).

Evaluator design borrowed from Cactus Kev / treys (bit tricks + lookup
tables) but evaluates 7 cards directly instead of 21 five-card subsets.
Hand value: category << 20 | tiebreak. Higher is better.
"""
import random
from itertools import combinations

RANKS = "23456789TJQKA"
SUITS = "cdhs"
SUIT_SYMBOL = {"c": "♣", "d": "♦", "h": "♥", "s": "♠"}

CAT_NAMES = [
    "High Card", "Pair", "Two Pair", "Three of a Kind", "Straight",
    "Flush", "Full House", "Four of a Kind", "Straight Flush",
]


def card(s):
    """'As' -> int"""
    return RANKS.index(s[0]) * 4 + SUITS.index(s[1])


def card_str(c):
    return RANKS[c >> 2] + SUITS[c & 3]


def cards_str(cs):
    return " ".join(card_str(c) for c in cs)


def pretty(c):
    return RANKS[c >> 2] + SUIT_SYMBOL[SUITS[c & 3]]


def hand_class(c1, c2):
    """169-class label: 'AKs', 'T9o', '77'."""
    r1, r2 = c1 >> 2, c2 >> 2
    if r1 < r2:
        r1, r2 = r2, r1
    if r1 == r2:
        return RANKS[r1] * 2
    return RANKS[r1] + RANKS[r2] + ("s" if (c1 & 3) == (c2 & 3) else "o")


# ---------------------------------------------------------------- lookups
_BITCOUNT = [bin(m).count("1") for m in range(8192)]
_TOPS = []  # mask -> list of ranks descending
_STRAIGHT = []  # mask -> high rank of best straight, or -1
_TOP5CODE = []  # mask -> base-13 code of top 5 ranks


def _build():
    for m in range(8192):
        ranks = [r for r in range(12, -1, -1) if m >> r & 1]
        _TOPS.append(ranks)
        best = -1
        if (m & 0b1111) == 0b1111 and m >> 12 & 1:
            best = 3  # wheel A2345, five high
        for hi in range(4, 13):
            need = 0b11111 << (hi - 4)
            if m & need == need:
                best = hi
        _STRAIGHT.append(best)
        code = 0
        for r in ranks[:5]:
            code = code * 13 + r
        _TOP5CODE.append(code)


_build()


def eval7(cards):
    """Evaluate 5, 6 or 7 cards. Higher = better."""
    counts = [0] * 13
    sb = [0, 0, 0, 0]
    allb = 0
    for c in cards:
        r = c >> 2
        counts[r] += 1
        sb[c & 3] |= 1 << r
        allb |= 1 << r
    for m in sb:
        if _BITCOUNT[m] >= 5:
            st = _STRAIGHT[m]
            if st >= 0:
                return (8 << 20) + st
            return (5 << 20) + _TOP5CODE[m]
    quads = -1
    trips = []
    pairs = []
    for r in range(12, -1, -1):
        c = counts[r]
        if c == 4:
            quads = r
        elif c == 3:
            trips.append(r)
        elif c == 2:
            pairs.append(r)
    if quads >= 0:
        k = _TOPS[allb & ~(1 << quads)][0]
        return (7 << 20) + quads * 13 + k
    if trips and (len(trips) > 1 or pairs):
        t = trips[0]
        p = max(trips[1] if len(trips) > 1 else -1, pairs[0] if pairs else -1)
        return (6 << 20) + t * 13 + p
    st = _STRAIGHT[allb]
    if st >= 0:
        return (4 << 20) + st
    if trips:
        t = trips[0]
        ks = _TOPS[allb & ~(1 << t)]
        return (3 << 20) + t * 169 + ks[0] * 13 + ks[1]
    if len(pairs) >= 2:
        p1, p2 = pairs[0], pairs[1]
        k = _TOPS[allb & ~(1 << p1) & ~(1 << p2)][0]
        return (2 << 20) + p1 * 169 + p2 * 13 + k
    if pairs:
        p = pairs[0]
        ks = _TOPS[allb & ~(1 << p)]
        return (1 << 20) + p * 2197 + ks[0] * 169 + ks[1] * 13 + ks[2]
    return _TOP5CODE[allb]


def category(value):
    return value >> 20


def describe(value):
    return CAT_NAMES[value >> 20]


# ------------------------------------------------------------------ deck
def new_deck(rng=random):
    d = list(range(52))
    rng.shuffle(d)
    return d


# --------------------------------------------------------------- equity
def equity(hero, villains, board, n=400, rng=random):
    """Hero equity vs list of known villain hands. Runs out the board n times
    (or exhaustively if few cards missing). Returns float 0..1."""
    known = set(hero) | set(board)
    for v in villains:
        known.update(v)
    rem = [c for c in range(52) if c not in known]
    need = 5 - len(board)
    hero = list(hero)
    vill = [list(v) for v in villains]
    total = 0.0
    if need == 0:
        return _settle(hero, vill, board)
    # exhaustive when cheap (river: 44-46 combos, turn: ~1000)
    if need == 1 or (need == 2 and len(rem) <= 48):
        cnt = 0
        for extra in combinations(rem, need):
            total += _settle(hero, vill, board + list(extra))
            cnt += 1
        return total / cnt
    for _ in range(n):
        extra = rng.sample(rem, need)
        total += _settle(hero, vill, board + extra)
    return total / n


def _settle(hero, vill, full_board):
    hv = eval7(hero + full_board)
    best = hv
    ties = 1
    for v in vill:
        vv = eval7(v + full_board)
        if vv > best:
            return 0.0
        if vv == best:
            ties += 1
    return 1.0 / ties


def equity_vs_random(hero, board, n_opp=1, n=300, rng=random):
    """Hero equity vs n_opp random hands."""
    known = set(hero) | set(board)
    rem = [c for c in range(52) if c not in known]
    need = 5 - len(board)
    hero = list(hero)
    total = 0.0
    for _ in range(n):
        draw = rng.sample(rem, need + 2 * n_opp)
        full = board + draw[:need]
        hv = eval7(hero + full)
        ties = 1
        lost = False
        for i in range(n_opp):
            vv = eval7(draw[need + 2 * i: need + 2 * i + 2] + full)
            if vv > hv:
                lost = True
                break
            if vv == hv:
                ties += 1
        if not lost:
            total += 1.0 / ties
    return total / n
