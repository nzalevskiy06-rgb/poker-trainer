"""Preflop range notation parser + reference charts (6-max, 100bb, GTO-ish
simplifications). Used by the TAG bot and by hero grading.

Range string grammar (PokerStove style):
  "22+"        pairs 22 and up          "77-99"   pair span
  "A2s+"       A2s..AKs                 "K9s+"    K9s..KQs
  "A5s-A2s"    span, same high card     "ATo+"    offsuit
  "T9s"        single class             "AKo"
Classes are 169 labels like 'AKs', 'T9o', '77'.
"""
from .cards import RANKS

ALL_CLASSES = []
for _i in range(12, -1, -1):
    for _j in range(_i, -1, -1):
        if _i == _j:
            ALL_CLASSES.append(RANKS[_i] * 2)
        else:
            ALL_CLASSES.append(RANKS[_i] + RANKS[_j] + "s")
            ALL_CLASSES.append(RANKS[_i] + RANKS[_j] + "o")

_COMBOS = {}
for _c in ALL_CLASSES:
    _COMBOS[_c] = 6 if len(_c) == 2 else (4 if _c[2] == "s" else 12)


def _ri(ch):
    return RANKS.index(ch)


class Range(frozenset):
    """Set of 169-class labels that remembers its notation (for explanations)."""
    text = ""

    def pct(self):
        return range_percent(self)


def parse_range(s):
    """Return Range (frozenset of 169-class labels) with .text = notation."""
    out = set()
    for tok in s.replace(" ", "").split(","):
        if not tok:
            continue
        plus = tok.endswith("+")
        if plus:
            tok = tok[:-1]
        if "-" in tok:
            a, b = tok.split("-")
            if len(a) == 2:  # pair span
                lo, hi = sorted([_ri(a[0]), _ri(b[0])])
                for r in range(lo, hi + 1):
                    out.add(RANKS[r] * 2)
            else:
                hi = _ri(a[0])
                lo2, hi2 = sorted([_ri(a[1]), _ri(b[1])])
                for r in range(lo2, hi2 + 1):
                    out.add(RANKS[hi] + RANKS[r] + a[2])
            continue
        if len(tok) == 2:  # pair
            r = _ri(tok[0])
            if plus:
                for x in range(r, 13):
                    out.add(RANKS[x] * 2)
            else:
                out.add(tok)
            continue
        hi, lo, suf = _ri(tok[0]), _ri(tok[1]), tok[2]
        if plus:
            for x in range(lo, hi):
                out.add(RANKS[hi] + RANKS[x] + suf)
        else:
            out.add(tok)
    r = Range(out)
    r.text = s.strip()
    return r


EMPTY = parse_range("")


def range_percent(classes):
    return 100.0 * sum(_COMBOS[c] for c in classes) / 1326.0


# ------------------------------------------------------------- charts
# Raise-first-in (folded to you). Approximate 6-max 100bb GTO.
RFI = {
    # 8-max: UTG and UTG+1 are true early positions; MP ~ 6-max UTG
    "UTG": parse_range("22+, A5s+, KTs+, QTs+, JTs, T9s, 98s, 87s, AJo+, KQo"),
    "UTG+1": parse_range("22+, A2s+, KTs+, QTs+, JTs, T9s, 98s, 87s, 76s, ATo+, KJo+"),
    "MP": parse_range("22+, A2s+, K9s+, Q9s+, J9s+, T9s, 98s, 87s, 76s, ATo+, KJo+"),
    "HJ": parse_range("22+, A2s+, K7s+, Q9s+, J9s+, T9s, 98s, 87s, 76s, 65s, 54s, ATo+, KTo+, QTo+, JTo"),
    "CO": parse_range("22+, A2s+, K5s+, Q8s+, J8s+, T8s+, 97s+, 86s+, 75s+, 65s, 54s, A8o+, KTo+, QTo+, JTo"),
    "BTN": parse_range("22+, A2s+, K2s+, Q4s+, J6s+, T6s+, 96s+, 85s+, 75s+, 64s+, 54s, A2o+, K8o+, Q9o+, J9o+, T9o"),
    "SB": parse_range("22+, A2s+, K2s+, Q6s+, J7s+, T7s+, 97s+, 86s+, 75s+, 65s, 54s, A4o+, K9o+, Q9o+, J9o+, T9o"),
}
RFI["BB"] = EMPTY  # BB never 'opens'; if everyone folds it's a walk

# Facing a single open raise. Key = hero position bucket.
# 3bet = value + bluffs, CALL = flat. Others fold.
VS_OPEN = {
    # In position vs early opener (HJ/CO/BTN vs UTG/HJ)
    "IP": {
        "3bet": parse_range("JJ+, AQs+, AKo, A5s, A4s"),
        "call": parse_range("22-TT, A9s-AJs, KTs+, QTs+, JTs, T9s, 98s, 87s, 76s, AQo, KQo"),
    },
    # BTN vs CO (wider)
    "BTN_vs_LATE": {
        "3bet": parse_range("TT+, AQs+, AQo+, A5s-A2s, KJs, QJs"),
        "call": parse_range("22-99, A6s-AJs, K9s+, Q9s+, J9s+, T8s+, 97s+, 86s+, 75s+, 65s, ATo+, KJo+, QJo"),
    },
    # SB facing a raise: 3bet-or-fold heavy
    "SB": {
        "3bet": parse_range("99+, ATs+, KQs, AJo+, KQo, A5s-A2s, K9s, QTs, JTs, 76s, 65s"),
        "call": parse_range("55-88, A9s, KJs, KTs, QJs, T9s, 98s"),
    },
    # BB facing a raise: defend wide
    "BB": {
        "3bet": parse_range("QQ+, AKs, AKo, A5s-A2s, K9s, Q9s, J9s, T9s, 98s, 87s"),
        "call": parse_range("22-JJ, A2s-AQs, K2s+, Q5s+, J7s+, T7s+, 96s+, 86s+, 75s+, 64s+, 54s, A7o+, K9o+, Q9o+, J9o+, T9o, 98o"),
    },
}

# Hero opened, faces a 3bet.
VS_3BET = {
    "4bet": parse_range("KK+, AKs, A5s, A4s"),
    "call": parse_range("TT-QQ, AQs+, AKo, KQs, JTs, T9s, 99, 88, QJs"),
}

# Facing a 4bet (hero 3bet, got 4bet)
VS_4BET = {
    "5bet": parse_range("KK+, AKs"),
    "call": parse_range("QQ, AKo, JJ"),
}

EARLY = {"UTG", "UTG+1", "MP", "HJ"}
LATE = {"CO", "BTN"}


def vs_open_bucket(hero_pos, opener_pos):
    if hero_pos == "BB":
        return "BB"
    if hero_pos == "SB":
        return "SB"
    if hero_pos == "BTN" and opener_pos in LATE:
        return "BTN_vs_LATE"
    return "IP"


TIGHTER = {"BTN": "CO", "CO": "HJ", "HJ": "MP", "MP": "UTG+1", "UTG+1": "UTG", "SB": "CO"}


def classify_preflop(actions, hero_idx, pos_of_seat):
    """From preflop actions so far: (situation, opener_pos, n_limpers).
    situation: 'rfi' | 'limped' | 'vs_open' | 'vs_3bet' | 'vs_4bet+'"""
    pre = [a for a in actions if a["street"] == "preflop" and not a["forced"]]
    raises = [a for a in pre if a["type"] == "raise"]
    if not raises:
        limpers = [a for a in pre if a["type"] == "call"]
        return ("limped" if limpers else "rfi"), None, len(limpers)
    opener_pos = pos_of_seat(raises[0]["seat"])
    if len(raises) == 1:
        return "vs_open", opener_pos, 0
    if len(raises) == 2:
        return "vs_3bet", opener_pos, 0
    return "vs_4bet+", opener_pos, 0


def situation_ranges(hero_pos, situation, opener_pos=None, n_limpers=0):
    """(raise_set, call_set, default_action, label)"""
    if situation in ("rfi", "limped"):
        if hero_pos == "BB":
            return (RFI["CO"], EMPTY, "check", "BB iso-raise vs limpers") if situation == "limped" else (EMPTY, EMPTY, "check", "BB")
        rng = RFI.get(hero_pos, EMPTY)
        if situation == "limped":
            rng = RFI.get(TIGHTER.get(hero_pos, hero_pos), rng)
            return rng, EMPTY, "fold", f"{hero_pos} iso-raise vs limpers"
        return rng, EMPTY, "fold", f"{hero_pos} open range"
    if situation == "vs_open":
        b = vs_open_bucket(hero_pos, opener_pos or "UTG")
        return VS_OPEN[b]["3bet"], VS_OPEN[b]["call"], "fold", f"vs open ({b})"
    if situation == "vs_3bet":
        return VS_3BET["4bet"], VS_3BET["call"], "fold", "vs 3bet"
    return VS_4BET["5bet"], VS_4BET["call"], "fold", "vs 4bet+"


def recommend(hand, hero_pos, situation, opener_pos=None, n_limpers=0):
    """Return (recommended_action, label), action in raise|call|fold|check."""
    r, c, default, label = situation_ranges(hero_pos, situation, opener_pos, n_limpers)
    if hand in r:
        return "raise", label
    if hand in c:
        return "call", label
    return default, label


if __name__ == "__main__":
    for p, r in RFI.items():
        print(p, f"{range_percent(r):.1f}%", len(r))
    for k, v in VS_OPEN.items():
        print("vs open", k, "3bet", f"{range_percent(v['3bet']):.1f}%", "call", f"{range_percent(v['call']):.1f}%")
