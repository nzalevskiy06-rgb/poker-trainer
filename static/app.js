/* Poker Trainer front-end: renders server state, sends actions, shows reviews/stats. */
(() => {
  const $ = (s) => document.querySelector(s);
  const SUIT = { s: "♠", h: "♥", d: "♦", c: "♣" };
  let S = null;             // current state
  let busy = false;
  let autoTimer = null;
  let sizingBB = 0;         // current raise-to amount (bb)
  let presets = [];
  let statsDirty = true;

  // ------------------------------------------------------------ helpers
  const bb = (chips) => chips / (S ? S.bb : 100);
  const fmt = (x, d = 1) => (Math.round(x * 10 ** d) / 10 ** d).toString();
  const sign = (x) => (x > 0 ? "+" : "") + fmt(x, 1);
  const api = async (path, body) => {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json();
    if (j.error) { logLine("⚠ " + j.error); }
    return j;
  };
  const cardEl = (c, small) => {
    const d = document.createElement("div");
    if (!c || c === "??") { d.className = "card back" + (small ? " sm" : ""); d.textContent = "?"; return d; }
    const suit = c[1];
    d.className = "card " + suit + (small ? " sm" : "");
    d.innerHTML = `<span>${c[0] === "T" ? "10" : c[0]}${SUIT[suit]}</span>`;
    return d;
  };
  const mini = (cards) => `<span class="minicards">${(cards || []).map(c => `<span class="mc ${c[1]}">${c[0] === "T" ? "10" : c[0]}${SUIT[c[1]]}</span>`).join("")}</span>`;
  const cardsFromInts = (ints) => ints.map(i => "23456789TJQKA"[i >> 2] + "cdhs"[i & 3]);
  const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const download = (blob, name) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000); };
  const logLine = (html) => { const l = $("#log"); l.insertAdjacentHTML("beforeend", `<div>${html}</div>`); l.scrollTop = l.scrollHeight; };

  // ------------------------------------------------------------ render
  function render(st) {
    S = st;
    $("#handno").textContent = st.hand_no;
    $("#sess-hands").textContent = st.session.hands;
    const sn = $("#sess-net"); sn.textContent = sign(st.session.net_bb); sn.className = "num " + (st.session.net_bb >= 0 ? "pos" : "neg");
    $("#hph").textContent = st.session.hands_per_hour;
    $("#total").textContent = st.session.total_hands;
    const ss = st.session;
    $("#stackinfo").classList.toggle("hidden", ss.mode !== "cash");
    if (ss.mode === "cash") {
      $("#stack").textContent = fmt(bb(st.seats[0].stack), 1);
      $("#buyins").textContent = (ss.buyins > 1 || ss.topups ? `(${ss.buyins} buy-in${ss.buyins > 1 ? "s" : ""}${ss.topups ? `, ${ss.topups} top-up${ss.topups > 1 ? "s" : ""}` : ""})` : "");
      $("#btn-topup").classList.toggle("hidden", !ss.can_topup);
    }

    // board + pot
    const board = $("#board"); board.innerHTML = "";
    st.board.forEach(c => board.appendChild(cardEl(c)));
    for (let i = st.board.length; i < 5; i++) { const ph = document.createElement("div"); ph.className = "card"; ph.style.opacity = ".08"; board.appendChild(ph); }
    $("#pot").textContent = `Pot ${fmt(bb(st.pot), 1)} bb`;

    // seats
    const n = st.seats.length;
    const wrap = $("#seats"); wrap.innerHTML = "";
    const W = $("#table").clientWidth || 800, H = $("#table").clientHeight || 400;
    const scale = Math.max(0.6, Math.min(1, W / 760));
    const halfW = ((n >= 7 ? 56 : 66) + 4) * scale, halfH = 72 * scale;
    const xr = Math.min(41, (W / 2 - halfW) / W * 100), yr = Math.min(36, (H / 2 - halfH) / H * 100 + 8);
    st.seats.forEach((s, i) => {
      const ang = Math.PI / 2 + (2 * Math.PI * i) / n;
      const x = 50 + xr * Math.cos(ang), y = 50 + yr * Math.sin(ang);
      const el = document.createElement("div");
      el.className = "seat" + (n >= 7 ? " compact" : "") + (s.is_hero ? " hero" : "") + (s.folded ? " folded" : "") + (st.to_act === i && !st.over ? " toact" : "") + (st.over && st.winners.includes(i) ? " winner" : "");
      el.style.left = x + "%"; el.style.top = y + "%";
      if (scale < 1) el.style.transform = `translate(-50%,-50%) scale(${scale.toFixed(2)})`;
      const net = st.over ? (s.won - s.invested) : null;
      el.innerHTML = `<div class="box">
        <span class="pos ${i === st.button ? "btn" : ""}">${i === st.button ? "D · " : ""}${s.position}</span>
        ${net !== null && net !== 0 ? `<span class="net ${net > 0 ? "pos" : "neg"}">${sign(bb(net))}</span>` : ""}
        <div class="name">${s.name}</div>
        <div class="style">${st.styles && st.styles[s.style] ? st.styles[s.style].label : s.style}</div>
        <div class="stack">${fmt(bb(s.stack), 1)} bb${s.allin ? " · ALL-IN" : ""}</div>
        <div class="cards"></div>
        <div class="handname">${s.hand_name || ""}</div></div>`;
      const cs = el.querySelector(".cards");
      (s.cards || []).forEach(c => cs.appendChild(cardEl(c, true)));
      wrap.appendChild(el);
      if (s.street_invested > 0 && !st.over) {
        const b = document.createElement("div");
        b.className = "bet";
        b.style.left = (50 + 24 * Math.cos(ang)) + "%"; b.style.top = (50 + 17 * Math.sin(ang)) + "%";
        b.textContent = fmt(bb(s.street_invested), 1);
        wrap.appendChild(b);
      }
    });

    // actions
    const legal = st.legal;
    const over = st.over;
    $("#btn-fold").disabled = over || !legal;
    $("#btn-check").disabled = over || !legal;
    $("#btn-raise").disabled = over || !legal || !legal.raise;
    $("#btn-next").classList.toggle("hidden", !over);
    $("#sizing").style.visibility = (over || !legal || !legal.raise) ? "hidden" : "visible";
    if (legal && !over) {
      $("#btn-check").innerHTML = legal.call ? `Call ${fmt(bb(legal.call_amount), 1)} <kbd>C</kbd>` : `Check <kbd>C</kbd>`;
      $("#btn-fold").innerHTML = legal.call ? `Fold <kbd>F</kbd>` : `Fold <kbd>F</kbd>`;
      if (legal.raise) setupSizing(legal);
    }

    // banner / result
    const banner = $("#banner");
    if (over && st.result) {
      const r = st.result;
      const hero = r.seats[0];
      const winners = r.winners.map(i => r.seats[i]);
      const how = winners.map(w => `${w.name}${w.hand_name ? " · " + w.hand_name : ""}`).join(", ");
      banner.innerHTML = `<div class="big ${hero.net_bb >= 0 ? "num pos" : "num neg"}">${sign(hero.net_bb)} bb</div><div>${st.showdown ? "Showdown: " : ""}${how} win${winners.length > 1 ? "" : "s"}</div><div class="tap mobile-only">Tap for review ↓</div>`;
      banner.classList.remove("hidden");
    } else banner.classList.add("hidden");

    // log
    renderLog(st);
    if (over && st.review) { renderReview(st.review, st.hand_id); statsDirty = true; if ($("#tab-stats").classList.contains("on")) loadStats(); if ($("#tab-history").classList.contains("on")) loadHistory(); }
    if (over && $("#autodeal").checked) {
      clearTimeout(autoTimer);
      autoTimer = setTimeout(next, parseInt($("#delay").value || "0", 10));
    }
  }

  let lastLogged = { hand: -1, n: 0, street: null };
  function renderLog(st) {
    if (st.hand_no !== lastLogged.hand) {
      $("#log").innerHTML = ""; lastLogged = { hand: st.hand_no, n: 0, street: null };
      (st.notices || []).forEach(t => logLine(`<span class="notice">${esc(t)}</span>`));
      logLine(`<span class="st">— Hand #${st.hand_no} · you are ${st.seats[0].position}${st.session.mode === "cash" ? ` · stack ${fmt(bb(st.seats[0].stack), 1)} bb` : ""} —</span>`);
    }
    const acts = st.last_actions.filter(a => a.n >= lastLogged.n);
    acts.forEach(a => {
      if (a.street !== lastLogged.street && a.n > 0 && a.street !== "preflop") { logLine(`<span class="st">${a.street.toUpperCase()}: ${st.board.slice(0, a.street === "flop" ? 3 : a.street === "turn" ? 4 : 5).join(" ")}</span>`); }
      lastLogged.street = a.street;
      if (a.forced) { lastLogged.n = a.n + 1; return; }
      const who = a.seat === 0 ? "<b>You</b>" : a.name;
      let txt = a.type;
      if (a.type === "call") txt = `calls ${fmt(bb(a.amount), 1)}`;
      else if (a.type === "bet") txt = `bets ${fmt(bb(a.to), 1)}`;
      else if (a.type === "raise") txt = `raises to ${fmt(bb(a.to), 1)}`;
      else if (a.type === "fold") txt = "folds"; else if (a.type === "check") txt = "checks";
      logLine(`${who} ${txt}`);
      lastLogged.n = a.n + 1;
    });
  }

  // ------------------------------------------------------------ sizing
  function setupSizing(legal) {
    const hero = S.seats[0];
    const pot = S.pot, tc = legal.call_amount;
    const lo = bb(legal.min_raise_to), hi = bb(legal.max_raise_to);
    const inv = bb(hero.street_invested);
    const potAfterCall = bb(pot + tc);
    const toFor = (frac) => inv + bb(tc) + frac * potAfterCall;
    if (S.street === "preflop") {
      const limpers = S.last_actions.filter(a => a.street === "preflop" && a.type === "call" && !a.forced).length;
      if (S.current_bet <= S.bb) {
        presets = [["2bb", 2], ["2.5bb", 2.5 + limpers], ["3bb", 3 + limpers], ["4bb", 4 + limpers], ["All-in", hi]];
        sizingBB = hero.position === "SB" ? 3 : 2.5 + limpers;
      } else {
        const cb = bb(S.current_bet);
        const oop = hero.position === "SB" || hero.position === "BB";
        presets = [["2.5x", cb * 2.5], ["3x", cb * 3], ["3.5x", cb * 3.5], ["4x", cb * 4], ["All-in", hi]];
        sizingBB = cb * (oop ? 3.5 : 3);
      }
    } else if (tc === 0) {
      presets = [["33%", toFor(0.33)], ["50%", toFor(0.5)], ["66%", toFor(0.66)], ["Pot", toFor(1)], ["All-in", hi]];
      sizingBB = toFor(0.66);
    } else {
      const cb = bb(S.current_bet);
      presets = [["2.2x", cb * 2.2], ["2.7x", cb * 2.7], ["Pot", toFor(1)], ["1.5 pot", toFor(1.5)], ["All-in", hi]];
      sizingBB = cb * 2.7;
    }
    presets = presets.map(([k, v]) => [k, clampSize(v, lo, hi)]);
    sizingBB = clampSize(sizingBB, lo, hi);
    const p = $("#presets"); p.innerHTML = "";
    presets.forEach(([k, v], i) => { const b = document.createElement("button"); b.textContent = `${k} (${fmt(v, 1)})`; b.innerHTML += `<kbd>${i + 1}</kbd>`; b.onclick = () => { setSize(v); raise(); }; p.appendChild(b); });
    const sl = $("#slider"); sl.min = lo; sl.max = hi; sl.step = 0.5;
    const am = $("#amount"); am.min = lo; am.max = hi;
    setSize(sizingBB);
  }
  const clampSize = (v, lo, hi) => Math.min(hi, Math.max(lo, Math.round(v * 2) / 2));
  function setSize(v) {
    if (!S || !S.legal || !S.legal.raise) return;
    const lo = bb(S.legal.min_raise_to), hi = bb(S.legal.max_raise_to);
    sizingBB = clampSize(v, lo, hi);
    $("#slider").value = sizingBB; $("#amount").value = sizingBB;
    $("#raise-amt").textContent = fmt(sizingBB, 1) + " bb";
    $("#btn-raise").firstChild.textContent = (S.current_bet === 0 ? "Bet " : "Raise to ");
    [...$("#presets").children].forEach((b, i) => b.classList.toggle("on", Math.abs(presets[i][1] - sizingBB) < 0.01));
  }
  $("#slider").oninput = (e) => setSize(parseFloat(e.target.value));
  $("#amount").onchange = (e) => setSize(parseFloat(e.target.value));

  // ------------------------------------------------------------ actions
  async function act(kind, to) {
    if (busy || !S || S.over || !S.legal) return;
    busy = true;
    try { render(await api("/api/act", { action: kind, to: Math.round((to || 0) * S.bb) })); } finally { busy = false; }
  }
  const fold = () => act("fold");
  const check = () => act(S && S.legal && S.legal.call ? "call" : "check");
  const raise = () => act("raise", sizingBB);
  async function next() {
    clearTimeout(autoTimer);
    if (busy || !S || !S.over) return;
    busy = true;
    try { render(await api("/api/next", {})); } finally { busy = false; }
  }
  async function topup() {
    if (busy || !S || !S.over || !S.session.can_topup) return;
    busy = true;
    try { const st = await api("/api/topup", {}); (st.notices || []).forEach(t => logLine(`<span class="notice">${esc(t)}</span>`)); render(st); } finally { busy = false; }
  }
  $("#btn-fold").onclick = fold; $("#btn-check").onclick = check; $("#btn-raise").onclick = raise; $("#btn-next").onclick = next; $("#btn-topup").onclick = topup;
  $("#autodeal").onchange = () => { if (S && S.over && $("#autodeal").checked) next(); };

  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") { if (e.key === "Enter") { e.target.blur(); raise(); } return; }
    const k = e.key.toLowerCase();
    if (k === "f") fold();
    else if (k === "c") check();
    else if (k === "r" || k === "enter") raise();
    else if (k === " " || k === "n") { e.preventDefault(); next(); }
    else if (k === "a") { $("#autodeal").checked = !$("#autodeal").checked; $("#autodeal").onchange(); }
    else if (k === "t") topup();
    else if (/^[1-5]$/.test(k)) { const p = presets[parseInt(k, 10) - 1]; if (p && S && !S.over) { setSize(p[1]); raise(); } }
    else if (k === "m") setSize(S && S.legal ? bb(S.legal.min_raise_to) : 0);
    else if (k === "p") setSize(S && S.legal ? bb(S.seats[0].street_invested + S.legal.call_amount) + bb(S.pot + S.legal.call_amount) : 0);
    else if (k === "i") setSize(1e9);
    else if (k === "arrowup") { e.preventDefault(); setSize(sizingBB + 1); }
    else if (k === "arrowdown") { e.preventDefault(); setSize(sizingBB - 1); }
    else if (k === "s") showTab("stats"); else if (k === "h") showTab("history"); else if (k === "v") showTab("review");
    else if (k === "?") $("#help").classList.toggle("hidden");
  });
  $("#btn-help").onclick = () => $("#help").classList.toggle("hidden");
  $("#banner").onclick = () => $("#panel").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#btn-totable").onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
  $("#help-close").onclick = () => $("#help").classList.add("hidden");
  $("#help").onclick = (e) => { if (e.target.id === "help") $("#help").classList.add("hidden"); };

  // ------------------------------------------------------------ tabs
  function showTab(name) {
    document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + name));
    if (name === "stats") loadStats();
    if (name === "history") loadHistory();
    if (name === "settings") renderSettings();
  }
  document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));

  // ------------------------------------------------------------ review
  function decisionHTML(d) {
    const choice = d.chosen === "raise" ? (d.street !== "preflop" && d.pot_bb && !d.to_call_bb ? `bet ${d.to_bb}bb` : `raise to ${d.to_bb}bb`) : d.chosen;
    const rec = d.recommended ? `<span class="arrow">→ chart:</span> ${d.recommended}` : "";
    const eq = d.eq_known !== undefined ? `<div class="eq">${d.made} · equity ${Math.round(d.eq_known * 100)}% vs actual hands, ${Math.round(d.eq_random * 100)}% vs random${d.pot_odds ? ` · pot odds ${Math.round(d.pot_odds * 100)}%` : ""}</div>` : "";
    const math = d.math && d.math.length ? `<div class="math"><div class="mh">Math</div>${d.math.map(l => `<div>${esc(l)}</div>`).join("")}</div>` : "";
    return `<div class="dec ${d.verdict}">
      <div class="top"><span><b>${d.street}</b> ${d.board ? mini(d.board.split(" ")) : ""}</span><span>pot ${d.pot_bb}bb${d.to_call_bb ? ` · to call ${d.to_call_bb}bb` : ""} · ${d.n_in_hand} players</span></div>
      <div class="choice"><span class="badge ${d.verdict}">${d.verdict}</span> &nbsp;<b>${choice}</b> ${rec}</div>
      <div class="text">${d.text}${d.chart ? ` <span class="muted">(${d.chart})</span>` : ""}</div>${eq}${math}</div>`;
  }
  function renderReview(rv, handId, extra) {
    const net = rv.net_bb;
    $("#tab-review").innerHTML = `
      <div class="rv-head"><span class="hand">${rv.hand} <span class="muted">${rv.position}</span></span><span class="num ${net >= 0 ? "pos" : "neg"}" style="font-size:18px;font-weight:700">${sign(net)} bb</span></div>
      <div class="summary ${rv.n_mistakes ? "bad" : "good"}">${handId ? `<span class="muted">#${handId} · </span>` : ""}${rv.summary}${rv.n_minor ? ` <span class="muted">· ${rv.n_minor} minor</span>` : ""}</div>
      ${extra || ""}
      ${rv.decisions.length ? rv.decisions.map(decisionHTML).join("") : '<p class="muted">No decisions (hand ended before you acted).</p>'}
      ${rv.decisions.length ? '<p class="muted" style="font-size:11.5px">Each decision shows the full calculation. <a href="#" id="gloss-link">What do pot odds, EV, outs, MDF mean?</a></p>' : ""}`;
    const gl = $("#gloss-link"); if (gl) gl.onclick = (e) => { e.preventDefault(); $("#help").classList.remove("hidden"); $("#glossary").scrollIntoView(); };
  }

  // ------------------------------------------------------------ stats
  const LABELS = { vpip: "VPIP %", pfr: "PFR %", three_bet: "3-bet %", fold_to_3bet: "Fold to 3-bet %", ats: "Steal %", cbet: "Flop c-bet %", fold_to_cbet: "Fold to c-bet %", af: "Aggression", wtsd: "WTSD %", wsd: "W$SD %", wwsf: "WWSF %", bb_per_100: "bb / 100", mistakes_per_100: "Mistakes / 100" };
  async function loadStats() {
    if (!statsDirty && $("#tab-stats").innerHTML) return;
    const s = await api("/api/stats");
    statsDirty = false;
    if (!s.hands) { $("#tab-stats").innerHTML = '<p class="muted">No hands yet.</p>'; return; }
    const T = s.targets || {};
    const TARGETS = Object.fromEntries(Object.entries(T).filter(([k, v]) => Array.isArray(v)).map(([k, v]) => [k, `${v[0]}–${v[1]}`]));
    const tiles = ["bb_per_100", "vpip", "pfr", "three_bet", "fold_to_3bet", "ats", "cbet", "fold_to_cbet", "af", "wtsd", "wsd", "wwsf"].map(k =>
      `<div class="tile"><div class="k">${LABELS[k]}</div><div class="v ${k === "bb_per_100" ? (s[k] >= 0 ? "num pos" : "num neg") : ""}">${s[k] === null || s[k] === undefined ? "–" : s[k]}</div><div class="t">${TARGETS[k] ? "target " + TARGETS[k] : `${s.hands} hands`}</div></div>`).join("");
    const leaks = s.leaks.map(l => `<div class="leak ${l.level}">${l.stat ? `<b>${l.stat} ${l.value}</b> <span class="muted">(target ${l.target})</span><br>` : ""}${l.text}</div>`).join("");
    const pos = Object.entries(s.positions).map(([p, v]) => `<tr><td>${p}</td><td>${v.hands}</td><td>${v.vpip}</td><td>${v.pfr}</td><td class="num ${v.net_bb >= 0 ? "pos" : "neg"}">${sign(v.net_bb)}</td><td>${v.bb_per_100}</td></tr>`).join("");
    const mistakes = s.top_mistakes.length ? s.top_mistakes.map(([t, c]) => `<tr><td>${t}</td><td>${c}</td></tr>`).join("") : "<tr><td class='muted'>none</td><td></td></tr>";
    const hands = (arr) => arr.map(([h, n, net]) => `<tr><td>${h}</td><td>${n}</td><td class="num ${net >= 0 ? "pos" : "neg"}">${sign(net)}</td></tr>`).join("");
    $("#tab-stats").innerHTML = `
      <h3>${s.hands} hands · ${sign(s.net_bb)} bb · ${s.mistakes_per_100} mistakes/100 · targets: ${T.label || ""}</h3>
      ${chartSVG(s.cumulative)}
      ${s.coach ? `<h3>Coach: how a good player exploits you</h3><div class="coach"><div class="prof">You play like: <b>${esc(s.coach.profile)}</b></div>
        ${s.coach.vs_you.map(t => `<div class="vs">${esc(t)}</div>`).join("")}
        ${s.coach.fixes.length ? `<div class="fixh">Fixes, in order</div>${s.coach.fixes.map((t, i) => `<div class="fix"><b>${i + 1}.</b> ${esc(t)}</div>`).join("")}` : ""}</div>` : ""}
      <h3>Leaks</h3>${leaks}
      <h3>Key stats</h3><div class="grid">${tiles}</div>
      <h3>By position</h3><table class="t"><tr><th>Pos</th><th>Hands</th><th>VPIP</th><th>PFR</th><th>Net bb</th><th>bb/100</th></tr>${pos}</table>
      <h3>Most common mistakes</h3><table class="t"><tr><th>Type</th><th>Count</th></tr>${mistakes}</table>
      <div class="grid" style="grid-template-columns:1fr 1fr;margin-top:12px">
        <div><h3>Best hands</h3><table class="t"><tr><th>Hand</th><th>#</th><th>Net</th></tr>${hands(s.best_hands)}</table></div>
        <div><h3>Worst hands</h3><table class="t"><tr><th>Hand</th><th>#</th><th>Net</th></tr>${hands(s.worst_hands)}</table></div>
      </div>`;
  }
  function chartSVG(cum) {
    if (!cum || cum.length < 2) return "";
    const W = 390, H = 120, pad = 6;
    const min = Math.min(0, ...cum), max = Math.max(0, ...cum);
    const x = (i) => pad + (i / (cum.length - 1)) * (W - 2 * pad);
    const y = (v) => H - pad - ((v - min) / (max - min || 1)) * (H - 2 * pad);
    const pts = cum.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const last = cum[cum.length - 1];
    return `<svg class="chart" viewBox="0 0 ${W} ${H}"><line x1="${pad}" y1="${y(0)}" x2="${W - pad}" y2="${y(0)}" stroke="#2a3040"/><polyline fill="none" stroke="${last >= 0 ? "#3ccf74" : "#f05d5d"}" stroke-width="2" points="${pts}"/><text x="${W - pad}" y="${y(last) - 4}" fill="#cfd6e4" font-size="11" text-anchor="end">${sign(last)} bb</text></svg>`;
  }

  // ------------------------------------------------------------ history
  async function loadHistory() {
    const hs = await api("/api/hands?limit=200");
    if (!hs.length) { $("#tab-history").innerHTML = '<p class="muted">No hands yet.</p>'; return; }
    $("#tab-history").innerHTML = `<div class="hrow" style="cursor:default;color:var(--muted);font-size:11px"><span>#</span><span>Hand</span><span>Review</span><span style="text-align:right">Net bb</span><span></span></div>` +
      hs.map(h => `<div class="hrow" data-id="${h.id}"><span class="muted">${h.id}</span><span>${mini(h.hero_cards.split(" "))}</span><span><span class="pos">${h.hero_position}</span> <span class="sum">${h.summary}</span></span><span class="num ${h.net_bb >= 0 ? "pos" : "neg"}" style="text-align:right">${sign(h.net_bb)}</span><span class="dot ${h.mistakes ? "bad" : ""}"></span></div>`).join("");
    document.querySelectorAll("#tab-history .hrow[data-id]").forEach(r => r.onclick = () => openHand(parseInt(r.dataset.id, 10)));
  }
  async function openHand(id) {
    const h = await api("/api/hand/" + id);
    const raw = h.raw;
    const board = cardsFromInts(raw.board);
    let log = "", street = null;
    raw.actions.forEach(a => {
      if (a.street !== street) { street = a.street; const nb = street === "flop" ? 3 : street === "turn" ? 4 : street === "river" ? 5 : 0; log += `<div class="st">${street.toUpperCase()}${nb ? " " + board.slice(0, nb).join(" ") : ""}</div>`; }
      const seat = raw.seats[a.seat];
      const who = seat.is_hero ? `<span class="me">You</span>` : seat.name;
      const amt = a.type === "call" ? ` ${fmt(a.amount / raw.bb, 1)}` : (a.type === "bet" || a.type === "raise") ? ` to ${fmt(a.to / raw.bb, 1)}` : (a.forced ? ` ${fmt(a.amount / raw.bb, 1)}` : "");
      log += `<div>${who} (${seat.position}) ${a.type}${amt}</div>`;
    });
    const seats = raw.seats.map(s => `<tr><td>${s.is_hero ? "<b>You</b>" : s.name} <span class="muted">${s.position}</span></td><td>${mini(cardsFromInts(s.cards))}</td><td>${s.folded ? '<span class="muted">folded</span>' : (s.hand_name || "")}</td><td class="num ${s.net >= 0 ? "pos" : "neg"}">${sign(s.net / raw.bb)}</td></tr>`).join("");
    const extra = `<table class="t"><tr><th>Seat</th><th>Cards</th><th>Result</th><th>Net</th></tr>${seats}</table><div class="actlog">${log}</div><h3>Decisions</h3>`;
    renderReview(h.review, id, extra);
    showTab("review");
  }

  // ------------------------------------------------------------ my hands (single-file build: encrypted snapshot of the owner's hands)
  function myHandsHTML() {
    const PT = window.PT || {}, snap = PT.snapshot;
    if (!snap) return `<div class="muted">No hand snapshot is published with this copy.</div>`;
    const status = PT.hasKey && PT.hasKey() ? `<div>Key saved on this device. ${PT.lastSync ? esc(PT.lastSync) : "Synced."}</div><div class="set" style="margin-top:6px"><button id="mh-sync" class="mini">Sync again</button><button id="mh-forget" class="mini">Forget key on this device</button></div>`
      : `<div>Enter the owner's key to pull them into this browser (merged with whatever is here).</div><div class="set" style="margin-top:6px"><input type="text" id="mh-key" placeholder="key" autocomplete="off" style="width:200px;font:inherit;background:#0f1218;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 8px"><button id="mh-unlock" class="mini">Unlock</button></div>`;
    return `<div>Snapshot published with this page: <b>${snap.hands} hands</b>, built ${esc((snap.built || "").slice(0, 16).replace("T", " "))}.</div>${status}${PT.lastError ? `<div style="color:var(--major);margin-top:4px">${esc(PT.lastError)}</div>` : ""}`;
  }
  function wireMyHands() {
    const PT = window.PT || {};
    const refresh = async () => { statsDirty = true; render(await api("/api/state")); renderSettings(); };
    const un = $("#mh-unlock"); if (un) un.onclick = async () => { un.disabled = true; try { const r = await PT.unlock($("#mh-key").value.trim()); logLine(`<span class="notice">Merged ${r.added} of your hands from the snapshot.</span>`); } catch (e) { PT.lastError = e.message; } await refresh(); };
    const sy = $("#mh-sync"); if (sy) sy.onclick = async () => { sy.disabled = true; try { const r = await PT.sync(true); logLine(`<span class="notice">Sync: ${r.added} hands added.</span>`); } catch (e) { PT.lastError = e.message; } await refresh(); };
    const fg = $("#mh-forget"); if (fg) fg.onclick = async () => { PT.forgetKey(); await refresh(); };
  }

  // ------------------------------------------------------------ settings
  const openKnobs = {};
  const fmtKnob = (v) => (Math.round(v * 100) / 100).toString();
  function renderSettings() {
    const cfg = S.cfg, styles = S.styles, knobs = S.knobs || [], defaults = S.style_defaults || {}, tpresets = S.table_presets || {};
    const botCfg = (i) => { const b = S.cfg.bots[i - 1]; return typeof b === "string" ? { style: b, params: {} } : (b || { style: "tag", params: {} }); };  // reads S.cfg live: sliders update it without re-rendering
    const opt = (sel) => Object.entries(styles).map(([k, v]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${v.label}</option>`).join("");
    const bots = [];
    for (let i = 1; i < cfg.players; i++) {
      const b = botCfg(i), d = defaults[b.style] || {}, tuned = Object.keys(b.params || {}).length;
      const sliders = knobs.map(k => { const v = b.params && b.params[k.key] !== undefined ? b.params[k.key] : d[k.key]; return `<div class="knob" title="${esc(k.hint)}"><label>${k.label}</label><input type="range" data-seat="${i}" data-key="${k.key}" min="${k.min}" max="${k.max}" step="${k.step}" value="${v}"><span class="kv">${fmtKnob(v)}</span></div>`; }).join("");
      bots.push(`<div class="set"><label>Seat ${i}</label><select class="bot" data-seat="${i}">${opt(b.style)}</select><button class="mini knobtoggle" data-seat="${i}">${openKnobs[i] ? "▾" : "▸"} tune${tuned ? " •" : ""}</button><span class="muted" style="font-size:11px">${esc(styles[b.style].desc.split(":")[0].split(".")[0])}</span></div>
        ${openKnobs[i] ? `<div class="knobs" data-seat="${i}">${sliders}<button class="mini knobreset" data-seat="${i}">reset to ${styles[b.style].label} defaults</button></div>` : ""}`);
    }
    const presetBtns = Object.entries(tpresets).map(([k, p]) => `<button class="mini tpreset" data-k="${k}" title="${esc(p.desc || "")}">${esc(p.label)}</button>`).join("");
    const guide = `<details class="guide"><summary>Player types: what they do and how to beat them</summary>${Object.entries(styles).map(([k, v]) => `<div class="gt"><b>${esc(v.label)}</b> · ${esc(v.desc)}<div class="ex">How to beat them: ${esc(v.exploit)}</div></div>`).join("")}</details>`;
    $("#tab-settings").innerHTML = `
      <h3>Table</h3>
      <div class="set"><label>Players</label><select id="cfg-players">${[2, 3, 4, 5, 6, 7, 8].map(n => `<option ${n === cfg.players ? "selected" : ""}>${n}</option>`).join("")}</select></div>
      <div class="set"><label>Mode</label><select id="cfg-mode" style="width:auto">
        <option value="practice" ${cfg.mode === "practice" ? "selected" : ""}>Practice – everyone restarts at full stack each hand</option>
        <option value="cash" ${cfg.mode === "cash" ? "selected" : ""}>Cash game – stacks carry over, rebuy when busted</option></select></div>
      <div class="set"><label>${cfg.mode === "cash" ? "Buy-in (bb)" : "Stack (bb)"}</label><input type="number" id="cfg-stack" value="${cfg.stack_bb}" min="10" max="500"></div>
      ${cfg.mode === "cash" ? '<p class="muted" style="font-size:12px;margin:-4px 0 10px">Your stack carries from hand to hand. Bust → automatic rebuy. Below buy-in between hands → <b>Top up</b> (T). Bots rebuy when under 20 bb.</p>' : ""}
      <div class="set"><label>Reveal all cards at end</label><input type="checkbox" id="cfg-reveal" ${cfg.reveal_all ? "checked" : ""}></div>
      <h3>Opponents</h3>
      <div class="presets-row">${presetBtns}</div>
      <div id="bots">${bots.join("")}</div>
      <p class="muted" style="font-size:12px">"tune" opens sliders for that seat: make a station that never folds, a student who 3-bets everything, a fish who bluffs rivers. The dot marks a tuned seat.</p>
      ${guide}
      <h3>What the table has noticed about you</h3>
      <div class="read">${(S.read && S.read.labels ? S.read.labels : []).map(t => `<div>· ${esc(t)}</div>`).join("")}
        ${S.read && S.read.hands >= 8 ? `<div class="muted" style="margin-top:4px">${S.read.hands} hands watched · VPIP ${Math.round(S.read.vpip * 100)}% · PFR ${Math.round(S.read.pfr * 100)}% · 3-bet ${Math.round(S.read.three_bet * 100)}% · fold to c-bet ${Math.round(S.read.fold_cbet * 100)}% · WTSD ${Math.round(S.read.wtsd * 100)}%</div>` : ""}</div>
      <p class="muted" style="font-size:12px">Bots adapt: they bluff a folder more, value-bet a caller thinner, defend wider against a frequent 3-bettor, and call down a maniac lighter. They also read each other. Resets with a new table.</p>
      <button id="cfg-apply">Start new table</button>
      ${window.PT_STANDALONE ? `<h3>My hands (owner only)</h3><div class="read" id="myhands">${myHandsHTML()}</div>` : ""}
      ${S.lan_urls && S.lan_urls.length ? `<h3>Play on your phone</h3><p class="muted" style="font-size:12px">Same Wi-Fi: open ${S.lan_urls.map(u => `<b style="color:var(--text)">${esc(u)}</b>`).join(" or ")} in the phone's browser. Same table, same hand database as here.</p>` : ""}
      <h3>Data</h3>
      <div class="set"><button id="cfg-export">Export all hands (JSON)</button><button id="cfg-clear" class="danger">Delete all stored hands</button></div>
      ${window.PT_STANDALONE ? `<p class="muted" style="font-size:12px">Single-file build: hands are stored ${window.PT.persistent ? "in this browser's storage (same file in the same browser → same hands)" : "<b>only until this tab closes</b> (browser storage unavailable here)"}. Save the database file to keep a copy or move it to another computer.</p>
      <div class="set"><button id="cfg-savedb">Save database file</button><button id="cfg-loaddb">Load database file…</button><input type="file" id="cfg-loadfile" accept=".sqlite,.sqlite3,.db" class="hidden"></div>` : ""}`;
    $("#cfg-players").onchange = () => { const n = parseInt($("#cfg-players").value, 10); S.cfg = { ...S.cfg, players: n }; renderSettings(); };
    const setBot = (i, b) => { const list = [...S.cfg.bots]; while (list.length < i) list.push({ style: "tag", params: {} }); list[i - 1] = b; S.cfg = { ...S.cfg, bots: list }; };
    document.querySelectorAll("#bots select.bot").forEach(sel => sel.onchange = () => { setBot(+sel.dataset.seat, { style: sel.value, params: {} }); renderSettings(); });
    document.querySelectorAll("#bots .knobtoggle").forEach(b => b.onclick = () => { openKnobs[b.dataset.seat] = !openKnobs[b.dataset.seat]; renderSettings(); });
    document.querySelectorAll("#bots .knobreset").forEach(b => b.onclick = () => { const i = +b.dataset.seat; setBot(i, { style: botCfg(i).style, params: {} }); renderSettings(); });
    document.querySelectorAll("#bots .knobs input[type=range]").forEach(r => r.oninput = () => { const i = +r.dataset.seat, b = botCfg(i); const params = { ...(b.params || {}) }; params[r.dataset.key] = parseFloat(r.value); setBot(i, { style: b.style, params }); r.nextElementSibling.textContent = fmtKnob(parseFloat(r.value)); });
    document.querySelectorAll(".tpreset").forEach(b => b.onclick = () => { const p = tpresets[b.dataset.k]; S.cfg = { ...S.cfg, players: 8, bots: p.bots.map(st => ({ style: st, params: {} })) }; renderSettings(); });
    $("#cfg-mode").onchange = () => { S.cfg = { ...S.cfg, mode: $("#cfg-mode").value, stack_bb: parseInt($("#cfg-stack").value, 10) || S.cfg.stack_bb }; renderSettings(); };
    $("#cfg-apply").onclick = async () => {
      const players = parseInt($("#cfg-players").value, 10);
      const body = { players, stack_bb: parseInt($("#cfg-stack").value, 10), mode: $("#cfg-mode").value, reveal_all: $("#cfg-reveal").checked, bots: Array.from({ length: players - 1 }, (_, j) => botCfg(j + 1)) };
      render(await api("/api/new_table", body)); showTab("review");
    };
    $("#cfg-clear").onclick = async () => { if (confirm("Delete ALL stored hands? This cannot be undone.")) { await api("/api/clear", {}); statsDirty = true; render(await api("/api/state")); } };
    $("#cfg-export").onclick = async () => { const r = await fetch("/api/export"); download(await r.blob(), "poker_hands.json"); };
    if (window.PT_STANDALONE) {
      $("#cfg-savedb").onclick = async () => download(await window.PT.saveDB(), "poker_hands.sqlite");
      $("#cfg-loaddb").onclick = () => $("#cfg-loadfile").click();
      wireMyHands();
      $("#cfg-loadfile").onchange = async (e) => {
        const f = e.target.files[0]; e.target.value = "";
        if (!f || !confirm(`Replace the current hand database with "${f.name}"? Current hands are lost unless you saved them first.`)) return;
        try { await window.PT.loadDB(await f.arrayBuffer()); statsDirty = true; const st = await api("/api/state"); render(st); renderSettings(); logLine(`<span class="notice">Loaded ${esc(f.name)}: ${st.session.total_hands} hands. New table started.</span>`); }
        catch (err) { alert("Could not load: " + err.message); }
      };
    }
  }

  // ------------------------------------------------------------ boot
  window.addEventListener("resize", () => S && render(S));
  api("/api/state").then(render);
})();
