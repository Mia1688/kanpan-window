// 蛛網（網格）策略：參數、網格預覽、回測、自動執行監控
(() => {
  const K = window.KP, { $, $$, fmt, fmtInt, signedInt, cls, esc, isNum } = K;
  const PROD = window.KP_MODE === "prod";
  const f = $("#sp-f"), E = n => f.elements[n];
  let kind = "fut", product = "MXF", days = 0;
  let preview = null, lastBT = null, state = null, liveBars = null, liveBarsAt = 0, busy = false;

  // ---------------------------------------------------------------- 表單
  function setKind(k) {
    kind = k;
    $$("#sp-kind a").forEach(a => a.classList.toggle("on", a.dataset.kind === k));
    $$("[data-for]", f).forEach(el => el.classList.toggle("hidden", el.dataset.for !== k));
    $("#sp-unit").textContent = k === "fut" ? "（口）" : "（張）";
    const both = E("mode").querySelector('option[value="both"]');
    both.disabled = k !== "fut";
    if (k !== "fut") E("mode").value = "long";
    E("step").value = k === "fut" ? 50 : 1;
    E("symbol").value = ""; E("center").value = "";
    E("symbol").placeholder = k === "fut" ? "合約代號（自動帶近月）" : "股票代號，如 2881";
    syncMode();
    if (k === "fut") fillPrice();
    else schedulePreview();
  }
  function syncMode() {
    const both = E("mode").value === "both";
    E("levelsUp").disabled = !both;
    if (!both) E("levelsUp").value = 0;
    else if (+E("levelsUp").value === 0) E("levelsUp").value = E("levelsDown").value;
  }
  function params() {
    return {
      kind, symbol: E("symbol").value.trim().toUpperCase(),
      account: kind === "fut" ? E("account").value : E("accountStock").value,
      center: E("center").value, step: E("step").value, levelsDown: E("levelsDown").value, levelsUp: E("levelsUp").value,
      qty: E("qty").value, mode: E("mode").value, stopLow: E("stopLow").value, stopHigh: E("stopHigh").value,
    };
  }
  function setParams(p) {
    setKind(p.kind);
    for (const k of ["symbol", "center", "step", "levelsDown", "levelsUp", "qty", "mode", "stopLow", "stopHigh"]) {
      if (p[k] != null && E(k)) E(k).value = p[k];
    }
    syncMode();
  }

  async function fillPrice() {
    try {
      let info;
      if (kind === "fut") {
        const sym = E("symbol").value.trim().toUpperCase();
        info = await K.get(`/api/fut/info?${sym ? "symbol=" + encodeURIComponent(sym) : "product=" + product}`);
        E("symbol").value = info.symbol;
      } else {
        const sym = E("symbol").value.trim().toUpperCase();
        if (!sym) return K.toast("請輸入股票代號", "err");
        info = await K.get(`/api/stock/info?symbol=${encodeURIComponent(sym)}`);
      }
      const last = info.quote?.last;
      if (isNum(last)) E("center").value = last;
      schedulePreview(true);
    } catch (e) { K.toast(e.message, "err"); }
  }

  // ---------------------------------------------------------------- 預覽
  let pvTimer;
  function schedulePreview(withBars = false) {
    clearTimeout(pvTimer);
    pvTimer = setTimeout(() => doPreview(withBars), 500);
  }
  async function doPreview(withBars) {
    const p = params();
    if (!p.symbol || !p.center) { $("#sp-hint").textContent = "請輸入代號與中心價（可按「帶入現價」）"; return; }
    try {
      preview = await K.post("/api/spider/preview", { params: p });
      renderHint();
      if (withBars || !lastBT || lastBT.params.symbol !== preview.params.symbol) await loadTodayBars();
      drawAll();
    } catch (e) { $("#sp-hint").innerHTML = `<span class="down">${esc(e.message)}</span>`; }
  }
  async function loadTodayBars() {
    try {
      const r = await K.post("/api/spider/backtest", { params: params(), days: 0 });
      liveBars = r.bars; liveBarsAt = Date.now();
    } catch { liveBars = null; }
  }
  function renderHint() {
    const q = preview.params, lv = preview.levels;
    const lows = lv.map(l => Math.min(l.entry, l.exit)), highs = lv.map(l => Math.max(l.entry, l.exit));
    const unit = q.kind === "fut" ? "口" : "張";
    let capital = "";
    if (q.kind === "stock") {
      const need = lv.filter(l => l.side === "Buy").reduce((s, l) => s + l.entry * 1000 * q.qty, 0);
      capital = ` · 全部買進約需 <b>${fmtInt(need)}</b> 元`;
    } else capital = " · 保證金依期貨商規定";
    $("#sp-hint").innerHTML = `網格 ${lv.length} 層（${fmt(Math.min(...lows), q.kind === "fut" ? 0 : 2)} ~ ${fmt(Math.max(...highs), q.kind === "fut" ? 0 : 2)}）`
      + ` · 每格 ${q.qty} ${unit} · 每次來回毛利 <b class="up">${fmtInt(preview.perTrip)}</b> 元（未扣費稅）${capital}`;
  }

  // ---------------------------------------------------------------- 回測
  async function runBacktest() {
    if (busy) return;
    busy = true; $("#sp-bt").disabled = true; $("#sp-bt").textContent = "回測中…";
    try {
      lastBT = await K.post("/api/spider/backtest", { params: params(), days });
      preview = { params: lastBT.params, levels: lastBT.levels, perTrip: lastBT.stats.perTrip };
      renderHint(); drawAll(); renderBTLog();
    } catch (e) { K.toast("✘ " + e.message, "err"); }
    finally { busy = false; $("#sp-bt").disabled = false; $("#sp-bt").textContent = "回測"; }
  }
  function renderBTLog() {
    if (!lastBT || isRunning()) return;
    const tr = lastBT.trades.slice().reverse().slice(0, 150);
    $("#sp-log").innerHTML = tr.length ? tr.map(t => `<li><span class="t">${esc(t.t.slice(5, 16).replace("T", " "))}</span>
      <b class="${t.side === "Buy" ? "up" : "down"}">${t.side === "Buy" ? "買" : "賣"}</b> ${esc(t.level)} @ ${fmt(t.price, preview.params.kind === "fut" ? 0 : 2)}
      ${t.pnl != null ? `<span class="${cls(t.pnl)}">${signedInt(t.pnl)}</span>` : ""}</li>`).join("")
      : `<li class="muted small">回測期間沒有成交</li>`;
  }

  // ---------------------------------------------------------------- 圖表
  function drawAll() {
    const running = state && (state.status === "running" || isRunning());
    const levels = running ? state.levels : (preview?.levels || []);
    const q = running ? state.params : preview?.params;
    if (!q) return;
    const useBT = !running && lastBT && lastBT.params.symbol === q.symbol;
    const bars = useBT ? lastBT.bars : (liveBars || []);
    const trades = useBT ? lastBT.trades : [];
    $("#sp-chart-eyebrow").textContent = running ? "策略執行中" : useBT ? `回測結果 · ${lastBT.stats.timeframe}K` : "網格預覽 · 今日走勢";
    $("#sp-chart-title").textContent = `${q.symbol} · 中心 ${fmt(q.center, q.kind === "fut" ? 0 : 2)} · 間距 ${fmt(q.step, q.kind === "fut" ? 0 : 2)}`;
    drawChart($("#sp-chart"), bars, levels, trades, q, running ? state.last : null, running);
    if (running) renderLiveStats(); else if (useBT) renderBTStats(); else $("#sp-stats").innerHTML = "";
    drawEquity(useBT ? lastBT.equity : []);
  }

  function drawChart(svg, bars, levels, trades, q, last, running) {
    const W = 800, H = 380, R = 92, T = 12, B = 22, d = q.kind === "fut" ? 0 : 2;
    const vals = [q.center];
    bars.forEach(b => vals.push(b.h ?? b.c, b.l ?? b.c));
    levels.forEach(l => vals.push(l.entry, l.exit));
    if (q.stopLow) vals.push(q.stopLow);
    if (q.stopHigh) vals.push(q.stopHigh);
    if (isNum(last)) vals.push(last);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo) * .06 || 1; lo -= pad; hi += pad;
    const y = v => T + (hi - v) / (hi - lo) * (H - T - B);
    const n = Math.max(bars.length, 2), x = i => i / (n - 1) * (W - R);
    let s = "";
    // 背景蛛網：從右側中心價放射的細線
    const cy = y(q.center);
    for (let k = -6; k <= 6; k++) s += `<line class="web" x1="${W - R}" y1="${cy}" x2="0" y2="${cy + k * (H / 10)}"/>`;
    // 停損
    for (const [v, lb] of [[q.stopLow, "停損下限"], [q.stopHigh, "停損上限"]]) {
      if (!v) continue;
      s += `<line class="stop" x1="0" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="lbl stop-t" x="${W - R + 6}" y="${y(v) + 4}">${lb} ${fmt(v, d)}</text>`;
    }
    // 中心價
    s += `<line class="ctr" x1="0" x2="${W - R}" y1="${cy}" y2="${cy}"/><text class="lbl ctr-t" x="${W - R + 6}" y="${cy + 4}">中心 ${fmt(q.center, d)}</text>`;
    // 各層
    for (const l of levels) {
      const st = l.state || "idle", c = l.side === "Buy" ? "buy" : "sell";
      s += `<line class="ex ${c}" x1="0" x2="${W - R}" y1="${y(l.exit)}" y2="${y(l.exit)}"/>`;
      s += `<line class="lv ${c} st-${st}" x1="0" x2="${W - R}" y1="${y(l.entry)}" y2="${y(l.entry)}"/>`;
      s += `<text class="lbl ${c}" x="${W - R + 6}" y="${y(l.entry) + 4}">${l.id} ${fmt(l.entry, d)}${running ? " " + (l.stateText || "") : ""}</text>`;
    }
    // 價格線
    if (bars.length > 1) {
      s += `<polyline class="px" points="${bars.map((b, i) => `${x(i).toFixed(1)},${y(b.c).toFixed(1)}`).join(" ")}"/>`;
      s += `<text class="axis" x="2" y="${H - 6}">${esc((bars[0].t || "").slice(5, 16).replace("T", " "))}</text>`;
      s += `<text class="axis" x="${W - R - 2}" y="${H - 6}" text-anchor="end">${esc((bars[bars.length - 1].t || "").slice(5, 16).replace("T", " "))}</text>`;
    } else {
      s += `<text class="nodata" x="${(W - R) / 2}" y="${H / 2}" text-anchor="middle">按「帶入現價」或「回測」載入走勢</text>`;
    }
    // 成交標記
    if (trades.length && bars.length > 1) {
      const ts = bars.map(b => b.t);
      const idx = t => { let a = 0, b2 = ts.length - 1; while (a < b2) { const m = (a + b2) >> 1; if (ts[m] < t) a = m + 1; else b2 = m; } return a; };
      for (const t of trades.slice(-300)) {
        const X = x(idx(t.t)), Y = y(t.price);
        s += t.side === "Buy"
          ? `<path class="mk buy" d="M${X},${Y + 1} l-5,9 h10 z"/>`
          : `<path class="mk sell" d="M${X},${Y - 1} l-5,-9 h10 z"/>`;
      }
    }
    // 現價
    if (isNum(last)) s += `<circle class="last" cx="${W - R}" cy="${y(last)}" r="5"/><text class="lbl last-t" x="${W - R - 8}" y="${y(last) - 8}" text-anchor="end">現價 ${fmt(last, d)}</text>`;
    svg.innerHTML = s;
  }

  function drawEquity(eq) {
    const svg = $("#sp-eq");
    if (!eq || eq.length < 2) { svg.innerHTML = ""; svg.style.display = "none"; return; }
    svg.style.display = "";
    const W = 800, H = 90, v = eq.map(e => e.eq);
    let lo = Math.min(0, ...v), hi = Math.max(0, ...v); const sp = (hi - lo) || 1;
    const x = i => i / (v.length - 1) * W, y = a => 6 + (hi - a) / sp * (H - 12);
    const end = v[v.length - 1], col = end >= 0 ? "var(--up)" : "var(--down)";
    svg.innerHTML = `<line class="zero" x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}"/>
      <polyline points="${v.map((a, i) => `${x(i).toFixed(1)},${y(a).toFixed(1)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
      <text class="axis" x="4" y="14">損益曲線（含未實現、已扣費稅）</text>`;
  }

  const tile = (n, v, k = "") => `<div><dt>${n}</dt><dd class="${k}">${v}</dd></div>`;
  function renderBTStats() {
    const s = lastBT.stats;
    $("#sp-stats").innerHTML = `<dl class="stats">${tile("來回次數", fmtInt(s.roundTrips))}${tile("已實現", signedInt(s.realized), cls(s.realized))}
      ${tile("費用稅", fmtInt(s.fees))}${tile("未實現", signedInt(s.unrealized), cls(s.unrealized))}${tile("淨損益", signedInt(s.net), cls(s.net))}
      ${tile("最大回撤", fmtInt(s.maxDrawdown), "down")}${tile("最多持有", s.maxHeld + " 格")}${tile("期末持有", s.openLevels + " 格")}</dl>
      <div class="muted small">回測 ${esc(s.from.slice(0, 16).replace("T", " "))} ~ ${esc(s.to.slice(0, 16).replace("T", " "))} · ${s.bars} 根 ${esc(s.timeframe)}K
      ${s.stopped ? ` · <span class="down">於 ${esc(s.stopped.t.slice(5, 16).replace("T", " "))} 觸發停損</span>` : ""} · 以 K 線高低價模擬成交，實際成交可能不同</div>`;
  }
  function renderLiveStats() {
    const s = state;
    $("#sp-stats").innerHTML = `<dl class="stats">${tile("狀態", s.status === "running" ? (s.reason || "執行中") : "已停止")}
      ${tile("現價", fmt(s.last, s.params.kind === "fut" ? 0 : 2))}${tile("來回次數", fmtInt(s.trips))}${tile("已實現", signedInt(s.realized), cls(s.realized))}
      ${tile("費用稅", fmtInt(s.fees))}${tile("未實現", signedInt(s.unrealized), cls(s.unrealized))}${tile("淨損益", signedInt(s.net), cls(s.net))}
      ${tile("啟動", esc((s.started || "").slice(5, 16).replace("T", " ")))}</dl>`;
  }

  // ---------------------------------------------------------------- 執行狀態
  const isRunning = () => state && state.status === "running";
  function renderState() {
    const run = isRunning();
    const st = $("#sp-status");
    st.className = "sp-status " + (run ? "run" : state ? "stop" : "");
    st.textContent = run ? (state.reason || "● 執行中") : state ? `已停止${state.reason ? "：" + state.reason : ""}` : "未啟動";
    $("#spider-badge").classList.toggle("hidden", !run);
    $("#sp-start").classList.toggle("hidden", run);
    $("#sp-stop").classList.toggle("hidden", !run);
    $$("input, select", f).forEach(el => { if (!el.dataset.keep) el.disabled = run || (el.name === "levelsUp" && E("mode").value !== "both"); });
    const lv = state?.levels || [];
    $("#sp-lv-body").innerHTML = lv.length ? lv.map(l => `<tr>
      <td><b>${esc(l.id)}</b></td><td class="${l.side === "Buy" ? "up" : "down"}">${l.side === "Buy" ? "買進" : "賣出"}</td>
      <td class="num">${fmt(l.entry, state.params.kind === "fut" ? 0 : 2)}</td><td class="num">${fmt(l.exit, state.params.kind === "fut" ? 0 : 2)}</td>
      <td><span class="lvst ${l.state}">${esc(l.stateText)}</span></td><td class="num">${l.entryPx != null ? fmt(l.entryPx, state.params.kind === "fut" ? 0 : 2) : "—"}</td></tr>`).join("")
      : `<tr><td colspan="6" class="muted center">尚未啟動策略</td></tr>`;
    if (state?.log && (run || !lastBT)) {
      $("#sp-log").innerHTML = state.log.length ? state.log.map(e => `<li><span class="t">${esc(e.t)}</span> ${esc(e.msg)}</li>`).join("") : `<li class="muted small">—</li>`;
    }
  }
  let firstState = true;
  async function pollState() {
    try {
      state = await K.get("/api/spider/state");
      if (firstState && state?.params) { setParams(state.params); firstState = false; schedulePreview(true); }
      firstState = false;
      renderState();
      if (isRunning()) {
        if (K.current() === "spider" && Date.now() - liveBarsAt > 30000) await loadTodayBars();
        if (K.current() === "spider") drawAll();
      }
    } catch { }
  }

  // ---------------------------------------------------------------- 啟動 / 停止
  function confirmStart(q, pv) {
    return new Promise(resolve => {
      const m = $("#confirm");
      $("#cf-env").textContent = (PROD ? "⚠ 正式環境 · 自動下單" : "測試環境 · 自動下單");
      $("#cf-env").className = "modal-env " + (PROD ? "danger" : "warn");
      $("#cf-title").textContent = `啟動蛛網策略 ${q.symbol}`;
      const unit = q.kind === "fut" ? "口" : "張";
      const rows = [
        ["帳號", (f.querySelector(`select[name=${q.kind === "fut" ? "account" : "accountStock"}] option:checked`) || {}).textContent || q.account],
        ["方向", q.mode === "both" ? "雙向網格" : "做多網格"], ["中心價", q.center], ["間距", q.step],
        ["層數", `下 ${q.levelsDown} / 上 ${q.levelsUp}`], ["每格", `${q.qty} ${unit}`],
        ["最大部位", `${q.qty * (q.levelsDown + q.levelsUp)} ${unit}`],
        ["停損", `${q.stopLow || "—"} / ${q.stopHigh || "—"}`], ["每次來回", `約 ${fmtInt(pv.perTrip)} 元（未扣費稅）`],
        ["注意", "程式需保持開啟；停損只刪單不平倉"],
      ];
      $("#cf-list").innerHTML = rows.map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join("");
      const chk = $("#cf-check"), ok = $("#cf-ok"), cancel = $("#cf-cancel");
      $("#cf-check-wrap").style.display = PROD ? "" : "none";
      chk.checked = !PROD; ok.disabled = PROD; ok.className = "submit buy"; ok.textContent = "確認啟動";
      chk.onchange = () => ok.disabled = !chk.checked;
      m.classList.remove("hidden");
      const done = v => { m.classList.add("hidden"); ok.onclick = cancel.onclick = null; ok.textContent = "確認送出"; resolve(v); };
      ok.onclick = () => done(true); cancel.onclick = () => done(false);
    });
  }
  async function start() {
    try {
      const pv = await K.post("/api/spider/preview", { params: params() });
      if (!(await confirmStart(pv.params, pv))) return;
      state = await K.post("/api/spider/start", { params: params(), confirm: true });
      lastBT = null; K.toast("✔ 蛛網策略已啟動", "ok");
      renderState(); await loadTodayBars(); drawAll();
    } catch (e) { K.toast("✘ " + e.message, "err"); }
  }
  async function stop() {
    if (!confirm("確定停止策略？會刪除所有未成交的網格委託（已持有部位不會自動平倉）。")) return;
    try { state = await K.post("/api/spider/stop", {}); K.toast("策略已停止", "ok"); renderState(); drawAll(); }
    catch (e) { K.toast("✘ " + e.message, "err"); }
  }

  // ---------------------------------------------------------------- 綁定
  $$("#sp-kind a").forEach(a => a.addEventListener("click", () => { if (!isRunning()) setKind(a.dataset.kind); }));
  $$("#sp-prod a").forEach(a => a.addEventListener("click", () => {
    if (isRunning()) return;
    product = a.dataset.prod; $$("#sp-prod a").forEach(x => x.classList.toggle("on", x === a));
    E("symbol").value = ""; fillPrice();
  }));
  $$("#sp-days a").forEach(a => a.addEventListener("click", () => {
    days = +a.dataset.days; $$("#sp-days a").forEach(x => x.classList.toggle("on", x === a));
  }));
  $("#sp-px").addEventListener("click", fillPrice);
  E("symbol").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); fillPrice(); } });
  E("mode").addEventListener("change", () => { syncMode(); schedulePreview(); });
  f.addEventListener("input", e => { if (e.target.name !== "symbol") { lastBT = null; schedulePreview(); } });
  $("#sp-bt").addEventListener("click", runBacktest);
  $("#sp-start").addEventListener("click", start);
  $("#sp-stop").addEventListener("click", stop);

  K.onTab("spider", () => { if (!preview && !isRunning()) { if (kind === "fut" && !E("symbol").value) fillPrice(); } drawAll(); });
  setKind("fut"); syncMode();
  setInterval(pollState, 2000);
  pollState();
})();
