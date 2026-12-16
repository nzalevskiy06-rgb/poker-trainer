"""Hand review (per decision) and aggregate hero statistics / leak finder."""
import random
from collections import Counter, defaultdict
from math import comb
from . import ranges
from .bots import HAND_RANK
from .cards import equity, equity_vs_random, hand_class, card_str, describe, eval7, pretty

_rng = random.Random(12345)
_PF_EQ = {}  # 169-class -> preflop equity vs one random hand (cached)


def _pf_equity(cards):
    cls = hand_class(*cards)
    if cls not in _PF_EQ:
        _PF_EQ[cls] = equity_vs_random(list(cards), [], 1, n=600, rng=random.Random(hash(cls) & 0xFFFF))
    return _PF_EQ[cls]


def _p(x):
    return f"{100 * x:.0f}%" if abs(100 * x - round(100 * x)) < 0.05 or x * 100 >= 10 else f"{100 * x:.1f}%"


def _pb(c, bb):
    return f"{c / bb:.1f}"


def _cards(cs):
    return " ".join(pretty(c) for c in cs)


def _bb(chips, bb):
    return round(chips / bb, 2)


def _preflop_situation(rec, d, hero):
    seats = {s["idx"]: s["position"] for s in rec["seats"]}
    return ranges.classify_preflop(rec["actions"][: d["n_action"]], hero["idx"], lambda i: seats[i])


def review_hand(rec):
    hero = next(s for s in rec["seats"] if s["is_hero"])
    bb = rec["bb"]
    hand = hand_class(*hero["cards"])
    decisions = []
    majors = minors = 0
    tags = []
    for d in rec["hero_decisions"]:
        if d["chosen"] is None:
            continue
        chosen = d["chosen"]
        pot = d["pot"]
        tc = d["to_call"]
        out = {
            "street": d["street"], "board": " ".join(card_str(c) for c in d["board"]),
            "pot_bb": _bb(pot, bb), "to_call_bb": _bb(tc, bb), "chosen": chosen,
            "to_bb": _bb(d["to"], bb) if d.get("to") else None, "n_in_hand": d["n_in_hand"],
        }
        pot_odds = tc / (pot + tc) if tc > 0 else None
        out["pot_odds"] = round(pot_odds, 3) if pot_odds is not None else None
        if d["street"] == "preflop":
            sit, opener_pos, n_limp = _preflop_situation(rec, d, hero)
            rec_act, label = ranges.recommend(hand, hero["position"], sit, opener_pos, n_limp)
            out.update({"situation": sit, "recommended": rec_act, "chart": label})
            verdict, text = _grade_preflop(chosen, rec_act, sit, d, bb)
            out["math"] = _math_preflop(d, hero, hand, sit, opener_pos, n_limp, rec_act, label, bb)
            if chosen == "raise" and d.get("to") and verdict == "ok":
                size_bb = d["to"] / bb
                if sit in ("rfi", "limped") and (size_bb < 2.0 or size_bb > 4.5 + n_limp):
                    verdict, text = "minor", f"open size {size_bb:.1f}bb unusual (2-3bb standard)"
                elif sit == "vs_open" and d["current_bet"] and not (2.2 <= d["to"] / d["current_bet"] <= 4.5):
                    verdict, text = "minor", f"3bet size {d['to']/d['current_bet']:.1f}x open (3-4x standard)"
        else:
            vill = [v["cards"] for v in d["villains"]]
            eq_known = equity(hero["cards"], vill, d["board"], n=400, rng=_rng)
            eq_rand = equity_vs_random(hero["cards"], d["board"], n_opp=min(len(vill), 2), n=300, rng=_rng)
            made = describe(eval7(hero["cards"] + d["board"]))
            out.update({"eq_known": round(eq_known, 3), "eq_random": round(eq_rand, 3), "made": made})
            verdict, text = _grade_postflop(chosen, d, eq_known, eq_rand, pot_odds, bb)
            out["math"] = _math_postflop(d, hero, eq_known, eq_rand, pot_odds, bb)
        out["verdict"] = verdict
        out["text"] = text
        if verdict == "major":
            majors += 1
            tags.append(text.split(":")[0])
        elif verdict == "minor":
            minors += 1
        decisions.append(out)
    summary = "clean hand" if majors == 0 else f"{majors} mistake{'s' if majors > 1 else ''}: " + "; ".join(tags)
    return {
        "hand": hand, "position": hero["position"], "net_bb": _bb(hero["net"], bb),
        "decisions": decisions, "n_mistakes": majors, "n_minor": minors, "summary": summary,
        "tags": tags,
    }


# ------------------------------------------------------------ math explain
def _range_line(name, r):
    if not r:
        return None
    return f"{name} ({r.pct():.1f}% of hands): {r.text}"


def _math_preflop(d, hero, hand, sit, opener_pos, n_limp, rec_act, label, bb):
    """Human-readable calculation steps for a preflop decision."""
    L = []
    pot, tc, to = d["pot"], d["to_call"], d.get("to")
    chosen = d["chosen"]
    rank = HAND_RANK.get(hand, 168) + 1
    pf_eq = _pf_equity(hero["cards"])
    pct = 100 * rank / 169
    tier = f"top {pct:.0f}%" if pct <= 50 else f"bottom {100 - pct:.0f}%"
    L.append(f"Hand {hand} ({_cards(hero['cards'])}): strength rank {rank} of 169 ({tier} of starting hands), "
             f"{_p(pf_eq)} equity vs one random hand")
    r_set, c_set, default, _ = ranges.situation_ranges(hero["position"], sit, opener_pos, n_limp)
    if sit in ("rfi", "limped"):
        where = "folded to you" if sit == "rfi" else f"{n_limp} limper{'s' if n_limp > 1 else ''} in front"
        L.append(f"Spot: {hero['position']}, {where} → chart “{label}”")
    elif sit == "vs_open":
        L.append(f"Spot: {hero['position']} facing an open from {opener_pos} → chart “{label}”")
    else:
        L.append(f"Spot: {hero['position']} facing a {'3-bet' if sit == 'vs_3bet' else '4-bet or more'} → chart “{label}”")
    rname = {"rfi": "Open range", "limped": "Iso-raise range", "vs_open": "3-bet range", "vs_3bet": "4-bet range"}.get(sit, "Raise range")
    for name, r in ((rname, r_set), ("Call range", c_set)):
        line = _range_line(name, r)
        if line:
            L.append(line + (f" → {hand} IN" if hand in r else f" → {hand} not in"))
    if not r_set and not c_set:
        L.append("No raise needed: nobody raised, you can see the flop for free")
    L.append(f"Chart answer: {rec_act.upper()}" + (f" (you chose {chosen})" if chosen != rec_act else " (matches)"))
    if tc > 0:
        L.append(f"Pot odds: call {_pb(tc, bb)} to win {_pb(pot, bb)} → {_pb(tc, bb)} / ({_pb(pot, bb)} + {_pb(tc, bb)}) "
                 f"= {_p(tc / (pot + tc))} equity needed")
        agg = next((v for v in d["villains"] if v["seat"] == d.get("last_aggressor")), None)
        if agg:
            eq_v = equity(hero["cards"], [agg["cards"]], [], n=400, rng=_rng)
            ev = eq_v * (pot + tc) - tc
            L.append(f"Equity vs raiser's actual {_cards(agg['cards'])} ({hand_class(*agg['cards'])}): {_p(eq_v)} "
                     f"(hindsight; vs random {_p(pf_eq)})")
            L.append(f"EV(call) = {_p(eq_v)} × ({_pb(pot, bb)} + {_pb(tc, bb)}) − {_pb(tc, bb)} = {ev / bb:+.2f} bb "
                     f"(immediate odds only; ignores postflop play)")
            if agg.get("stack") is not None:
                eff = min(d["stack"], agg["stack"])
                depth = ("short: shove-or-fold territory, little implied odds" if eff < 25 * bb else
                         "deep: implied odds matter, speculative hands gain value" if eff > 150 * bb else
                         "standard depth, charts assume ~100 bb")
                L.append(f"Effective stack = min(you {_pb(d['stack'], bb)}, raiser {_pb(agg['stack'], bb)}) = "
                         f"{_pb(eff, bb)} bb behind → {depth}")
    if chosen == "raise" and to:
        risk = to - d["street_invested"]
        if tc > 0:
            L.append(f"Your raise to {_pb(to, bb)} risks {_pb(risk, bb)} to win {_pb(pot, bb)} → as a pure bluff it needs "
                     f"folds ≥ {_pb(risk, bb)} / ({_pb(risk, bb)} + {_pb(pot, bb)}) = {_p(risk / (risk + pot))}")
            if d["current_bet"]:
                L.append(f"Sizing: {to / d['current_bet']:.1f}× the raise you faced (standard 3× in position, 3.5–4× out of position)")
        else:
            L.append(f"Open to {_pb(to, bb)}: steals {_pb(pot, bb)} when everyone folds → breakeven fold rate "
                     f"{_pb(to, bb)} / ({_pb(to, bb)} + {_pb(pot, bb)}) = {_p(to / (to + pot))}; standard open 2–3 bb")
    return L


def _outs(hero, villains, board):
    """(hero_ahead, outs_for_hero_or_villain, remaining_cards). Outs = next cards that
    flip who is ahead (hero behind → cards that put hero in front; hero ahead → villain outs)."""
    known = set(hero) | set(board)
    for v in villains:
        known.update(v)
    rem = [c for c in range(52) if c not in known]
    hv = eval7(list(hero) + list(board))
    vv = max(eval7(list(v) + list(board)) for v in villains)
    ahead = hv > vv
    outs = []
    for c in rem:
        b = list(board) + [c]
        h2 = eval7(list(hero) + b)
        v2 = max(eval7(list(v) + b) for v in villains)
        if (ahead and v2 > h2) or (not ahead and h2 > v2):
            outs.append(c)
    return ahead, hv == vv, outs, len(rem)


def _math_postflop(d, hero, eq_known, eq_rand, pot_odds, bb):
    L = []
    pot, tc, to = d["pot"], d["to_call"], d.get("to")
    chosen = d["chosen"]
    street = d["street"]
    board = d["board"]
    vill = [v["cards"] for v in d["villains"]]
    n_v = len(vill)
    made = describe(eval7(hero["cards"] + board))
    L.append(f"You: {_cards(hero['cards'])} on {_cards(board)} → {made}")
    L.append("Opponent" + ("s" if n_v > 1 else "") + " actually held: " +
             ", ".join(f"{_cards(v['cards'])} ({describe(eval7(v['cards'] + board))})" for v in d["villains"]))
    how = "exact enumeration of every runout" if street in ("turn", "river") else "400-sample Monte Carlo"
    L.append(f"Equity vs those exact hands: {_p(eq_known)} ({how}) · vs {min(n_v, 2)} random hand"
             f"{'s' if min(n_v, 2) > 1 else ''}: {_p(eq_rand)} (what you could estimate at the table)")
    if street != "river":
        ahead, tied, outs, n_rem = _outs(hero["cards"], vill, board)
        cards_left = 2 if street == "flop" else 1
        if tied:
            L.append("Currently tied with the best opponent hand")
        elif outs or not ahead:
            n = len(outs)
            if cards_left == 2:
                exact = 1 - comb(n_rem - n, 2) / comb(n_rem, 2)
                rule = f"rule of 4: {n} × 4 ≈ {_p(min(1, n * 0.04))}"
            else:
                exact = n / n_rem
                rule = f"rule of 2: {n} × 2 ≈ {_p(n * 0.02)}"
            who = "You are behind. Your outs" if not ahead else "You are ahead. Opponent outs"
            lst = _cards(outs) if n <= 14 else f"{n} cards"
            L.append(f"{who} ({n} of {n_rem} unseen cards): {lst} → {rule} (exact {_p(exact)} to hit by {'river' if cards_left == 2 else 'next card'})")
        else:
            L.append("You are ahead and the opponent is drawing dead on the next card")
    stacks = [v.get("stack") for v in d["villains"] if v.get("stack") is not None and not v.get("allin")]
    if stacks and pot > 0 and d["stack"] > 0:
        eff = min(d["stack"], max(stacks))
        spr = eff / pot
        hint = ("low SPR: committed with top pair or better" if spr < 3 else
                "high SPR: only stack off with two pair+ or strong draws" if spr > 8 else
                "medium SPR: top pair good kicker is usually a value hand")
        L.append(f"SPR = effective stack / pot = {_pb(eff, bb)} / {_pb(pot, bb)} = {spr:.1f} → {hint}")
    if tc > 0:
        before = pot - tc
        if before > 0:
            L.append(f"Facing {_pb(tc, bb)} into {_pb(before, bb)} ({_p(tc / before)} of pot)")
        L.append(f"Pot odds = call / (pot + call) = {_pb(tc, bb)} / ({_pb(pot, bb)} + {_pb(tc, bb)}) = {_p(pot_odds)} equity needed")
        ev = eq_known * (pot + tc) - tc
        L.append(f"EV(call) = equity × (pot + call) − call = {_p(eq_known)} × {_pb(pot + tc, bb)} − {_pb(tc, bb)} = {ev / bb:+.2f} bb "
                 f"→ {'profitable' if ev > 0 else 'losing'} call vs their actual hand")
        ev_r = eq_rand * (pot + tc) - tc
        L.append(f"Same with table-estimate equity {_p(eq_rand)}: EV = {ev_r / bb:+.2f} bb "
                 f"({'call' if eq_rand > pot_odds else 'fold'} by pot odds; discounted by bets not being random hands)")
        if before > 0:
            L.append(f"MDF (minimum defence) = pot / (pot + bet) = {_pb(before, bb)} / ({_pb(before, bb)} + {_pb(tc, bb)}) = "
                     f"{_p(before / (before + tc))} of your range should continue so the bet can't auto-profit")
        if chosen == "raise" and to:
            risk = to - d["street_invested"]
            L.append(f"Your raise to {_pb(to, bb)} risks {_pb(risk, bb)} to win {_pb(pot, bb)} → pure-bluff breakeven fold rate "
                     f"{_pb(risk, bb)} / ({_pb(risk, bb)} + {_pb(pot, bb)}) = {_p(risk / (risk + pot))}")
    else:
        if chosen == "raise" and to:
            bet = to - d["street_invested"]
            frac = bet / pot if pot else 0
            L.append(f"Bet {_pb(bet, bb)} into {_pb(pot, bb)} = {_p(frac)} of pot")
            L.append(f"Opponent needs {_pb(bet, bb)} / ({_pb(pot, bb)} + 2×{_pb(bet, bb)}) = {_p(bet / (pot + 2 * bet))} equity to call")
            L.append(f"As a pure bluff it must fold ≥ {_pb(bet, bb)} / ({_pb(bet, bb)} + {_pb(pot, bb)}) = {_p(bet / (bet + pot))} to break even")
            if eq_known >= 0.5:
                L.append(f"Value: with {_p(eq_known)} equity you profit from calls; bigger bets vs worse hands that call")
        else:
            b66 = 0.66 * pot
            L.append(f"You checked. A ⅔-pot bet ({_pb(b66, bb)}) would need the opponent to fold "
                     f"{_p(b66 / (b66 + pot))} as a bluff, or to call with worse as a value bet")
            if eq_known > 0.7:
                L.append(f"With {_p(eq_known)} equity a bet is for value: checking gives a free card and misses chips")
            elif eq_known < 0.3:
                L.append(f"With {_p(eq_known)} equity you can only win by bluffing; checking keeps the pot small")
    return L


def _grade_preflop(chosen, rec_act, sit, d, bb):
    if chosen == rec_act:
        return "ok", f"matches chart ({rec_act})"
    if chosen == "check" and rec_act == "fold":
        return "ok", "free check"
    if rec_act == "fold":
        if chosen in ("call", "raise"):
            return "major", f"too loose: {chosen} with hand outside chart (fold)"
        return "ok", "fold"
    if rec_act == "raise":
        if chosen == "fold":
            return "major", f"too tight: folded a hand the chart {'opens' if sit in ('rfi', 'limped') else 'raises'}"
        if chosen == "call":
            if sit in ("rfi", "limped"):
                return "major", "limp: open-limping instead of raising"
            return "minor", "passive: called where chart 3bets/4bets"
        if chosen == "check":
            return "minor", "passive: checked where chart raises"
    if rec_act == "call":
        if chosen == "fold":
            return "major", "too tight: folded a hand the chart calls"
        if chosen == "raise":
            return "minor", "aggressive: raised where chart calls (acceptable mix)"
    if rec_act == "check":
        if chosen == "raise":
            return "minor", "raised where chart checks"
        if chosen == "fold":
            return "major", "folded instead of free check"
    return "ok", ""


def _grade_postflop(chosen, d, eq_known, eq_rand, pot_odds, bb):
    pot = d["pot"]
    tc = d["to_call"]
    multiway = d["n_in_hand"] > 2
    if tc > 0:
        ev_call = eq_known * (pot + tc) - tc
        evs = f"EV(call)={ev_call/bb:+.1f}bb, equity {eq_known:.0%} vs needed {pot_odds:.0%}"
        if chosen == "fold":
            if eq_known > pot_odds + 0.12:
                sev = "major" if eq_known > 0.45 else "minor"
                return sev, f"bad fold: {evs}"
            if eq_rand > pot_odds + 0.25 and eq_known > pot_odds:
                return "minor", f"tight fold: {evs}"
            return "ok", f"fold fine: {evs}"
        if chosen == "call":
            if eq_known < pot_odds - 0.08:
                sev = "major" if eq_known < pot_odds - 0.18 else "minor"
                return sev, f"bad call: {evs}"
            if eq_known > 0.8 and d["street"] != "river":
                return "minor", f"passive: just called with {eq_known:.0%} equity; raise for value. {evs}"
            return "ok", f"call fine: {evs}"
        if chosen == "raise":
            if eq_known < 0.22 and multiway:
                return "minor", f"bluff-raise multiway with {eq_known:.0%}. {evs}"
            if eq_known < 0.30:
                return "note", f"bluff-raise with {eq_known:.0%} (fine if villain can fold). {evs}"
            return "ok", f"raise: {evs}"
    else:
        if chosen == "check":
            if eq_known > 0.82:
                sev = "minor" if d["street"] != "river" else "major"
                return sev, f"missed value: checked with {eq_known:.0%} equity"
            return "ok", f"check with {eq_known:.0%} equity (vs random {eq_rand:.0%})"
        if chosen == "raise":
            size = (d["to"] or 0) / pot if pot else 0
            if eq_known < 0.2 and multiway:
                return "minor", f"bluff multiway with {eq_known:.0%} equity"
            if eq_known < 0.3:
                return "note", f"bluff {size:.0%} pot with {eq_known:.0%} equity"
            if size > 1.6:
                return "minor", f"overbet {size:.0%} pot with {eq_known:.0%} equity"
            return "ok", f"bet {size:.0%} pot with {eq_known:.0%} equity"
    return "ok", ""


# ----------------------------------------------------------------- stats
def hand_flags(rec):
    """Boolean/numeric facts about hero in one hand (for aggregate stats)."""
    hero = next(s for s in rec["seats"] if s["is_hero"])
    hi = hero["idx"]
    bb = rec["bb"]
    acts = rec["actions"]
    pre = [a for a in acts if a["street"] == "preflop" and not a["forced"]]
    hero_pre = [a for a in pre if a["seat"] == hi]
    f = {
        "pos": hero["position"], "net_bb": hero["net"] / bb, "hand": hand_class(*hero["cards"]),
        "vpip": any(a["type"] in ("call", "raise") for a in hero_pre),
        "pfr": any(a["type"] == "raise" for a in hero_pre),
        "bets": 0, "raises": 0, "calls": 0,
    }
    decs = [d for d in rec["hero_decisions"] if d["chosen"] is not None]
    pf_decs = [d for d in decs if d["street"] == "preflop"]
    # 3bet opportunity: facing exactly one raise, hero not the raiser
    f["3bet_opp"] = any(d["n_raises_street"] == 1 for d in pf_decs)
    f["3bet"] = any(d["n_raises_street"] == 1 and d["chosen"] == "raise" for d in pf_decs)
    hero_opened = any(d["n_raises_street"] == 0 and d["chosen"] == "raise" for d in pf_decs)
    f["faced_3bet"] = hero_opened and any(d["n_raises_street"] == 2 for d in pf_decs)
    f["fold_to_3bet"] = f["faced_3bet"] and any(d["n_raises_street"] == 2 and d["chosen"] == "fold" for d in pf_decs)
    first = pf_decs[0] if pf_decs else None
    unopened = first is not None and first["n_raises_street"] == 0 and not any(
        a["type"] == "call" for a in pre[: first["n_action"]] if True) and not any(
        a["type"] == "call" for a in acts[: first["n_action"]] if a["street"] == "preflop" and not a["forced"])
    f["ats_opp"] = unopened and hero["position"] in ("CO", "BTN", "SB")
    f["ats"] = f["ats_opp"] and first["chosen"] == "raise"
    hero_folded_pre = any(a["type"] == "fold" for a in hero_pre)
    f["saw_flop"] = (not hero_folded_pre) and len(rec["board"]) >= 3
    flop_decs = [d for d in decs if d["street"] == "flop"]
    pf_agg = rec.get("pf_aggressor")
    f["cbet_opp"] = pf_agg == hi and any(d["current_bet"] == 0 for d in flop_decs)
    f["cbet"] = f["cbet_opp"] and any(d["current_bet"] == 0 and d["chosen"] == "raise" for d in flop_decs)
    f["fcb_opp"] = pf_agg is not None and pf_agg != hi and any(
        d["to_call"] > 0 and d["last_aggressor"] == pf_agg and d["n_raises_street"] == 1 for d in flop_decs)
    f["fcb"] = f["fcb_opp"] and any(
        d["to_call"] > 0 and d["last_aggressor"] == pf_agg and d["n_raises_street"] == 1 and d["chosen"] == "fold"
        for d in flop_decs)
    for a in acts:
        if a["seat"] == hi and a["street"] != "preflop":
            if a["type"] == "bet":
                f["bets"] += 1
            elif a["type"] == "raise":
                f["raises"] += 1
            elif a["type"] == "call":
                f["calls"] += 1
    f["wtsd"] = f["saw_flop"] and rec["showdown"] and not hero["folded"]
    f["wsd"] = f["wtsd"] and hi in rec["winners"]
    f["wwsf"] = f["saw_flop"] and hero["net"] > 0
    return f


def _pct(num, den):
    return round(100.0 * num / den, 1) if den else None


def aggregate(records_with_reviews):
    """records_with_reviews: iterable of (rec, review)."""
    n = 0
    c = Counter()
    pos = defaultdict(lambda: Counter())
    cum = []
    total = 0.0
    tag_counter = Counter()
    by_hand = defaultdict(lambda: [0, 0.0])
    sizes = Counter()
    for rec, rv in records_with_reviews:
        f = hand_flags(rec)
        sizes[rec["n_players"]] += 1
        n += 1
        total += f["net_bb"]
        cum.append(round(total, 2))
        for k in ("vpip", "pfr", "3bet_opp", "3bet", "faced_3bet", "fold_to_3bet", "ats_opp", "ats",
                  "saw_flop", "cbet_opp", "cbet", "fcb_opp", "fcb", "wtsd", "wsd", "wwsf"):
            c[k] += int(bool(f[k]))
        c["bets"] += f["bets"]
        c["raises"] += f["raises"]
        c["calls"] += f["calls"]
        p = pos[f["pos"]]
        p["hands"] += 1
        p["vpip"] += int(f["vpip"])
        p["pfr"] += int(f["pfr"])
        p["net_bb"] += f["net_bb"]
        for t in rv.get("tags", []):
            tag_counter[t] += 1
        c["mistakes"] += rv.get("n_mistakes", 0)
        bh = by_hand[f["hand"]]
        bh[0] += 1
        bh[1] += f["net_bb"]
    stats = {
        "hands": n,
        "net_bb": round(total, 1),
        "bb_per_100": round(total / n * 100, 1) if n else None,
        "vpip": _pct(c["vpip"], n), "pfr": _pct(c["pfr"], n),
        "three_bet": _pct(c["3bet"], c["3bet_opp"]), "three_bet_opp": c["3bet_opp"],
        "fold_to_3bet": _pct(c["fold_to_3bet"], c["faced_3bet"]), "faced_3bet": c["faced_3bet"],
        "ats": _pct(c["ats"], c["ats_opp"]), "ats_opp": c["ats_opp"],
        "cbet": _pct(c["cbet"], c["cbet_opp"]), "cbet_opp": c["cbet_opp"],
        "fold_to_cbet": _pct(c["fcb"], c["fcb_opp"]), "fcb_opp": c["fcb_opp"],
        "af": round((c["bets"] + c["raises"]) / c["calls"], 2) if c["calls"] else None,
        "wtsd": _pct(c["wtsd"], c["saw_flop"]), "saw_flop": c["saw_flop"],
        "wsd": _pct(c["wsd"], c["wtsd"]), "wwsf": _pct(c["wwsf"], c["saw_flop"]),
        "mistakes_per_100": round(c["mistakes"] / n * 100, 1) if n else None,
        "cumulative": cum,
        "positions": {k: {"hands": v["hands"], "vpip": _pct(v["vpip"], v["hands"]),
                          "pfr": _pct(v["pfr"], v["hands"]), "net_bb": round(v["net_bb"], 1),
                          "bb_per_100": round(v["net_bb"] / v["hands"] * 100, 1)}
                      for k, v in sorted(pos.items())},
        "top_mistakes": tag_counter.most_common(6),
        "best_hands": sorted(((k, v[0], round(v[1], 1)) for k, v in by_hand.items()), key=lambda t: -t[2])[:5],
        "worst_hands": sorted(((k, v[0], round(v[1], 1)) for k, v in by_hand.items()), key=lambda t: t[2])[:5],
    }
    stats["table_size"] = sizes.most_common(1)[0][0] if sizes else 6
    stats["targets"] = TARGETS_FULL if stats["table_size"] >= 7 else TARGETS_6MAX
    stats["leaks"] = find_leaks(stats, stats["targets"])
    stats["coach"] = coach(stats, stats["targets"])
    return stats


def profile(s):
    """One-line read of what kind of player the stats describe."""
    v, p, af, w = s["vpip"], s["pfr"], s["af"], s["wtsd"]
    if v is None or s["hands"] < 30:
        return "not enough hands yet"
    p = p or 0
    loose = "loose" if v > 30 else "tight" if v < 18 else "medium-range"
    pre = "passive" if p < 0.55 * v else "aggressive"
    post = "passive" if (af or 0) < 1.5 else "very aggressive" if (af or 0) > 3.5 else "aggressive"
    sd = ", calls down a lot" if (w or 0) > 32 else ", gives up before showdown" if w is not None and w < 20 else ""
    kind = {("loose", "passive"): "fish-type preflop", ("loose", "aggressive"): "LAG", ("tight", "aggressive"): "TAG",
            ("tight", "passive"): "rock / OMC", ("medium-range", "aggressive"): "solid TAG", ("medium-range", "passive"): "passive regular"}[(loose, pre)]
    return f"{kind}: {loose} and {pre} preflop ({v:.0f}/{p:.0f}), {post} after the flop (AF {af}){sd}"


def coach(s, T=None):
    """How a good player at the table would exploit these stats, and what to fix first.
    Returns {"profile", "vs_you": [...], "fixes": [...]}."""
    T = T or TARGETS_6MAX
    vs, fix = [], []
    n = s["hands"]
    if n < 30:
        return {"profile": profile(s), "vs_you": [f"Only {n} hands: play 30+ for a read, 300+ for stable numbers."], "fixes": []}
    tags = dict(s.get("top_mistakes", []))
    v, p, tb, f3, fcb, af, w, wsd, cb, ats = (s[k] for k in ("vpip", "pfr", "three_bet", "fold_to_3bet", "fold_to_cbet", "af", "wtsd", "wsd", "cbet", "ats"))

    def band(key):
        return T[key]

    if v is not None and v > band("vpip")[1]:
        vs.append(f"You play {v:.0f}% of hands (target {band('vpip')[0]}-{band('vpip')[1]}): your range is weak, so they 3-bet you wider, value-bet you thinner and fold less to your bets.")
        fix.append(f"Preflop discipline: follow the chart from early position; {tags.get('too loose', 0)} decisions were flagged 'too loose'. Every hand you fold preflop that the chart folds is money kept.")
    elif v is not None and v < band("vpip")[0]:
        vs.append(f"You play only {v:.0f}% of hands: they steal your blinds freely and fold to your raises (you only have it when you bet).")
        fix.append("Open the chart range from CO/BTN/SB; defend the big blind vs small opens with suited and connected hands.")
    if v is not None and p is not None and v - p > T["gap"]:
        vs.append(f"VPIP-PFR gap of {v - p:.0f} points: you call and limp a lot, so they iso-raise your limps, c-bet, and take the pot while you are out of position with a capped range.")
        fix.append(f"Raise or fold, don't limp ({tags.get('limp', 0)} limps flagged). If a hand is worth playing, it is worth raising; if it can't stand a raise, fold it.")
    if tb is not None and s["three_bet_opp"] >= 15:
        if tb > band("three_bet")[1]:
            vs.append(f"You 3-bet {tb:.0f}% of the time: they stop folding, flat you with position, and 4-bet you light. Your 3-bets are not respected.")
            fix.append("Cut 3-bets to value (JJ+/AQs+/AK) plus a few suited-ace bluffs; flat the rest in position.")
        elif tb < band("three_bet")[0]:
            vs.append(f"You 3-bet only {tb:.0f}%: they open wide into you and fold whenever you do 3-bet, so you never get paid.")
            fix.append("Add 3-bets: JJ+/AQs+ for value, A5s-A2s and suited broadways as bluffs against late-position opens.")
    if f3 is not None and s["faced_3bet"] >= 10:
        if f3 < band("fold_to_3bet")[0]:
            vs.append(f"You fold to 3-bets only {f3:.0f}%: they 3-bet you for value with a wide range and c-bet, because you will call out of position with hands that miss.")
            fix.append("Vs a 3-bet: fold the bottom of your opening range, call with pairs/suited broadways in position, 4-bet QQ+/AK. Stop calling 3-bets with weak offsuit hands.")
        elif f3 > band("fold_to_3bet")[1]:
            vs.append(f"You fold to 3-bets {f3:.0f}%: they 3-bet you with anything and print money preflop.")
            fix.append("Continue vs 3-bets with more of your opening range: call with 77+/suited broadways/suited connectors, 4-bet TT+/AQs+.")
    if fcb is not None and s["fcb_opp"] >= 15:
        if fcb > band("fold_to_cbet")[1]:
            vs.append(f"You fold to flop c-bets {fcb:.0f}%: they c-bet you with 100% of their range and never need a hand.")
            fix.append("Defend vs c-bets with any pair, any draw, two overcards on dry boards; check-raise some strong hands and draws.")
        elif fcb < band("fold_to_cbet")[0]:
            vs.append(f"You fold to c-bets only {fcb:.0f}%: they barrel turn and river for value and give up bluffing, so your calls lose.")
            fix.append("Fold low pairs and no-equity hands to c-bets on boards that hit the raiser; call with real pairs and draws.")
    if af is not None and s["saw_flop"] >= 20:
        if af < band("af")[0]:
            vs.append(f"Aggression factor {af}: you call much more than you bet or raise, so they value-bet thin and bluff freely; your strong hands win small pots.")
            fix.append("Bet your good hands: top pair+ gets three streets vs stations; raise draws and strong hands instead of calling.")
        elif af > band("af")[1]:
            vs.append(f"Aggression factor {af}: you bet and raise so much they slow-play and call you down light; you pay off traps.")
            fix.append("Give up more often on turns and rivers without equity; check back medium hands for pot control.")
    if w is not None and s["saw_flop"] >= 20:
        if w > band("wtsd")[1]:
            vs.append(f"You go to showdown {w:.0f}% of the time you see a flop (target {band('wtsd')[0]}-{band('wtsd')[1]}): nobody needs to bluff you. They bet second pair for value and you pay it.")
            fix.append(f"Fold more on the turn and river when a passive player bets big: a bet from a fish or OMC is almost never a bluff ({tags.get('bad call', 0)} bad calls flagged).")
        elif w < band("wtsd")[0]:
            vs.append(f"You reach showdown only {w:.0f}%: they barrel you off your hands because you give up.")
            fix.append("Call down more with top pair and strong draws when the bet sizes are small; bluffs are cheaper against you than they should be.")
    if wsd is not None and s["saw_flop"] >= 20 and wsd < band("wsd")[0]:
        vs.append(f"When you get to showdown you win only {wsd:.0f}%: you call with hands that are beaten.")
        fix.append("Before calling a river bet ask what worse hands bet like this; vs passive players, fold one-pair hands to big bets.")
    if cb is not None and s["cbet_opp"] >= 15 and cb > band("cbet")[1]:
        vs.append(f"You c-bet {cb:.0f}% of flops: students float and check-raise you, stations just call; your c-bet bluffs burn money multiway.")
        fix.append("Check some flops as the raiser: multiway, on wet boards that miss you, and out of position.")
    if ats is not None and s["ats_opp"] >= 15 and ats < band("ats")[0]:
        vs.append(f"You steal only {ats:.0f}% from CO/BTN/SB: the blinds are free money for the table.")
        fix.append("Raise any two decent cards on the button when folded to, especially vs nits and OMCs in the blinds.")
    if not vs:
        vs.append("No big statistical hole: a good player would play straightforward poker against you and wait for mistakes in individual hands.")
    if not fix:
        fix.append("Work on single-hand mistakes in the reviews: the most common tags are " + ", ".join(f"{k} ({c})" for k, c in s.get("top_mistakes", [])[:3]) + ".")
    return {"profile": profile(s), "vs_you": vs, "fixes": fix}


# (low, high) acceptable ranges. Full ring is tighter preflop than 6-max.
TARGETS_6MAX = {
    "vpip": (20, 30), "pfr": (15, 24), "gap": 8, "three_bet": (5, 12), "fold_to_3bet": (40, 65),
    "ats": (33, 55), "cbet": (45, 80), "fold_to_cbet": (35, 60), "af": (1.5, 4), "wtsd": (22, 34),
    "wsd": (48, 60), "wwsf": (42, 50), "label": "6-max",
}
TARGETS_FULL = {
    "vpip": (15, 24), "pfr": (11, 19), "gap": 7, "three_bet": (4, 10), "fold_to_3bet": (45, 70),
    "ats": (28, 50), "cbet": (45, 80), "fold_to_cbet": (35, 60), "af": (1.5, 4), "wtsd": (22, 32),
    "wsd": (48, 60), "wwsf": (40, 48), "label": "full ring (7-8)",
}


def find_leaks(s, T=None):
    T = T or TARGETS_6MAX
    leaks = []
    n = s["hands"]
    if n < 30:
        return [{"level": "info", "text": f"Only {n} hands. Leak detection needs 30+ (stats stabilise after ~300)."}]

    def chk(key, opp, min_opp, name, low_msg, high_msg):
        val = s[key]
        lo, hi = T[key]
        if val is None or opp < min_opp:
            return
        if val < lo:
            leaks.append({"level": "leak", "stat": name, "value": val, "target": f"{lo}-{hi}", "text": low_msg})
        elif val > hi:
            leaks.append({"level": "leak", "stat": name, "value": val, "target": f"{lo}-{hi}", "text": high_msg})

    chk("vpip", n, 30, "VPIP", "Too tight preflop: you fold too many playable hands.",
        "Too loose preflop: you enter too many pots with weak hands.")
    chk("pfr", n, 30, "PFR", "Not raising enough preflop: raise instead of calling.",
        "Raising too many hands preflop.")
    if s["vpip"] is not None and s["pfr"] is not None and s["vpip"] - s["pfr"] > T["gap"]:
        leaks.append({"level": "leak", "stat": "VPIP-PFR gap", "value": round(s["vpip"] - s["pfr"], 1),
                      "target": f"<={T['gap']}", "text": "Passive preflop: too much calling/limping relative to raising."})
    chk("three_bet", s["three_bet_opp"], 15, "3bet", "Rarely 3-betting: add value 3bets (JJ+/AQs+) and bluffs (A5s-A2s).",
        "3-betting too much.")
    chk("fold_to_3bet", s["faced_3bet"], 10, "Fold to 3bet", "Defending too much vs 3bets.",
        "Folding too often to 3bets: continue with more of your opening range.")
    chk("ats", s["ats_opp"], 15, "Steal attempt", "Not stealing enough from CO/BTN/SB when folded to.",
        "Over-stealing: too wide from late position.")
    chk("cbet", s["cbet_opp"], 15, "Flop c-bet", "C-betting too little as preflop aggressor.",
        "C-betting almost always: check some flops.")
    chk("fold_to_cbet", s["fcb_opp"], 15, "Fold to c-bet", "Calling c-bets too often.",
        "Folding to c-bets too often: defend with pairs, draws, overcards.")
    chk("af", s["saw_flop"], 20, "Aggression factor", "Passive postflop: you call much more than you bet/raise.",
        "Over-aggressive postflop.")
    chk("wtsd", s["saw_flop"], 20, "WTSD", "Giving up too often after the flop.",
        "Going to showdown too often: you call down too light.")
    chk("wsd", s["saw_flop"], 20, "W$SD", "Losing at showdown: calling with too-weak hands.",
        "Winning too often at showdown may mean you fold too much earlier (fine if WTSD is normal).")
    if not leaks:
        leaks.append({"level": "ok", "text": "No major statistical leaks detected. Check per-hand reviews for mistakes."})
    return leaks
