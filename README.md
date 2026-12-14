# Poker Trainer

Play in the browser, nothing to install: **https://nzalevskiy06-rgb.github.io/poker-trainer/** (phone or desktop; first load fetches a 15 MB Python runtime).

Fast no-limit hold'em trainer (2–8 handed, default 8): play hundreds of hands per hour against bots
with distinct styles, every hand is stored in SQLite, every decision is
graded, and your aggregate stats are checked for leaks.

Zero dependencies: Python 3.10+ standard library only.

## Run

    python3 -m trainer.server            # http://127.0.0.1:8787
    python3 -m trainer.server --port 9000 --db my_hands.sqlite

## Play fast

| Key | Action |
|-----|--------|
| F / C / R | fold / check-call / bet-raise to shown amount |
| 1–5 | size preset + raise immediately |
| M P I | min / pot / all-in sizing, ↑↓ ±1bb |
| Space or N | next hand (auto-deal is on by default) |
| A | toggle auto-deal |
| T | top up stack to buy-in (cash game, between hands) |
| S H V | Stats / History / Review tabs |

Hero always sits at the bottom; the button moves clockwise one seat per hand
like a real table, so you cycle BTN → CO → HJ → MP → UTG+1 → UTG → BB → SB.
Positions: 8-max uses UTG, UTG+1, MP, HJ, CO, BTN, SB, BB (6-max drops
UTG+1/MP).

## Modes (Settings → Mode)

- **Practice** (default): everyone restarts at the full stack every hand.
  Max hands per hour, every spot is a 100bb spot.
- **Cash game**: stacks carry over from hand to hand like a real table.
  Bust → automatic rebuy for another buy-in (counted in the top bar).
  Below the buy-in between hands → *Top up* (T). Bots rebuy when under
  20 bb. The review's math adds effective stack and SPR lines, since the
  right play changes with depth.

## What gets analysed

Per decision (Review tab, instant after each hand):
- Preflop: your action vs a 100bb chart for the exact spot (full-ring
  early positions have their own tighter ranges)
  (open, iso vs limpers, vs open by position, vs 3bet, vs 4bet).
  Flags: too loose, too tight, limp, passive, sizing.
- Postflop: equity vs opponents' actual cards (hindsight) and vs random
  hands, pot odds, EV of a call. Flags: bad call, bad fold, missed value,
  bluffs multiway, overbets.

Every decision also shows its **math**, step by step with the real numbers:
- Preflop: hand rank among the 169 starting hands and equity vs a random
  hand, the exact chart range used (notation + % of hands) and whether your
  hand is in it, pot odds when facing a raise, equity vs the raiser's actual
  hand, EV of calling, and for raises the bluff breakeven fold rate
  (risk / (risk + reward)) and sizing in multiples of the open.
- Postflop: your made hand and the opponents' actual hands, equity (exact
  runout on turn/river, Monte Carlo on the flop) vs their hands and vs
  random, outs listed with rule of 2/4 vs exact odds, bet size as % of pot,
  pot odds, EV(call) = equity × (pot + call) − call, MDF, and for your bets
  the equity the opponent needs to call plus the bluff breakeven.
- `?` → Math glossary explains each formula.

Hands stored before this existed are upgraded when opened, or all at once:
`python3 -m trainer.rereview`.

Aggregate (Stats tab): bb/100, VPIP, PFR, 3-bet, fold to 3-bet, steal,
c-bet, fold to c-bet, aggression factor, WTSD, W$SD, WWSF, per-position
breakdown, most common mistakes, best/worst starting hands, cumulative
graph, and a leak list with target ranges (6-max or full-ring targets,
picked from the table size you play most).

History tab: every hand with cards, result and review summary; click to
replay with the full action log and all hole cards.

## Layout

    trainer/cards.py     card ints, 7-card evaluator (564k evals/s), Monte Carlo equity
    trainer/ranges.py    range notation parser + preflop charts + spot classifier
    trainer/game.py      NLHE engine: blinds, min-raise, side pots, showdown
    trainer/bots.py      TAG / LAG / Fish / Maniac / Nit opponents
    trainer/analysis.py  per-hand review, aggregate stats, leak detector
    trainer/db.py        SQLite (hands, seats, actions, raw JSON, review)
    trainer/server.py    stdlib HTTP server + JSON API
    trainer/sim.py       headless simulation (bot plays hero) for testing
    trainer/test_cards.py evaluator verification vs brute force
    static/              UI

## Tests

    python3 -m trainer.test_cards     # evaluator vs brute force + equity sanity
    python3 -m trainer.sim 500 tag    # 500 hands headless, prints stats

## Opponents

Five styles over one decision procedure ([trainer/bots.py](trainer/bots.py)).
Bots read a spot the way a player does, then pick a line with
style-specific frequencies and noisy, round-number sizing:

- **Hand tier vs board**: air / weak (bottom pair, ace-high, overcards) /
  medium (second pair, top pair weak kicker) / top pair good kicker or
  overpair / two pair+ / near-nuts (sets, nut flush, full house). Draws:
  flush, open-ended, gutshot, combo, missed draws on the river.
- **Texture**: dry vs wet (two-tone, monotone, connected), high-card boards,
  paired boards, scare cards on the turn.
- **Position and initiative**: c-bet / barrel / give up as aggressor; check
  to the raiser, check-raise, float in position, stab when checked to,
  donk (fish), slowplay monsters on dry boards, pot-control medium hands,
  thin value on the river, bluff with missed draws.
- **Bet size faced** and stack-to-pot ratio: fold to big bets without a
  strong hand, commit when short, call small bets light.
- **Preflop**: charts scaled per style, plus limps, over-limps, limp-traps
  (nit/fish with AA–QQ), squeezes, style-specific open and 3-bet sizes,
  min-raises from fish, shoves from maniacs.
- **Reads**: a shared table memory tracks every player's VPIP, PFR and
  aggression (and the hero's 3-bet, fold-to-c-bet, showdown rates). Bots
  bluff a folder more, value-bet a station thinner, call down a maniac
  lighter, respect a nit's bets, defend wider vs a frequent 3-bettor.
  Settings tab shows what the table has noticed about you.

Simulated 8-max, 3000 hands (bb/100): maniac −44, fish −16, TAG ≈ 0,
nit +19, LAG +35 at a table with two fish: the money flows the way it
does in real games.

## Design notes (what was borrowed)

- Evaluator: Cactus Kev / treys idea (bit tricks + lookup tables), but a
  direct 7-card routine instead of 21 five-card subsets: ~2x faster in Python.
- Storage schema follows PyPoker's hand / seat / action split so hands can
  be queried with SQL; raw JSON is kept alongside so nothing is lost.
- Stats definitions (VPIP, PFR, 3-bet, c-bet...) follow the usual
  tracker conventions (PokerTracker / HM / PyPoker).

## Play on your phone

The UI fits a phone screen (stacked table, big tap targets, no hotkey hints on touch screens). Three ways to get it there:

1. **Same Wi-Fi as this Mac** (full-speed server, same hand database):
   ```bash
   sh run.sh --host 0.0.0.0
   ```
   The terminal prints `On your phone (same Wi-Fi): http://192.168.x.x:8787`; the same address shows in Settings → "Play on your phone". Open it in the phone's browser. If macOS asks whether Python may accept incoming connections, allow it. Only phones on your network can reach it; stop the server to close it. The `poker-trainer-lan` entry in `.claude/launch.json` starts this variant from the app.
2. **Single file on Android**: send `dist/PokerTrainer.html` to the phone and open it from Files or Downloads; Chrome runs it like on a desktop, hands stay in Chrome's storage.
3. **Hosted link for any phone, including iPhone**: https://nzalevskiy06-rgb.github.io/poker-trainer/ (GitHub Pages serves `docs/index.html`, which `build_standalone.py` writes alongside `dist/PokerTrainer.html`; push to `main` to update it). iPhone cannot run a local HTML file directly, so this or option 1 is the iPhone route. Safari → Share → "Add to Home Screen" makes it a full-screen app icon.

After a hand ends on a phone, tap the result banner to jump to the review; the ▲ button in the tab bar jumps back to the table.

## Share it as one file

```bash
python3 build_standalone.py
```

Produces `dist/PokerTrainer.html` (about 160 KB). Send that single file (AirDrop, Messages, email, Drive); nothing else is needed. Rebuild it after any code change.

What the recipient does: double-click the file. It opens in their browser (Chrome, Firefox, Safari, Edge; macOS, Windows, Linux). The first open downloads the Python runtime (Pyodide, about 15 MB) from a CDN, so it needs an internet connection that one time; the browser caches it afterwards. The whole engine (rules, bots, grading, SQLite storage) then runs inside the page. Same bots, same charts, same math as the server version. No Python install, no terminal, no "unidentified developer" warning.

Where the hands go: the browser's own storage (IndexedDB) for local files. Opening the same file in the same browser later shows the same history and stats. Settings tab → **Save database file** downloads `poker_hands.sqlite`; **Load database file…** restores it, also on another computer or in another browser. If a browser refuses storage for local files, the Settings tab says so and the hands live only until the tab closes, so save the database file before closing.

Move hands between the two versions: the saved `.sqlite` file is the same format the server uses, so `python3 -m trainer.server --db poker_hands.sqlite` opens a friend's hands in the full app, and `hands.sqlite` from this folder can be loaded into the single-file build.

Speed: a hand review (Monte Carlo equities) takes about a second in the browser instead of a fraction of one.
