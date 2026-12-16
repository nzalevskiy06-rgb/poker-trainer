#!/usr/bin/env python3
"""Bundle the trainer into ONE shareable HTML file.

    python3 build_standalone.py            -> dist/PokerTrainer.html (+ docs/index.html for GitHub Pages)

The page downloads the Pyodide Python runtime (~15 MB, cached by the browser)
from a CDN on first open, runs the exact same Python engine (bots, rules,
grading, SQLite storage) inside the browser, and keeps the hand database in the
browser's persistent storage (IndexedDB). No install, no server, no terminal.
"""
import json
import os
import re

import gzip
import hashlib
import hmac
import subprocess
import sqlite3
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
PBKDF2_ITERS = 150000


def encrypt_snapshot(data, passphrase):
    """PTENC1 | salt(16) | iv(16) | hmac-sha256(32) | aes-256-cbc ciphertext.
    Key material: PBKDF2-HMAC-SHA256(passphrase, salt) -> 32 bytes AES key + 32 bytes HMAC key.
    AES via the openssl CLI (stdlib has no AES); the page decrypts with WebCrypto."""
    salt, iv = os.urandom(16), os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), salt, PBKDF2_ITERS, 64)
    ct = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-K", key[:32].hex(), "-iv", iv.hex()],
                        input=data, capture_output=True, check=True).stdout
    mac = hmac.new(key[32:], salt + iv + ct, hashlib.sha256).digest()
    return b"PTENC1" + salt + iv + mac + ct


def build_snapshot():
    """Encrypt the owner's hands.sqlite into docs/data/ so the hosted page can restore them
    for whoever holds the key (PT_HANDS_KEY env var or the .hands_key file, never committed)."""
    db = os.path.join(ROOT, "hands.sqlite")
    key_file = os.path.join(ROOT, ".hands_key")
    passphrase = os.environ.get("PT_HANDS_KEY") or (open(key_file).read().strip() if os.path.exists(key_file) else "")
    if not os.path.exists(db) or not passphrase:
        return None
    tmp = os.path.join(ROOT, "docs", "data", "_snapshot.sqlite")
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    if os.path.exists(tmp):
        os.remove(tmp)
    src = sqlite3.connect(db)
    src.execute("VACUUM INTO ?", (tmp,))
    n = src.execute("SELECT COUNT(*) FROM hands").fetchone()[0]
    src.close()
    with open(tmp, "rb") as f:
        raw = f.read()
    os.remove(tmp)
    blob = encrypt_snapshot(gzip.compress(raw, 6), passphrase)
    out = os.path.join(ROOT, "docs", "data", "hands.enc")
    with open(out, "wb") as f:
        f.write(blob)
    manifest = {"hands": n, "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "bytes": len(blob),
                "stamp": hashlib.sha256(blob).hexdigest()[:16], "iters": PBKDF2_ITERS}
    with open(os.path.join(ROOT, "docs", "data", "hands.json"), "w") as f:
        json.dump(manifest, f)
    return manifest

PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/"
PY_FILES = ["__init__.py", "cards.py", "ranges.py", "bots.py", "game.py", "analysis.py", "db.py", "server.py", "hand_order.json"]


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def js_json(obj):
    # valid JSON that is also safe inside a <script> block
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")


BOOT = r"""
<style>
#pt-boot{position:fixed;inset:0;background:#0f1218;color:#e6e9ef;display:flex;align-items:center;justify-content:center;z-index:1000;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
#pt-boot .box{text-align:center;max-width:460px;padding:24px}
#pt-boot .brand{font-size:28px;font-weight:700;margin-bottom:18px}
#pt-boot .msg{font-size:15px;margin-bottom:6px}
#pt-boot .sub{font-size:12.5px;color:#8b94a7;line-height:1.5}
#pt-boot .bar{height:4px;background:#1c2230;border-radius:2px;margin-top:18px;overflow:hidden}
#pt-boot .bar i{display:block;height:100%;width:30%;background:#3ccf74;border-radius:2px;animation:pt-slide 1.2s ease-in-out infinite}
@keyframes pt-slide{0%{margin-left:-30%}100%{margin-left:100%}}
#pt-boot.err .bar{display:none}#pt-boot.err .msg{color:#f05d5d}
</style>
<div id="pt-boot"><div class="box"><div class="brand">♠ Poker Trainer</div><div class="msg" id="pt-boot-msg">Starting…</div><div class="sub" id="pt-boot-sub"></div><div class="bar"><i></i></div></div></div>
<script>
(async () => {
  const PYODIDE_BASE = __PYODIDE__;
  const SRC = __SRC__;
  const APP_JS = __APP_JS__;
  const $m = document.getElementById("pt-boot-msg"), $s = document.getElementById("pt-boot-sub");
  const msg = (m, sub) => { $m.textContent = m; if (sub !== undefined) $s.textContent = sub; };
  const loadScript = (src) => new Promise((res, rej) => { const s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = () => rej(new Error("could not download " + src)); document.head.appendChild(s); });
  const syncFS = (py, populate) => new Promise((res, rej) => py.FS.syncfs(populate, (e) => e ? rej(e) : res()));
  window.PT_STANDALONE = true;
  try {
    msg("Downloading Python runtime…", "About 15 MB the first time; your browser caches it afterwards.");
    await loadScript(PYODIDE_BASE + "pyodide.js");
    const py = await loadPyodide({ indexURL: PYODIDE_BASE });
    msg("Loading database module…", "");
    await py.loadPackage("sqlite3");
    msg("Installing poker engine…", "");
    py.FS.mkdirTree("/app/trainer");
    for (const [name, text] of Object.entries(SRC)) py.FS.writeFile("/app/" + name, text);
    py.FS.mkdirTree("/data");
    let persistent = false;
    try { py.FS.mount(py.FS.filesystems.IDBFS, {}, "/data"); await syncFS(py, true); persistent = true; }
    catch (e) { console.warn("Persistent storage unavailable:", e); }
    msg("Opening hand database…");
    py.runPython(`
import sys
sys.path.insert(0, "/app")
from trainer.server import App, dispatch_text
app = App("/data/hands.sqlite")
def handle(method, url, body):
    return dispatch_text(app, method, url, body)
`);
    const handle = py.globals.get("handle");
    let syncTimer = null, syncing = Promise.resolve();
    const scheduleSync = () => {
      if (!persistent) return;
      clearTimeout(syncTimer);
      syncTimer = setTimeout(() => { syncing = syncFS(py, false).catch(e => console.warn("save failed", e)); }, 150);
    };
    const origFetch = window.fetch.bind(window);
    window.fetch = async (input, init = {}) => {
      const url = typeof input === "string" ? input : input.url;
      if (!url.startsWith("/api/")) return origFetch(input, init);
      const method = (init.method || "GET").toUpperCase();
      const out = handle(method, url, init.body || "");
      if (method === "POST") scheduleSync();
      return new Response(out.slice(3), { status: parseInt(out.slice(0, 3), 10), headers: { "Content-Type": "application/json" } });
    };
    // ---- owner's hands: encrypted snapshot published next to the page, unlocked by a key kept in this browser
    py.FS.mkdirTree("/tmp");
    const KEY_LS = "pt_hands_key", STAMP_LS = "pt_snapshot_stamp";
    const ls = { get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} }, del: (k) => { try { localStorage.removeItem(k); } catch (e) {} } };
    const hashKey = /^#key=(.+)$/.exec(location.hash || "");
    if (hashKey) { ls.set(KEY_LS, decodeURIComponent(hashKey[1])); history.replaceState(null, "", location.pathname + location.search); }
    let snapshot = null;
    try { const r = await origFetch("data/hands.json", { cache: "no-store" }); if (r.ok) snapshot = await r.json(); } catch (e) {}
    const decryptSnapshot = async (buf, pass, iters) => {
      const u8 = new Uint8Array(buf), magic = "PTENC1";
      for (let i = 0; i < magic.length; i++) if (u8[i] !== magic.charCodeAt(i)) throw new Error("snapshot file is damaged");
      const salt = u8.slice(6, 22), iv = u8.slice(22, 38), mac = u8.slice(38, 70), ct = u8.slice(70);
      const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveBits"]);
      const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iters || 150000 }, base, 512));
      const macKey = await crypto.subtle.importKey("raw", bits.slice(32), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
      const signed = new Uint8Array(32 + ct.length); signed.set(salt, 0); signed.set(iv, 16); signed.set(ct, 32);
      if (!await crypto.subtle.verify("HMAC", macKey, mac, signed)) throw new Error("wrong key");
      const aesKey = await crypto.subtle.importKey("raw", bits.slice(0, 32), { name: "AES-CBC" }, false, ["decrypt"]);
      const plain = await crypto.subtle.decrypt({ name: "AES-CBC", iv }, aesKey, ct);
      if (typeof DecompressionStream === "undefined") throw new Error("this browser is too old to unpack the snapshot");
      const stream = new Blob([plain]).stream().pipeThrough(new DecompressionStream("gzip"));
      return new Uint8Array(await new Response(stream).arrayBuffer());
    };
    const syncSnapshot = async (force) => {
      const key = ls.get(KEY_LS);
      if (!snapshot || !key) return { added: 0, skipped: true };
      if (!force && ls.get(STAMP_LS) === snapshot.stamp) return { added: 0, skipped: true };
      const r = await origFetch("data/hands.enc", { cache: "no-store" });
      if (!r.ok) throw new Error("could not download the snapshot");
      const bytes = await decryptSnapshot(await r.arrayBuffer(), key, snapshot.iters);
      py.FS.writeFile("/tmp/snapshot.sqlite", bytes);
      let added;
      try { added = py.runPython("app.db.merge_from('/tmp/snapshot.sqlite')"); } finally { try { py.FS.unlink("/tmp/snapshot.sqlite"); } catch (e) {} }
      ls.set(STAMP_LS, snapshot.stamp);
      scheduleSync();
      window.PT.lastSync = `Last sync added ${added} hands.`;
      window.PT.lastError = "";
      return { added };
    };
    window.PT = {
      persistent,
      snapshot, lastSync: "", lastError: "",
      hasKey: () => !!ls.get(KEY_LS),
      forgetKey: () => { ls.del(KEY_LS); ls.del(STAMP_LS); window.PT.lastSync = ""; },
      unlock: async (key) => { if (!key) throw new Error("enter the key"); ls.set(KEY_LS, key); ls.del(STAMP_LS); try { return await syncSnapshot(true); } catch (e) { ls.del(KEY_LS); throw e; } },
      sync: syncSnapshot,
      saveDB: async () => {
        await syncing;
        return new Blob([py.FS.readFile("/data/hands.sqlite")], { type: "application/vnd.sqlite3" });
      },
      loadDB: async (buf) => {
        const b = new Uint8Array(buf), magic = "SQLite format 3\u0000";
        for (let i = 0; i < magic.length; i++) if (b[i] !== magic.charCodeAt(i)) throw new Error("not an SQLite database file");
        py.runPython("app.db.conn.close()");
        py.FS.writeFile("/data/hands.sqlite", b);
        try { py.FS.unlink("/data/hands.sqlite-journal"); } catch (e) {}
        py.runPython('app = App("/data/hands.sqlite")');
        scheduleSync();
      },
    };
    window.addEventListener("pagehide", () => { if (persistent) py.FS.syncfs(false, () => {}); });
    window.addEventListener("hashchange", async () => {
      const m = /^#key=(.+)$/.exec(location.hash || "");
      if (!m) return;
      ls.set(KEY_LS, decodeURIComponent(m[1])); ls.del(STAMP_LS);
      history.replaceState(null, "", location.pathname + location.search);
      try { const r = await syncSnapshot(true); window.PT.lastSync = `Last sync added ${r.added} hands.`; } catch (e) { window.PT.lastError = "Could not restore hands: " + e.message; if (e.message === "wrong key") ls.del(KEY_LS); }
      location.reload();
    });
    if (snapshot && ls.get(KEY_LS)) {
      msg("Restoring your hands…", "");
      try { await syncSnapshot(false); } catch (e) { console.warn("snapshot", e); window.PT.lastError = "Could not restore hands: " + e.message; if (e.message === "wrong key") ls.del(KEY_LS); }
    }
    document.getElementById("pt-boot").remove();
    const s = document.createElement("script"); s.textContent = APP_JS; document.body.appendChild(s);
  } catch (e) {
    console.error(e);
    document.getElementById("pt-boot").classList.add("err");
    msg("Could not start.", (navigator.onLine === false ? "You are offline. " : "") +
      "The first launch needs an internet connection to download the Python runtime (about 15 MB). Connect and reload this page. Details: " + (e && e.message || e));
  }
})();
</script>
"""


def build():
    html = read("static", "index.html")
    css = read("static", "style.css")
    app_js = read("static", "app.js")
    src = {f"trainer/{name}": read("trainer", name) for name in PY_FILES}

    html = html.replace('<link rel="stylesheet" href="/style.css">', "<style>\n" + css.replace("</", "<\\/") + "\n</style>")
    boot = BOOT.replace("__PYODIDE__", json.dumps(PYODIDE)).replace("__SRC__", js_json(src)).replace("__APP_JS__", js_json(app_js))
    assert '<script src="/app.js"></script>' in html
    html = html.replace('<script src="/app.js"></script>', boot)
    html = html.replace("<title>Poker Trainer</title>", "<title>Poker Trainer</title>\n<!-- Single-file build. Open in any modern browser. Hands are stored in the browser; Settings → Save database file to keep a copy. -->")

    out_dir = os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "PokerTrainer.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    # same page as docs/index.html: GitHub Pages serves the repo's docs/ folder
    docs = os.path.join(ROOT, "docs")
    os.makedirs(docs, exist_ok=True)
    with open(os.path.join(docs, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    open(os.path.join(docs, ".nojekyll"), "w").close()
    return out


if __name__ == "__main__":
    out = build()
    print(f"{out}  ({os.path.getsize(out) / 1024:.0f} KB)")
    m = build_snapshot()
    if m:
        print(f"docs/data/hands.enc: {m['hands']} hands, {m['bytes'] / 1024:.0f} KB encrypted (key from .hands_key / PT_HANDS_KEY)")
    else:
        print("no hands snapshot (needs hands.sqlite and a key in .hands_key or PT_HANDS_KEY)")
