// 下單視窗：證券 / 期貨
(() => {
  const K = window.KP, { $, $$, fmt, fmtInt, signed, cls, arrow, esc, isNum } = K;
  const CFG = window.KP_CFG, PROD = window.KP_MODE === "prod";
  const POINT_VALUE = { TXF: 200, MXF: 50, TMF: 10 };
  let kind = "stock";
  const side = { stock: "Buy", fut: "Buy" };
  let product = "TXF";
  let loaded = null;          // {kind, symbol}
  let lastInfo = null;

  const form = k => $(k === "stock" ? "#f-stock" : "#f-fut");
  const val = (k, n) => form(k).elements[n].value;
  const setVal = (k, n, v) => { if (v != null) form(k).elements[n].value = v; };

  // ---------- 價位跳動 ----------
  function stockTick(p, etf) {
    if (etf) return p < 50 ? 0.01 : 0.05;
    return p < 10 ? 0.01 : p < 50 ? 0.05 : p < 100 ? 0.1 : p < 500 ? 0.5 : p < 1000 ? 1 : 5;
  }
  function stepPrice(k, dir) {
    const inp = form(k).elements.price;
    let p = parseFloat(inp.value);
    if (!isNum(p)) p = lastInfo?.quote?.last || 0;
    if (k === "fut") { inp.value = Math.max(1, Math.round(p) + dir); return; }
    const etf = val("stock", "symbol").startsWith("00");
    const t = dir > 0 ? stockTick(p, etf) : stockTick(p - 1e-9, etf);
    inp.value = Math.max(t, Math.round((p + dir * t) / t) * t).toFixed(2).replace(/\.?0+$/, "");
  }

  // ---------- 表單互動 ----------
  function setKind(k) {
    kind = k;
    $$("#kind-seg a").forEach(a => a.classList.toggle("on", a.dataset.kind === k));
    $("#f-stock").classList.toggle("hidden", k !== "stock");
    $("#f-fut").classList.toggle("hidden", k !== "fut");
    if (k === "fut" && !val("fut", "symbol")) lookup("fut");
  }
  function setSide(k, s) {
    side[k] = s;
    $$(".side", form(k)).forEach(b => b.classList.toggle("on", b.dataset.side === s));
    const btn = $(".submit", form(k));
    btn.className = "submit " + (s === "Buy" ? "buy" : "sell");
    btn.textContent = (s === "Buy" ? "買進" : "賣出") + " · 送出委託";
    estimate(k);
  }
  function syncStockFields() {
    const f = form("stock"), odd = f.elements.market.value !== "Common";
    $("[data-unit]", f).textContent = odd ? "（股）" : "（張）";
    f.elements.price.disabled = f.elements.priceType.value !== "Limit";
    if (odd) { f.elements.tif.value = "ROD"; f.elements.orderType.value = "Stock"; }
    estimate("stock");
  }
  function syncFutFields() {
    const f = form("fut");
    f.elements.price.disabled = f.elements.priceType.value !== "Limit";
    if (f.elements.priceType.value === "Market" && f.elements.tif.value === "ROD") f.elements.tif.value = "IOC";
    estimate("fut");
  }
  function estimate(k) {
    const f = form(k), qty = parseInt(f.elements.qty.value) || 0;
    let p = parseFloat(f.elements.price.value);
    if (f.elements.price.disabled || !isNum(p)) p = lastInfo?.quote?.last;
    const el = $(k === "stock" ? "#est-stock" : "#est-fut");
    if (!isNum(p) || !qty) { el.textContent = "—"; return; }
    if (k === "stock") {
      const shares = f.elements.market.value === "Common" ? qty * 1000 : qty;
      el.textContent = `約 ${fmtInt(p * shares)} 元（${fmtInt(shares)} 股 × ${fmt(p, 2)}，未含費稅）`;
    } else {
      const sym = (f.elements.symbol.value || product).slice(0, 3);
      const pv = POINT_VALUE[sym] || 200;
      el.textContent = `契約價值約 ${fmtInt(p * qty * pv)} 元（每點 ${pv} 元 × ${qty} 口）`;
    }
  }

  // ---------- 查價 ----------
  async function lookup(k, silent = false) {
    try {
      let info;
      if (k === "stock") {
        const sym = val("stock", "symbol").trim().toUpperCase();
        if (!sym) { if (!silent) K.toast("請輸入股票代號", "err"); return; }
        info = await K.get(`/api/stock/info?symbol=${encodeURIComponent(sym)}`);
        info.symbol = sym;
      } else {
        const sym = val("fut", "symbol").trim().toUpperCase();
        info = await K.get(`/api/fut/info?${sym ? "symbol=" + encodeURIComponent(sym) : "product=" + product}`);
        setVal("fut", "symbol", info.symbol);
      }
      if (k !== kind) return;
      lastInfo = info; loaded = { kind: k, symbol: info.symbol };
      const f = form(k);
      if (!f.elements.price.value && info.quote?.last) setVal(k, "price", info.quote.last);
      renderQuote(k, info);
      estimate(k);
    } catch (e) { if (!silent) K.toast(e.message, "err"); }
  }

  function renderQuote(k, info) {
    const q = info.quote || {}, t = info.ticker || {};
    const c = q.change;
    $("#qp-eyebrow").textContent = (k === "stock" ? "證券即時報價" : `期貨即時報價 · ${info.session === "afterhours" ? "夜盤" : "日盤"}`)
      + (q.src === "ws" ? " · ⚡ 推播" : " · ↻ 輪詢");
    $("#qp-title").textContent = `${info.symbol}　${q.name || t.name || ""}`;
    const flags = [];
    if (t.isAttention) flags.push("注意股"); if (t.isDisposition) flags.push("處置股");
    if (t.canDayTrade === false) flags.push("不可當沖");
    $("#qp-flags").textContent = flags.join(" · ");
    $("#qp-flags").style.display = flags.length ? "" : "none";
    const d = k === "fut" ? 0 : K.priceDigits(q.last);
    $("#qp-last").textContent = fmt(q.last, d); $("#qp-last").className = "big " + cls(c);
    $("#qp-chg").textContent = arrow(c) + fmt(isNum(c) ? Math.abs(c) : null, d); $("#qp-chg").className = cls(c);
    $("#qp-pct").textContent = signed(q.changePct) + "%"; $("#qp-pct").className = cls(c);
    const stat = (n, v, kl = "") => `<div><dt>${n}</dt><dd class="${kl}">${v}</dd></div>`;
    const ref = q.ref ?? t.referencePrice;
    $("#qp-stats").innerHTML =
      stat("開盤", fmt(q.open, d), cls((q.open ?? 0) - (ref ?? 0))) + stat("最高", fmt(q.high, d), cls((q.high ?? 0) - (ref ?? 0))) +
      stat("最低", fmt(q.low, d), cls((q.low ?? 0) - (ref ?? 0))) + stat(k === "stock" ? "參考價" : "昨收", fmt(ref, d)) +
      (k === "stock" ? stat("漲停", fmt(t.limitUpPrice, d), "up") + stat("跌停", fmt(t.limitDownPrice, d), "down") : "") +
      stat("成交量", fmtInt(q.volume));
    const asks = (q.asks || []).slice(0, 5).reverse(), bids = (q.bids || []).slice(0, 5);
    const maxS = Math.max(1, ...asks.map(a => a.s || 0), ...bids.map(b => b.s || 0));
    const row = (o, kindCls) => `<div class="lvl ${kindCls}" data-p="${o.p}">
        <span class="bar" style="width:${(o.s || 0) / maxS * 100}%"></span>
        <span class="p ${cls((o.p ?? 0) - (ref ?? 0))}">${fmt(o.p, d)}</span><span class="s">${fmtInt(o.s)}</span></div>`;
    $("#qp-book").innerHTML = (asks.length || bids.length)
      ? `<div class="book-h muted small"><span>賣價</span><span>量</span></div>${asks.map(a => row(a, "ask")).join("")}
         <div class="book-mid">${fmt(q.last, d)}</div>${bids.map(b => row(b, "bid")).join("")}
         <div class="book-h muted small"><span>買價</span><span>量</span></div>`
      : `<div class="muted small center">目前無五檔（非交易時段）</div>`;
  }

  // ---------- 送單 ----------
  function buildPayload(k) {
    const f = form(k), e = f.elements;
    const p = {
      kind: k, account: e.account.value, symbol: e.symbol.value.trim().toUpperCase(), side: side[k],
      priceType: e.priceType.value, price: e.price.disabled ? null : e.price.value, qty: parseInt(e.qty.value) || 0,
      tif: e.tif.value, orderType: e.orderType.value,
    };
    if (k === "stock") p.market = e.market.value; else p.session = e.session.value;
    return p;
  }
  const LBL = {
    side: { Buy: "買進", Sell: "賣出" },
    orderType: { Stock: "現股", Margin: "融資", Short: "融券", DayTrade: "現沖先賣", Auto: "自動", New: "新倉", Close: "平倉", FdayTrade: "當沖" },
    market: { Common: "整股", IntradayOdd: "盤中零股", Odd: "盤後零股" },
    priceType: { Limit: "限價", Market: "市價", LimitUp: "漲停", LimitDown: "跌停", Reference: "平盤", RangeMarket: "範圍市價" },
    session: { auto: "依目前時段", regular: "日盤", afterhours: "夜盤" },
  };
  function confirmOrder(p, opts = {}) {
    return new Promise(resolve => {
      const m = $("#confirm");
      $("#cf-env").textContent = (PROD ? "⚠ 正式環境 · 真實委託" : "測試環境") + (opts.queue ? " · 預掛單" : "");
      $("#cf-env").className = "modal-env " + (PROD ? "danger" : "warn");
      const name = opts.name ?? lastInfo?.quote?.name ?? "";
      $("#cf-title").innerHTML = `<span class="${p.side === "Buy" ? "up" : "down"}">${LBL.side[p.side]}</span> ${esc(p.symbol)} ${esc(name)}`;
      const unit = p.kind === "stock" ? (p.market === "Common" ? "張" : "股") : "口";
      const acctSel = form(p.kind).elements.account;
      const acctText = [...acctSel.options].find(o => o.value === p.account)?.textContent || p.account;
      const rows = [
        ["送出時間", opts.queue ? `預掛單 · ${opts.queue.next} 自動送出` : "立即送出"],
        ["帳號", acctText], ["類別", p.kind === "stock" ? "證券" : "期貨"],
        [p.kind === "stock" ? "交易類別" : "新平倉", LBL.orderType[p.orderType]],
        [p.kind === "stock" ? "盤別" : "盤別", p.kind === "stock" ? LBL.market[p.market] : LBL.session[p.session]],
        ["價格", p.priceType === "Limit" ? `${p.price}（限價）` : LBL.priceType[p.priceType]],
        ["數量", `${p.qty} ${unit}`], ["條件", p.tif],
        ["預估", opts.est ?? $(p.kind === "stock" ? "#est-stock" : "#est-fut").textContent],
        ...(opts.extra || []),
      ];
      $("#cf-list").innerHTML = rows.map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join("");
      const chk = $("#cf-check"), okBtn = $("#cf-ok");
      chk.checked = !PROD; $("#cf-check-wrap").style.display = PROD ? "" : "none";
      okBtn.disabled = PROD; okBtn.className = "submit " + (p.side === "Buy" ? "buy" : "sell");
      chk.onchange = () => okBtn.disabled = !chk.checked;
      m.classList.remove("hidden");
      const done = v => { m.classList.add("hidden"); okBtn.onclick = cancel.onclick = null; resolve(v); };
      const cancel = $("#cf-cancel");
      okBtn.onclick = () => done(true); cancel.onclick = () => done(false);
    });
  }
  async function submit(k) {
    const p = buildPayload(k);
    if (!p.symbol) return K.toast("請輸入代號", "err");
    if (p.priceType === "Limit" && !(parseFloat(p.price) > 0)) return K.toast("請輸入限價", "err");
    if (!p.qty) return K.toast("請輸入數量", "err");
    return sendOrder(p);
  }
  // 確認 → 送出（其他頁籤也會呼叫，例如追漲停）
  async function sendOrder(p, opts = {}) {
    let win;
    try { win = await fetchWindow(p); } catch (e) { K.toast("✘ " + e.message, "err"); return false; }
    const queue = win.open ? null : win;
    if (queue) {
      if (p.tif !== "ROD") { K.toast("非交易時段只能預掛 ROD 委託，請把條件改成 ROD", "err"); return false; }
      if (p.priceType === "Market") { K.toast("預掛單不支援市價，請改用限價或漲停/跌停", "err"); return false; }
      if (p.kind === "fut" && p.priceType !== "Limit") { K.toast("期貨預掛單請使用限價", "err"); return false; }
    }
    if (!(await confirmOrder(p, { ...opts, queue }))) return false;
    try {
      const name = opts.name ?? lastInfo?.quote?.name ?? "";
      const r = await K.post("/api/order", { ...p, confirm: true, queue: !!queue, name });
      if (r.queued) K.toast(`✔ 已存為預掛單　${p.symbol}　將於 ${r.runAt} 自動送出`, "ok");
      else K.toast(`✔ 委託已送出　${p.symbol}　序號 ${r.seq_no || "—"}　${r.status === 0 ? "預約單" : "委託成功"}`, "ok");
      loadOrders(); loadPreorders();
      return true;
    } catch (e) { K.toast("✘ " + e.message, "err"); loadOrders(); return false; }
  }
  K.sendOrder = sendOrder;

  // ---------- 交易時段 ----------
  function windowQuery(p) {
    return p.kind === "fut"
      ? `kind=fut&session=${encodeURIComponent(p.session || "auto")}`
      : `kind=stock&market=${encodeURIComponent(p.market || "Common")}`;
  }
  const fetchWindow = p => K.get("/api/window?" + windowQuery(p));
  async function updateBanner() {
    const p = kind === "stock" ? { kind, market: val("stock", "market") } : { kind, session: val("fut", "session") };
    try {
      const w = await fetchWindow(p);
      const b = $("#sess-banner");
      b.className = "session-banner " + (w.open ? "open" : "closed");
      b.innerHTML = w.open
        ? `● 交易時段${w.sessionText && kind === "fut" ? "（" + w.sessionText + "）" : ""} · 委託立即送出`
        : `◐ 非交易時段 · 送出後存為<b>預掛單</b>，於 <b>${esc(w.next)}</b>${w.sessionText && kind === "fut" ? "（" + w.sessionText + "）" : ""} 自動送出`;
    } catch { }
  }

  // ---------- 預掛單 ----------
  async function loadPreorders() {
    try {
      const list = await K.get("/api/preorders");
      $("#pre-body").innerHTML = list.length ? list.map(x => `<tr>
        <td class="muted small">${esc(x.created)}</td><td class="muted small">${esc(x.acctLabel)}</td>
        <td><b>${esc(x.symbol)}</b> ${esc(x.name || "")}<div class="muted small">${x.kind === "stock" ? (LBL.orderType[x.orderType] || "") + " · " + (LBL.market[x.market] || "") : "期貨 · " + (x.session === "afterhours" ? "夜盤" : "日盤")}</div></td>
        <td class="${x.side === "Buy" ? "up" : "down"}">${x.side === "Buy" ? "買" : "賣"}</td>
        <td class="num">${x.priceType === "Limit" ? esc(x.price) : (LBL.priceType[x.priceType] || x.priceType)}</td>
        <td class="num">${esc(x.qty)} ${x.unit}</td>
        <td class="num">${esc(x.runAt)}</td>
        <td><span class="pst ${x.status}">${esc(x.statusText)}</span></td>
        <td class="small muted msg">${esc(x.message || "")}${x.seqNo ? ` · 序號 ${esc(x.seqNo)}` : ""}</td>
        <td>${x.status === "pending" ? `<button class="ghost danger-btn" data-pre="${esc(x.id)}">取消</button>` : ""}</td>
      </tr>`).join("") : `<tr><td colspan="10" class="muted center">目前沒有預掛單</td></tr>`;
    } catch { }
  }
  $("#pre-body").addEventListener("click", async e => {
    const b = e.target.closest("[data-pre]"); if (!b) return;
    if (!confirm("確定取消這筆預掛單？")) return;
    try { await K.post("/api/preorders/cancel", { id: b.dataset.pre }); K.toast("✔ 預掛單已取消", "ok"); }
    catch (err) { K.toast("✘ " + err.message, "err"); }
    loadPreorders();
  });

  // ---------- 委託回報 ----------
  async function loadOrders() {
    try {
      const d = await K.get("/api/orders");
      const mine = $("#only-mine").checked;
      const rows = [
        ...d.stock.map(o => ({ ...o, k: "stock", sym: o.stock_no, qty: (o.after_qty ?? o.quantity), filled: o.filled_qty, unit: 1000 })),
        ...d.fut.map(o => ({ ...o, k: "fut", sym: o.symbol + (o.expiry_date ? " " + o.expiry_date : ""), qty: (o.after_lot ?? o.lot), filled: o.filled_lot, unit: 1 })),
      ].filter(o => !mine || o.mine).sort((a, b) => (b.last_time || "").localeCompare(a.last_time || ""));
      $("#orders-body").innerHTML = rows.length ? rows.map(o => `<tr>
        <td class="num">${esc(o.last_time || "")}</td><td>${o.k === "stock" ? "證券" : "期貨"}</td><td class="muted small">${esc(o.acctLabel || o.acct)}</td>
        <td>${o.mine ? "★ " : ""}<b>${esc(o.sym)}</b></td>
        <td class="${o.buy_sell === "Buy" ? "up" : "down"}">${o.buy_sell === "Buy" ? "買" : "賣"}</td>
        <td class="num">${o.price_type === "Limit" ? fmt(o.price, o.k === "fut" ? 0 : 2) : (LBL.priceType[o.price_type] || o.price_type)}</td>
        <td class="num">${fmtInt(o.qty)}</td><td class="num">${fmtInt(o.filled)}</td>
        <td><span class="st st${o.status}">${esc(o.statusText)}</span>${o.error_message ? `<div class="muted small">${esc(o.error_message)}</div>` : ""}</td>
        <td class="muted small">${esc(o.order_no || "")}</td>
        <td>${o.cancellable ? `<button class="ghost danger-btn" data-cancel='${esc(JSON.stringify({ kind: o.k, account: o.acct, seq_no: o.seq_no }))}'>刪單</button>` : ""}</td>
      </tr>`).join("") : `<tr><td colspan="11" class="muted center">今日無委託</td></tr>`;
      $("#orders-err").textContent = (d.errors || []).join("；");
    } catch (e) { $("#orders-err").textContent = e.message; }
  }
  $("#orders-body").addEventListener("click", async e => {
    const b = e.target.closest("[data-cancel]");
    if (!b) return;
    const p = JSON.parse(b.dataset.cancel);
    if (!confirm(`確定要刪除這筆委託？（${PROD ? "正式環境" : "測試環境"}）`)) return;
    b.disabled = true;
    try { await K.post("/api/cancel", p); K.toast("✔ 刪單已送出", "ok"); }
    catch (err) { K.toast("✘ " + err.message, "err"); }
    loadOrders();
  });
  $("#orders-refresh").addEventListener("click", loadOrders);
  $("#only-mine").addEventListener("change", loadOrders);

  // ---------- 綁定 ----------
  $$("#kind-seg a").forEach(a => a.addEventListener("click", () => setKind(a.dataset.kind)));
  $$("#prod-seg a").forEach(a => a.addEventListener("click", () => {
    product = a.dataset.prod;
    $$("#prod-seg a").forEach(x => x.classList.toggle("on", x === a));
    setVal("fut", "symbol", ""); setVal("fut", "price", ""); lookup("fut");
  }));
  for (const k of ["stock", "fut"]) {
    const f = form(k);
    $$(".side", f).forEach(b => b.addEventListener("click", () => setSide(k, b.dataset.side)));
    $$("[data-step]", f).forEach(b => b.addEventListener("click", () => { stepPrice(k, +b.dataset.step); estimate(k); }));
    $$("[data-qstep]", f).forEach(b => b.addEventListener("click", () => {
      f.elements.qty.value = Math.max(1, (parseInt(f.elements.qty.value) || 0) + +b.dataset.qstep); estimate(k);
    }));
    $("[data-act=lookup]", f).addEventListener("click", () => { setVal(k, "price", ""); lookup(k); });
    f.elements.symbol.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); setVal(k, "price", ""); lookup(k); } });
    f.addEventListener("input", () => estimate(k));
    f.addEventListener("submit", e => { e.preventDefault(); submit(k); });
  }
  form("stock").addEventListener("change", e => { if (["market", "priceType"].includes(e.target.name)) syncStockFields(); });
  form("fut").addEventListener("change", e => { if (["priceType", "tif"].includes(e.target.name)) syncFutFields(); });
  $("#qp-book").addEventListener("click", e => {
    const l = e.target.closest(".lvl"); if (!l) return;
    const f = form(kind); f.elements.priceType.value = "Limit"; f.elements.price.disabled = false;
    f.elements.price.value = l.dataset.p; estimate(kind);
  });
  setSide("stock", "Buy"); setSide("fut", "Buy"); syncStockFields(); syncFutFields();

  // 其他頁籤帶入下單
  K.openOrder = pre => {
    K.show("trade");
    $("#ticket").scrollIntoView({ behavior: "smooth", block: "start" });
    setKind(pre.kind || "stock");
    const k = kind, f = form(k);
    if (pre.account && [...f.elements.account.options].some(o => o.value === pre.account)) f.elements.account.value = pre.account;
    setVal(k, "symbol", pre.symbol);
    if (pre.side) setSide(k, pre.side);
    if (pre.orderType) setVal(k, "orderType", pre.orderType);
    if (k === "stock" && pre.market) setVal(k, "market", pre.market);
    setVal(k, "priceType", "Limit");
    setVal(k, "price", pre.price || "");
    setVal(k, "qty", pre.qty || 1);
    k === "stock" ? syncStockFields() : syncFutFields();
    lookup(k);
  };

  // 看盤下單頁開啟時：每 3 秒更新報價、每 6 秒更新委託/預掛單、每 15 秒更新交易時段
  let n = 0;
  setInterval(() => {
    if (K.current() !== "trade") return;
    n++;
    if (loaded && loaded.kind === kind) lookup(kind, true);
    if (n % 2 === 0) { loadOrders(); loadPreorders(); }
    if (n % 5 === 0) updateBanner();
  }, 3000);
  $$("#kind-seg a").forEach(a => a.addEventListener("click", updateBanner));
  form("stock").elements.market.addEventListener("change", updateBanner);
  form("fut").elements.session.addEventListener("change", updateBanner);
  K.onTab("trade", () => {
    loadPreorders(); updateBanner(); loadOrders(); if (kind === "fut" && !val("fut", "symbol")) lookup("fut"); });
})();
