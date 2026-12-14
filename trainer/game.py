"""No-Limit Hold'em engine: 2-6 players, blinds, min-raise rules, side pots,
showdown. Hero sits in seat 0; button rotates every hand.

Chips are ints; big blind = 100 chips so 1 chip = 0.01bb.
"""
import random
import time
from .cards import new_deck, eval7, describe, card_str

STREETS = ["preflop", "flop", "turn", "river"]
POS_NAMES = {
    2: ["BTN", "BB"],
    3: ["BTN", "SB", "BB"],
    4: ["BTN", "SB", "BB", "CO"],
    5: ["BTN", "SB", "BB", "UTG", "CO"],
    6: ["BTN", "SB", "BB", "UTG", "HJ", "CO"],
    7: ["BTN", "SB", "BB", "UTG", "MP", "HJ", "CO"],
    8: ["BTN", "SB", "BB", "UTG", "UTG+1", "MP", "HJ", "CO"],
}


class Seat:
    def __init__(self, idx, name, stack, is_hero=False, bot=None):
        self.idx = idx
        self.name = name
        self.stack = stack
        self.is_hero = is_hero
        self.bot = bot
        self.reset_hand()

    def reset_hand(self):
        self.cards = []
        self.invested = 0        # total this hand
        self.street_invested = 0
        self.folded = False
        self.allin = False
        self.acted = False
        self.start_stack = self.stack
        self.won = 0
        self.position = ""
        self.hand_value = None

    @property
    def active(self):
        """Can still act (not folded, not all-in)."""
        return not self.folded and not self.allin and self.stack > 0


class Game:
    def __init__(self, seats, bb=100, rng=None):
        self.seats = seats
        self.n = len(seats)
        self.bb = bb
        self.sb = bb // 2
        self.rng = rng or random.Random()
        self.button = self.rng.randrange(self.n)
        self.hand_no = 0
        self.over = True
        self.record = None

    # ---------------------------------------------------------- helpers
    def next_idx(self, i):
        return (i + 1) % self.n

    def next_active(self, i):
        """Next seat after i that can act; None if none."""
        for _ in range(self.n):
            i = self.next_idx(i)
            if self.seats[i].active:
                return i
        return None

    def players_in_hand(self):
        return [s for s in self.seats if not s.folded]

    def to_call(self, seat):
        return max(0, min(self.current_bet - seat.street_invested, seat.stack))

    def min_raise_to(self, seat):
        """Minimum legal raise-to amount for seat (may be capped by stack)."""
        target = self.current_bet + self.min_raise if self.current_bet > 0 else self.bb
        return min(target, seat.stack + seat.street_invested)

    def max_raise_to(self, seat):
        return seat.stack + seat.street_invested

    def pot_total(self):
        return sum(s.invested for s in self.seats)

    def positions(self):
        names = POS_NAMES[self.n]
        out = {}
        for k in range(self.n):
            out[(self.button + k) % self.n] = names[k]
        return out

    # ----------------------------------------------------------- lifecycle
    def new_hand(self, reset_stacks=None):
        self.hand_no += 1
        self.button = self.next_idx(self.button)
        for s in self.seats:
            if reset_stacks is not None:
                s.stack = reset_stacks
            s.reset_hand()
        pos = self.positions()
        for s in self.seats:
            s.position = pos[s.idx]
        self.deck = new_deck(self.rng)
        self.board = []
        self.street = 0
        self.current_bet = 0
        self.min_raise = self.bb
        self.last_aggressor = None
        self.pf_aggressor = None
        self.over = False
        self.winners = []
        self.showdown = False
        self.actions = []
        self.hero_decisions = []
        self.n_raises_street = 0
        for s in self.seats:
            s.cards = [self.deck.pop(), self.deck.pop()]
        # blinds
        if self.n == 2:
            sb_idx, bb_idx = self.button, self.next_idx(self.button)
        else:
            sb_idx = self.next_idx(self.button)
            bb_idx = self.next_idx(sb_idx)
        self._post(self.seats[sb_idx], self.sb, "sb")
        self._post(self.seats[bb_idx], self.bb, "bb")
        self.current_bet = self.bb
        self.min_raise = self.bb
        self.to_act = self.next_active(bb_idx)
        self.record = {
            "hand_no": self.hand_no, "ts": time.time(), "bb": self.bb,
            "button": self.button, "n_players": self.n,
        }
        self._run_bots()

    def _post(self, seat, amt, kind):
        amt = min(amt, seat.stack)
        seat.stack -= amt
        seat.invested += amt
        seat.street_invested += amt
        if seat.stack == 0:
            seat.allin = True
        self._log(seat, kind, amt, forced=True)

    def _log(self, seat, kind, amount, forced=False, to=None):
        self.actions.append({
            "n": len(self.actions), "street": STREETS[self.street], "seat": seat.idx,
            "name": seat.name, "type": kind, "amount": amount, "to": to if to is not None else seat.street_invested,
            "pot_after": self.pot_total(), "forced": forced,
        })

    # -------------------------------------------------------------- acting
    def legal_actions(self, seat):
        tc = self.to_call(seat)
        acts = {"fold": True, "check": tc == 0, "call": tc > 0, "call_amount": tc}
        can_raise = seat.stack > tc and any(
            o.active for o in self.seats if o is not seat
        )
        acts["raise"] = can_raise
        acts["min_raise_to"] = self.min_raise_to(seat) if can_raise else None
        acts["max_raise_to"] = self.max_raise_to(seat) if can_raise else None
        return acts

    def act(self, seat_idx, kind, to=0):
        """Apply action for seat. kind: fold|check|call|raise (to=total street amount).
        Returns normalized (kind, to)."""
        if self.over or seat_idx != self.to_act:
            raise ValueError("not this seat's turn")
        seat = self.seats[seat_idx]
        tc = self.to_call(seat)
        legal = self.legal_actions(seat)
        if kind == "check" and tc > 0:
            kind = "call"
        if kind == "call" and tc == 0:
            kind = "check"
        if kind == "raise" and not legal["raise"]:
            kind = "call" if tc > 0 else "check"
        if kind == "fold":
            if tc == 0:
                kind = "check"  # never fold for free
            else:
                seat.folded = True
                self._log(seat, "fold", 0)
        if kind == "check":
            self._log(seat, "check", 0)
        elif kind == "call":
            self._put(seat, tc)
            self._log(seat, "call", tc)
        elif kind == "raise":
            lo, hi = legal["min_raise_to"], legal["max_raise_to"]
            to = int(max(lo, min(hi, to)))
            put = to - seat.street_invested
            raise_size = to - self.current_bet
            is_bet = self.current_bet == 0
            self._put(seat, put)
            if raise_size >= self.min_raise:
                self.min_raise = raise_size
            self.current_bet = to
            self.last_aggressor = seat.idx
            if self.street == 0:
                self.pf_aggressor = seat.idx
            self.n_raises_street += 1
            for o in self.seats:
                if o is not seat:
                    o.acted = False
            self._log(seat, "bet" if is_bet else "raise", put, to=to)
        seat.acted = True
        self._advance()
        return kind, to

    def _put(self, seat, amt):
        amt = min(amt, seat.stack)
        seat.stack -= amt
        seat.invested += amt
        seat.street_invested += amt
        if seat.stack == 0:
            seat.allin = True

    def _round_done(self):
        actives = [s for s in self.seats if s.active]
        if len(self.players_in_hand()) <= 1:
            return True
        for s in actives:
            if not s.acted or s.street_invested < self.current_bet:
                return False
        return True

    def _advance(self):
        if len(self.players_in_hand()) <= 1:
            self._finish_no_showdown()
            return
        if self._round_done():
            self._next_street()
            return
        self.to_act = self.next_active(self.to_act)
        if self.to_act is None:
            self._next_street()
            return
        self._run_bots()

    def _next_street(self):
        actives = [s for s in self.seats if s.active]
        while True:
            if self.street == 3:
                self._showdown()
                return
            self.street += 1
            self.n_raises_street = 0
            self.current_bet = 0
            self.min_raise = self.bb
            for s in self.seats:
                s.street_invested = 0
                s.acted = False
            self.deck.pop()  # burn
            self.board.extend(self.deck.pop() for _ in range(3 if self.street == 1 else 1))
            if len(actives) >= 2:
                break
            # everyone all-in (or one left vs all-ins): run it out
        self.to_act = self.next_active(self.button)
        if self.to_act is None:
            self._next_street()
            return
        self._run_bots()

    def _run_bots(self):
        """Let bots act until it's hero's turn or hand over."""
        guard = 0
        while not self.over and self.to_act is not None:
            seat = self.seats[self.to_act]
            if seat.is_hero:
                self._snapshot_hero_decision()
                return
            kind, to = seat.bot.decide(self, seat)
            self.act(seat.idx, kind, to)
            guard += 1
            if guard > 200:
                raise RuntimeError("bot loop")

    def _snapshot_hero_decision(self):
        hero = self.seats[self.to_act]
        legal = self.legal_actions(hero)
        d = {
            "n_action": len(self.actions),
            "street": STREETS[self.street],
            "board": list(self.board),
            "pot": self.pot_total(),
            "to_call": self.to_call(hero),
            "current_bet": self.current_bet,
            "stack": hero.stack,
            "street_invested": hero.street_invested,
            "n_in_hand": len(self.players_in_hand()),
            "villains": [{"seat": s.idx, "cards": list(s.cards), "allin": s.allin, "stack": s.stack}
                         for s in self.seats if not s.folded and s is not hero],
            "n_raises_street": self.n_raises_street,
            "pf_aggressor": self.pf_aggressor,
            "last_aggressor": self.last_aggressor,
            "legal": legal,
            "chosen": None, "to": None,
        }
        self.hero_decisions.append(d)

    def record_hero_choice(self, kind, to):
        if self.hero_decisions and self.hero_decisions[-1]["chosen"] is None:
            self.hero_decisions[-1]["chosen"] = kind
            self.hero_decisions[-1]["to"] = to

    # -------------------------------------------------------------- finish
    def _finish_no_showdown(self):
        winner = self.players_in_hand()[0]
        total = self.pot_total()
        winner.won = total
        winner.stack += total
        self.winners = [winner.idx]
        self._end()

    def _showdown(self):
        self.showdown = True
        contenders = [s for s in self.seats if not s.folded]
        for s in contenders:
            s.hand_value = eval7(s.cards + self.board)
        # side pots
        remaining = {s.idx: s.invested for s in self.seats}
        live = set(s.idx for s in contenders)
        pots = []
        while True:
            live_pos = [i for i in live if remaining[i] > 0]
            if not live_pos:
                break
            level = min(remaining[i] for i in live_pos)
            pot = 0
            for i in remaining:
                take = min(remaining[i], level)
                pot += take
                remaining[i] -= take
            pots.append((pot, list(live_pos)))
            live = set(live_pos)
        # leftover (shouldn't happen) back to owners
        for i, r in remaining.items():
            if r > 0:
                self.seats[i].stack += r
                self.seats[i].invested -= r
        won_any = set()
        for pot, elig in pots:
            best = max(self.seats[i].hand_value for i in elig)
            ws = [i for i in elig if self.seats[i].hand_value == best]
            share, odd = divmod(pot, len(ws))
            # odd chips to first winner left of button
            order = sorted(ws, key=lambda i: (i - self.button - 1) % self.n)
            for k, i in enumerate(order):
                amt = share + (1 if k < odd else 0)
                self.seats[i].won += amt
                self.seats[i].stack += amt
                won_any.add(i)
        self.winners = sorted(won_any)
        self.pots = pots
        self._end()

    def _end(self):
        self.over = True
        self.to_act = None
        rec = self.record
        rec.update({
            "board": list(self.board),
            "showdown": self.showdown,
            "winners": self.winners,
            "actions": self.actions,
            "hero_decisions": self.hero_decisions,
            "pf_aggressor": self.pf_aggressor,
            "seats": [{
                "idx": s.idx, "name": s.name, "is_hero": s.is_hero, "position": s.position,
                "cards": list(s.cards), "start_stack": s.start_stack, "invested": s.invested,
                "won": s.won, "net": s.won - s.invested, "folded": s.folded,
                "hand_value": s.hand_value, "hand_name": describe(s.hand_value) if s.hand_value is not None else None,
                "bot": s.bot.style if s.bot else None,
            } for s in self.seats],
            "street_reached": STREETS[self.street],
        })

    # ------------------------------------------------------------- state
    def state(self, reveal_all=False):
        hero = self.seats[0]
        return {
            "hand_no": self.hand_no,
            "over": self.over,
            "street": STREETS[self.street] if not self.over or self.record else "preflop",
            "board": [card_str(c) for c in self.board],
            "pot": self.pot_total(),
            "current_bet": self.current_bet,
            "button": self.button,
            "to_act": self.to_act,
            "bb": self.bb,
            "showdown": self.showdown,
            "winners": self.winners,
            "seats": [{
                "idx": s.idx, "name": s.name, "is_hero": s.is_hero, "position": s.position,
                "stack": s.stack, "invested": s.invested, "street_invested": s.street_invested,
                "folded": s.folded, "allin": s.allin, "won": s.won,
                "cards": [card_str(c) for c in s.cards] if (s.is_hero or (self.over and (reveal_all or (self.showdown and not s.folded)))) else (["??", "??"] if not s.folded or not self.over else []),
                "hand_name": describe(s.hand_value) if (self.over and s.hand_value is not None) else None,
                "style": s.bot.style if s.bot else "hero",
            } for s in self.seats],
            "legal": self.legal_actions(hero) if (not self.over and self.to_act == 0) else None,
            "last_actions": self.actions[-12:],
        }
