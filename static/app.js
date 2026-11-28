(() => {
  const POLL_MS = 1000;
  const hms = ts => ts ? new Date(ts * 1000).toLocaleTimeString("zh-TW", { hour12: false, timeZone: "Asia/Taipei" }) : "—";
  const srcText = q => q ? `${q.src === "ws" ? "⚡ 即時推播" : "↻ REST 輪詢"} · 資料時間 ${hms(q.ts)}` : "—";
  let futSess = null;          // 使用者選擇的盤別；null = 跟隨目前時段
  let last = null;
  const prevPrice = {};

  const $ = (s, el = document) => el.querySelector(s);
  const fmt = (v, d = 2) => v == null || isNaN(v) ? "—" :
    Number(v).toLocaleString("zh-TW", { minimumFractionDigits: d, maximumFractionDigits: d });
  const fmtInt = v => v == null || isNaN(v) ? "—" : Math.round(v).toLocaleString("zh-TW");
  const signed = (v, d = 2) => v == null || isNaN(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + fmt(Math.abs(v), d);
  const signedInt = v => v == null || isNaN(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + fmtInt(Math.abs(v));
  const cls = v => v > 0 ? "up" : v < 0 ? "down" : "flat";
  const arrow = v => v > 0 ? "▲ " : v < 0 ? "▼ " : "";
  const priceDigits = p => p == null ? 2 : (p >= 1000 ? 0 : 2);

  // 時鐘（台北時間）
  setInterval(() => {
    $("#clock").textContent = new Date().toLocaleTimeString("zh-TW", { hour12: false, timeZone: "Asia/Taipei" });
  }, 500);

  // 期貨盤別切換
  document.querySelectorAll("#fut-seg a").forEach(a => a.addEventListener("click", () => {
    futSess = a.dataset.sess; if (last) renderFut(last);
  }));

  function setField(card, f, text, klass) {
    const el = card.querySelector(`[data-f="${f}"]`);
    if (!el) return;
    el.textContent = text;
    if (klass !== undefined) el.className = klass;
  }

  function renderQuoteCard(card, q, digits) {
    if (!q) return;
    const c = q.change ?? (q.last != null && q.prev != null ? q.last - q.prev : null);
    const k = cls(c);
    card.classList.toggle("is-up", k === "up");
    card.classList.toggle("is-down", k === "down");
    setField(card, "last", fmt(q.last, digits), "big " + k);
    setField(card, "change", arrow(c) + signed(c, digits).replace(/^[+−]/, ""), k);
    setField(card, "changePct", signed(q.changePct) + "%", k);
    setField(card, "open", fmt(q.open, digits), cls((q.open ?? 0) - (q.prev ?? 0)));
    setField(card, "high", fmt(q.high, digits), cls((q.high ?? 0) - (q.prev ?? 0)));
    setField(card, "low", fmt(q.low, digits), cls((q.low ?? 0) - (q.prev ?? 0)));
    setField(card, "prev", fmt(q.prev, digits));
    setField(card, "volume", fmtInt(q.volume));
    setField(card, "valueYi", q.value != null ? fmt(q.value / 1e8, 2) + " 億" : "—");
    setField(card, "srcinfo", srcText(q), "foot muted small srcinfo " + (q.src === "ws" ? "ws" : "rest"));
  }

  function renderSpark(key, series, ref) {
    const svg = document.querySelector(`[data-spark="${key}"]`);
    if (!svg) return;
    if (!series || series.length < 2) { svg.innerHTML = ""; return; }
    const W = 300, H = 70, pad = 4;
    const ys = series.map(p => p.c);
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (ref != null) { lo = Math.min(lo, ref); hi = Math.max(hi, ref); }
    const span = hi - lo || 1;
    const x = i => (i / (series.length - 1)) * W;
    const y = v => H - pad - ((v - lo) / span) * (H - pad * 2);
    const pts = series.map((p, i) => `${x(i).toFixed(1)},${y(p.c).toFixed(1)}`).join(" ");
    const end = ys[ys.length - 1];
    const color = ref == null ? "var(--brand)" : end >= ref ? (end > ref ? "var(--up)" : "var(--flat)") : "var(--down)";
    const gid = "g-" + key;
    svg.innerHTML = `
      <defs><linearGradient id="${gid}" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0" stop-color="${color}" stop-opacity=".28"/><stop offset="1" stop-color="${color}" stop-opacity="0"/>
      </linearGradient></defs>
      ${ref != null ? `<line class="ref" x1="0" x2="${W}" y1="${y(ref)}" y2="${y(ref)}"/>` : ""}
      <polygon points="0,${H} ${pts} ${W},${H}" fill="url(#${gid})"/>
      <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.8" vector-effect="non-scaling-stroke"/>`;
  }

  function renderIndex(d) {
    const card = $("#card-index");
    renderQuoteCard(card, d.index, 2);
    if (d.index) setField(card, "name", d.index.name || "加權指數");
    renderSpark("index", d.candles?.index, d.index?.prev);
  }

  function renderFut(d) {
    const card = $("#card-fut");
    const f = d.futures || {};
    const sess = futSess || d.futSession || "regular";
    document.querySelectorAll("#fut-seg a").forEach(a => a.classList.toggle("on", a.dataset.sess === sess));
    const q = f[sess] || f.regular;
    renderQuoteCard(card, q, 0);
    if (f.contract) {
      setField(card, "name", `臺股期貨 ${f.contract.symbol}`);
      setField(card, "contract", `合約 ${f.contract.name} · 到期 ${f.contract.endDate} · ${sess === "afterhours" ? "夜盤" : "日盤"}`);
    }
    const basis = q && d.index ? q.last - d.index.last : null;
    setField(card, "basis", basis == null ? "—" : signed(basis, 0), cls(basis));
    renderSpark("fut", d.candles?.fut, q?.prev);
  }

  function renderHoldings(d) {
    const body = $("#hold-body");
    const rows = d.holdings || [];
    if (!rows.length) { body.innerHTML = `<tr><td colspan="12" class="muted center">目前沒有庫存持股</td></tr>`; return; }
    let mv = 0, day = 0, pl = 0, hasPl = false;
    const html = rows.map(h => {
      const q = h.quote || {};
      const p = q.last, c = q.change, dir = h.rawType === "Short" ? -1 : 1;
      const dg = priceDigits(p);
      const value = p != null ? p * h.qty : null;
      const dayPL = c != null ? c * h.qty * dir : null;
      const upl = h.cost != null && p != null ? (p - h.cost) * h.qty * dir : null;
      if (value != null) mv += value * (dir > 0 ? 1 : 0);
      if (dayPL != null) day += dayPL;
      if (upl != null) { pl += upl; hasPl = true; }
      const key = h.symbol + h.rawType;
      let flash = "";
      if (prevPrice[key] != null && p != null && p !== prevPrice[key]) flash = p > prevPrice[key] ? "flash-up" : "flash-down";
      prevPrice[key] = p;
      const lim = q.limitUp ? `<span class="limit u">漲停</span>` : q.limitDown ? `<span class="limit d">跌停</span>` : "";
      return `<tr data-sym="${h.symbol}" data-type="${h.rawType}" data-qty="${h.qty}" data-acct="${h.account || ""}" data-price="${p ?? ""}">
        <td class="sym"><b>${h.symbol}</b>${h.name || ""}</td>
        <td><span class="tag ${h.rawType}">${h.type}</span></td>
        <td class="num">${fmtInt(h.qty)}</td>
        <td class="num ${cls(c)} ${flash}"><b>${fmt(p, dg)}</b>${lim}</td>
        <td class="num ${cls(c)}">${arrow(c)}${fmt(c == null ? null : Math.abs(c), dg)}</td>
        <td class="num ${cls(c)}">${signed(q.changePct)}%</td>
        <td class="num"><span class="${cls((q.high ?? 0) - (q.ref ?? 0))}">${fmt(q.high, dg)}</span> / <span class="${cls((q.low ?? 0) - (q.ref ?? 0))}">${fmt(q.low, dg)}</span></td>
        <td class="num">${fmtInt(q.volume)}</td>
        <td class="num">${h.cost != null ? fmt(h.cost, 2) : "—"}</td>
        <td class="num">${fmtInt(value)}</td>
        <td class="num ${cls(dayPL)}">${signedInt(dayPL)}</td>
        <td class="num ${cls(upl)}">${signedInt(upl)}</td>
      </tr>`;
    }).join("");
    body.innerHTML = html;
    $("#sum-mv").textContent = fmtInt(mv);
    const sd = $("#sum-day"); sd.textContent = signedInt(day); sd.className = cls(day);
    const sp = $("#sum-pl"); sp.textContent = hasPl ? signedInt(pl) : "—"; sp.className = hasPl ? cls(pl) : "";
  }

  function renderFeed(d) {
    const f = d.feed || {}, el = $("#feed");
    if (!el) return;
    if (f.live) {
      el.className = "feed live";
      el.textContent = "⚡ 即時推播";
      el.title = `WebSocket 已連線 · 訂閱 ${f.subs} 檔 · 已收 ${f.msgs} 筆` + (f.lastMsgAgo != null ? ` · 最近 ${f.lastMsgAgo} 秒前` : "");
    } else {
      el.className = "feed rest";
      el.textContent = "↻ REST 輪詢";
      el.title = "推播未連線，改用 REST 每 3 秒查詢" + (f.error ? `：${f.error}` : "");
    }
  }

  function renderStatus(d) {
    renderFeed(d);
    const ms = $("#mkt-stock"), mf = $("#mkt-fut");
    ms.textContent = d.stockOpen ? "證券 盤中" : "證券 收盤";
    ms.classList.toggle("live", !!d.stockOpen);
    mf.textContent = d.futSession === "regular" ? "期貨 日盤" : d.futSession === "afterhours" ? "期貨 夜盤" : "期貨 休市";
    mf.classList.toggle("live", !!d.futSession);
    const dot = $("#status-dot"), txt = $("#status-text");
    if (d.error) { dot.className = "dot err"; txt.textContent = "⚠ " + d.error; }
    else if (d.updated) { dot.className = "dot ok"; txt.textContent = `已更新 ${d.updated}`; }
    else { dot.className = "dot"; txt.textContent = "第一次載入資料中…"; }
  }

  // 點庫存列 → 帶入下單（現股賣出 / 融資賣出 / 融券買回）
  $("#hold-body").addEventListener("click", e => {
    const tr = e.target.closest("tr[data-sym]");
    if (!tr || !window.KP.openOrder) return;
    const t = tr.dataset.type, qty = Number(tr.dataset.qty);
    window.KP.openOrder({
      kind: "stock", symbol: tr.dataset.sym, account: tr.dataset.acct,
      side: t === "Short" ? "Buy" : "Sell", orderType: t === "Margin" ? "Margin" : t === "Short" ? "Short" : "Stock",
      market: qty % 1000 === 0 ? "Common" : "IntradayOdd", qty: qty % 1000 === 0 ? Math.min(qty / 1000, 1) : qty % 1000,
      price: tr.dataset.price,
    });
  });

  async function tick() {
    try {
      const r = await fetch("/api/data", { cache: "no-store" });
      if (r.status === 401) { location.href = "/login"; return; }
      const d = await r.json();
      last = d;
      renderStatus(d);
      if (d.updated) { renderIndex(d); renderFut(d); renderHoldings(d); }
    } catch (e) {
      $("#status-dot").className = "dot err";
      $("#status-text").textContent = "與本機伺服器連線中斷：" + e.message;
    } finally {
      setTimeout(tick, POLL_MS);
    }
  }
  tick();
})();
