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

ROOT = os.path.dirname(os.path.abspath(__file__))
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
      syncTimer = setTimeout(() => { syncing = syncFS(py, false).catch(e => console.warn("save failed", e)); }, 250);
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
    window.PT = {
      persistent,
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
