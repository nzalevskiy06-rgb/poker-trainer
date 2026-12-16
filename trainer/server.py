"""Zero-dependency HTTP server (stdlib only). Serves the UI and a JSON API.

    python -m trainer.server [--port 8787] [--db hands.sqlite]
"""
import argparse
import json
import os
import random
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from .game import Game, Seat
from .bots import Bot, STYLES, STYLE_INFO, KNOBS, TableMemory, clean_overrides
from .analysis import review_hand, aggregate, hand_flags
from .db import DB

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
# Ready-made line-ups (7 bots for an 8-handed table; shorter tables take the first seats).
TABLE_PRESETS = {
    "live12": {"label": "Live 1/1–1/2 mix", "desc": "Typical low-stakes live table: a fish, a calling station, an old man coffee, a student, a regular, a gambler, a nit.",
               "bots": ["fish", "station", "omc", "theory", "tag", "gambler", "nit"]},
    "students": {"label": "University game", "desc": "Mostly math students who know the theory, one nit, one fish.",
                 "bots": ["theory", "theory", "lag", "tag", "theory", "nit", "fish"]},
    "soft": {"label": "Soft home game", "desc": "Fish, stations, a gambler, an OMC: practise pure value betting.",
             "bots": ["fish", "station", "gambler", "omc", "fish", "station", "fish"]},
    "tough": {"label": "Tough regs", "desc": "Students and regulars only: practise not getting exploited.",
              "bots": ["theory", "tag", "lag", "theory", "tag", "lag", "nit"]},
    "online": {"label": "Online mix", "desc": "The original line-up: TAG, LAG, fish, maniac, nit.",
               "bots": ["tag", "lag", "fish", "maniac", "nit", "tag", "fish"]},
}
DEFAULT_CFG = {
    "players": 8,
    "stack_bb": 100,
    # each bot: a style key, or {"style": key, "params": {knob: value}} (knobs in bots.KNOBS)
    "bots": list(TABLE_PRESETS["live12"]["bots"]),
    # practice: everyone restarts at stack_bb every hand.
    # cash: stacks carry over; hero auto-rebuys when busted, can top up between hands; short bots rebuy.
    "mode": "practice",
    "reveal_all": True,
}
BOT_REBUY_BELOW_BB = 20


class App:
    def __init__(self, db_path):
        self.db = DB(db_path)
        self.lock = threading.Lock()
        self.cfg = dict(DEFAULT_CFG)
        self.rng = random.Random()
        self.game = None
        self.last_review = None
        self.last_hand_id = None
        self.session_start = time.time()
        self.session_hands = 0
        self.session_net = 0
        self.lan_urls = []  # set by main() when serving on all interfaces
        self.new_table(self.cfg)

    # ------------------------------------------------------------ table
    def new_table(self, cfg):
        c = dict(DEFAULT_CFG)
        c.update({k: v for k, v in cfg.items() if k in DEFAULT_CFG})
        if "mode" not in cfg and "reset_stacks" in cfg:  # legacy key
            c["mode"] = "practice" if cfg["reset_stacks"] else "cash"
        if c["mode"] not in ("practice", "cash"):
            c["mode"] = "practice"
        n = max(2, min(8, int(c["players"])))
        stack = int(c["stack_bb"]) * 100
        bots = []
        for b in list(c["bots"]):
            if isinstance(b, str):
                b = {"style": b}
            if not isinstance(b, dict):
                continue
            st = b.get("style") if b.get("style") in STYLES else "tag"
            bots.append({"style": st, "params": clean_overrides(b.get("params"))})
        while len(bots) < n - 1:
            bots.append({"style": "tag", "params": {}})
        self.memory = TableMemory()  # what the new table has seen of you: nothing yet
        seats = [Seat(0, "You", stack, is_hero=True)]
        for i in range(1, n):
            b = bots[i - 1]
            seats.append(Seat(i, f"{STYLES[b['style']]['label']} {i}", stack,
                              bot=Bot(b["style"], self.rng, memory=self.memory, overrides=b["params"])))
        self.cfg = c
        self.cfg["players"] = n
        self.cfg["bots"] = bots[: n - 1]
        self.game = Game(seats, bb=100, rng=self.rng)
        self.session_start = time.time()
        self.session_hands = 0
        self.session_net = 0
        self.session_buyins = 1
        self.session_topups = 0
        self.notices = []
        self.last_review = None
        self.last_hand_id = None
        self._deal()

    def _buyin(self):
        return int(self.cfg["stack_bb"]) * 100

    def _deal(self):
        g = self.game
        buyin = self._buyin()
        self.notices = []
        if self.cfg["mode"] == "practice":
            g.new_hand(reset_stacks=buyin)
        else:
            for s in g.seats:
                if s.is_hero:
                    if s.stack < g.bb:  # busted: automatic rebuy
                        s.stack += buyin
                        self.session_buyins += 1
                        self.notices.append(f"You busted. Rebuy #{self.session_buyins - 1}: +{buyin // g.bb} bb")
                elif s.stack < g.bb * BOT_REBUY_BELOW_BB:
                    s.stack = buyin
                    self.notices.append(f"{s.name} rebuys to {buyin // g.bb} bb")
            g.new_hand()
        if g.over:  # everyone folded to hero's blind before acting (rare: all-in blinds)
            self._finish()

    def topup(self):
        g = self.game
        if not g.over:
            raise ValueError("top up between hands only")
        if self.cfg["mode"] != "cash":
            raise ValueError("top up only in cash game mode")
        hero = g.seats[0]
        add = self._buyin() - hero.stack
        if add <= 0:
            raise ValueError("stack already at or above buy-in")
        hero.stack += add
        self.session_topups += 1
        self.notices = [f"Topped up +{add / g.bb:.1f} bb to {hero.stack / g.bb:.1f} bb"]
        return self.state()

    def _finish(self):
        rec = self.game.record
        self.last_review = review_hand(rec)
        self.last_hand_id = self.db.save_hand(rec, self.last_review)
        self.memory.observe(hand_flags(rec), rec)
        hero = rec["seats"][0]
        self.session_hands += 1
        self.session_net += hero["net"]

    # ------------------------------------------------------------ api
    def act(self, kind, to):
        g = self.game
        if g.over:
            raise ValueError("hand is over, deal next")
        if g.to_act != 0:
            raise ValueError("not your turn")
        kind, to = g.act(0, kind, int(to or 0)) if False else (kind, to)
        # record intent then apply (act() normalizes illegal choices)
        legal = g.legal_actions(g.seats[0])
        if kind == "fold" and legal["check"]:
            kind = "check"
        if kind == "raise" and not legal["raise"]:
            kind = "call" if legal["call"] else "check"
        if kind == "raise":
            to = int(max(legal["min_raise_to"], min(legal["max_raise_to"], int(to or 0))))
        g.record_hero_choice(kind, to if kind == "raise" else None)
        g.act(0, kind, to)
        if g.over:
            self._finish()
        return self.state()

    def next_hand(self):
        if not self.game.over:
            raise ValueError("hand still in progress")
        self._deal()
        return self.state()

    def state(self):
        g = self.game
        st = g.state(reveal_all=self.cfg["reveal_all"])
        st["cfg"] = self.cfg
        st["styles"] = {k: {"label": v["label"], **STYLE_INFO[k]} for k, v in STYLES.items()}
        st["knobs"] = KNOBS
        st["style_defaults"] = {k: {kn["key"]: v[kn["key"]] for kn in KNOBS} for k, v in STYLES.items()}
        st["table_presets"] = TABLE_PRESETS
        st["review"] = self.last_review if g.over else None
        st["hand_id"] = self.last_hand_id if g.over else None
        elapsed = max(1.0, time.time() - self.session_start)
        hero = g.seats[0]
        st["session"] = {
            "hands": self.session_hands, "net_bb": round(self.session_net / g.bb, 1),
            "hands_per_hour": round(self.session_hands / elapsed * 3600),
            "total_hands": self.db.count(),
            "mode": self.cfg["mode"], "stack_bb": round(hero.stack / g.bb, 1),
            "buyin_bb": int(self.cfg["stack_bb"]), "buyins": self.session_buyins, "topups": self.session_topups,
            "can_topup": bool(g.over and self.cfg["mode"] == "cash" and hero.stack < self._buyin()),
        }
        st["notices"] = list(self.notices)
        st["lan_urls"] = self.lan_urls
        st["read"] = {"labels": self.memory.labels(), **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.memory.read().items()}}
        if g.over and g.record:
            st["result"] = {
                "hero_net_bb": round(g.record["seats"][0]["net"] / g.bb, 2),
                "winners": g.record["winners"],
                "board": st["board"],
                "seats": [{"idx": s["idx"], "name": s["name"], "net_bb": round(s["net"] / g.bb, 2),
                           "hand_name": s["hand_name"], "folded": s["folded"],
                           "cards": [__import__("trainer.cards", fromlist=["card_str"]).card_str(c) for c in s["cards"]]}
                          for s in g.record["seats"]],
            }
        return st

    def stats(self):
        return aggregate((rec, rv) for _, rec, rv in self.db.all_raw())


def dispatch(app, method, url, body=None):
    """Pure JSON API router, shared by the HTTP server and the single-file browser
    build (where Python runs in the page via Pyodide and JS calls this directly).

    url: path with optional query string. body: dict or JSON text (POST).
    Returns (status, payload); payload is JSON-serialisable.
    """
    u = urlparse(url)
    q = parse_qs(u.query)
    path = u.path
    if isinstance(body, (str, bytes)):
        body = json.loads(body or "{}")
    body = body or {}
    try:
        if method == "GET":
            if path == "/api/state":
                with app.lock:
                    return 200, app.state()
            if path == "/api/stats":
                return 200, app.stats()
            if path == "/api/hands":
                return 200, app.db.list_hands(int(q.get("limit", ["100"])[0]), int(q.get("offset", ["0"])[0]))
            if path.startswith("/api/hand/"):
                h = app.db.get_hand(int(path.rsplit("/", 1)[1]))
                if h and any("math" not in d for d in h["review"].get("decisions", [])):
                    h["review"] = review_hand(h["raw"])  # stored before math explanations existed
                    app.db.update_review(h["id"], h["review"])
                return (200, h) if h else (404, {"error": "not found"})
            if path == "/api/export":
                return 200, [{"id": i, "hand": r, "review": rv} for i, r, rv in app.db.all_raw()]
            return 404, {"error": "not found"}
        if method == "POST":
            with app.lock:
                if path == "/api/act":
                    return 200, app.act(body.get("action"), body.get("to", 0))
                if path == "/api/next":
                    return 200, app.next_hand()
                if path == "/api/topup":
                    return 200, app.topup()
                if path == "/api/new_table":
                    app.new_table(body)
                    return 200, app.state()
                if path == "/api/clear":
                    app.db.clear()
                    return 200, {"ok": True}
            return 404, {"error": "unknown endpoint"}
        return 405, {"error": "method not allowed"}
    except ValueError as e:
        return 400, {"error": str(e)}
    except Exception as e:  # noqa
        import traceback
        traceback.print_exc()
        return 500, {"error": str(e)}


def dispatch_text(app, method, url, body_text=""):
    """dispatch() for the browser build: returns '<3-digit status><json>' as one string,
    which crosses the Python/JS boundary without proxy objects."""
    code, payload = dispatch(app, method, url, body_text)
    return "%03d%s" % (code, json.dumps(payload))


class Handler(BaseHTTPRequestHandler):
    app: App = None

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200, extra_headers=()):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        fp = os.path.normpath(os.path.join(STATIC, path.lstrip("/")))
        if not fp.startswith(STATIC) or not os.path.isfile(fp):
            self.send_error(404)
            return
        ctype = {"html": "text/html", "js": "application/javascript", "css": "text/css"}.get(fp.rsplit(".", 1)[-1], "application/octet-stream")
        with open(fp, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path)
        code, payload = dispatch(self.app, "GET", self.path)
        extra = [("Content-Disposition", "attachment; filename=poker_hands.json")] if u.path == "/api/export" and code == 200 else []
        return self._json(payload, code, extra)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(body or b"{}")
        except ValueError as e:
            return self._json({"error": f"bad JSON: {e}"}, 400)
        code, payload = dispatch(self.app, "POST", self.path, body)
        return self._json(payload, code)


def lan_ips():
    """This machine's IPv4 addresses, most likely home-network one first.
    Reads the interface list (ifconfig / ip); falls back to a UDP route probe (sends nothing)."""
    import re
    import subprocess
    import socket
    ips = []
    for cmd in (["ifconfig"], ["ip", "-4", "-o", "addr"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        ips = re.findall(r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", out)
        if ips:
            break
    if not ips:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
                sk.connect(("10.255.255.255", 1))
                ips = [sk.getsockname()[0]]
        except OSError:
            return []

    def rank(ip):
        a, b = (int(x) for x in ip.split(".")[:2])
        if ip.startswith("192.168.") or a == 10 or (a == 172 and 16 <= b <= 31):
            return 0  # home / office network
        if a == 100 and 64 <= b <= 127:
            return 2  # VPN (Tailscale-style) range: reachable only by VPN peers
        return 1

    seen, out = set(), []
    for ip in ips:
        if ip.startswith(("127.", "169.254.")) or ip in seen:
            continue
        seen.add(ip)
        out.append(ip)
    return sorted(out, key=rank)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to allow phones on the same Wi-Fi")
    ap.add_argument("--db", default=os.path.join(os.path.dirname(STATIC), "hands.sqlite"))
    a = ap.parse_args()
    Handler.app = App(a.db)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Poker trainer: http://127.0.0.1:{a.port}  (db: {a.db})")
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        Handler.app.lan_urls = [f"http://{ip}:{a.port}" for ip in lan_ips()]
        for u in Handler.app.lan_urls:
            print(f"On your phone (same Wi-Fi): {u}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
