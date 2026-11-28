// 漲停雷達 + 用金額追漲停
(() => {
  const K = window.KP, { $, $$, fmt, fmtInt, cls, esc } = K;
  const CFG = window.KP_CFG;
  const FEE = 0.001425;
  let busy = false, lastRun = 0, rows = [];

  // ---------- 金額設定 ----------
  const store = {
    get(k, d) { try { const v = localStorage.getItem("kp_" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("kp_" + k, JSON.stringify(v)); } catch { } },
  };
  const amtInput = $("#c-amt");
  const amount = () => parseInt(String(amtInput.value).replace(/[^\d]/g, "")) || 0;
  function setAmount(v) { amtInput.value = v ? Number(v).toLocaleString("zh-TW") : ""; store.set("amt", v); syncQuick(); render(); }
  function syncQuick() { $$("#c-quick button").forEach(b => b.classList.toggle("on", +b.dataset.amt === amount())); }
  setAmount(store.get("amt", 100000));
  $("#c-odd").checked = store.get("odd", true);
  $("#c-fee").checked = store.get("fee", true);
  amtInput.addEventListener("input", () => {
    const v = amount(); const pos = amtInput.value.length;
    amtInput.value = v ? v.toLocaleString("zh-TW") : ""; store.set("amt", v); syncQuick(); render();
  });
  $$("#c-quick button").forEach(b => b.addEventListener("click", () => setAmount(+b.dataset.amt)));
  $("#c-odd").addEventListener("change", e => { store.set("odd", e.target.checked); render(); });
  $("#c-fee").addEventListener("change", e => { store.set("fee", e.target.checked); render(); });

  /** 依金額與漲停價計算可買數量 */
  function plan(price) {
    const budget = amount(), k = $("#c-fee").checked ? 1 + FEE : 1;
    if (!budget || !price) return null;
    const lotCost = price * 1000 * k;
    let lots = Math.floor(budget / lotCost);
    if (lots >= 1) {
      const capped = lots > CFG.max_stock_lots;
      lots = Math.min(lots, CFG.max_stock_lots);
      return { market: "Common", qty: lots, shares: lots * 1000, cost: lots * 1000 * price, capped, label: `${lots} 張` };
    }
    if (!$("#c-odd").checked) return { none: true, need: price * 1000 * k };
    const shares = Math.min(Math.floor(budget / (price * k)), 999, CFG.max_odd_shares);
    if (shares < 1) return { none: true, need: price * k };
    return { market: "IntradayOdd", qty: shares, shares, cost: shares * price, label: `${shares} 股（零股）` };
  }

  async function chase(r) {
    const p = plan(r.limitUp);
    if (!p || p.none) return K.toast(`金額不足：至少需要約 ${fmtInt(p?.need)} 元`, "err");
    if (!K.sendOrder) return;
    const fee = p.cost * FEE;
    await K.sendOrder({
      kind: "stock", account: $("#c-acct").value, symbol: r.symbol, side: "Buy", orderType: "Stock",
      market: p.market, priceType: "LimitUp", price: null, qty: p.qty, tif: "ROD",
    }, {
      name: r.name,
      est: `約 ${fmtInt(p.cost)} 元（${fmtInt(p.shares)} 股 × 漲停 ${fmt(r.limitUp, K.priceDigits(r.limitUp))}）`,
      extra: [["手續費", `約 ${fmtInt(fee)} 元`], ["總金額", `${fmtInt(amount())} 元`],
              ...(p.capped ? [["提醒", `已達單筆上限 ${CFG.max_stock_lots} 張`]] : []),
              ...(r.atLimit ? [["狀態", "已漲停：委託將排隊等成交"]] : [])],
    });
  }

  // ---------- 雷達 ----------
  function params() {
    const m = [];
    if ($("#r-tse").checked) m.push("TSE");
    if ($("#r-otc").checked) m.push("OTC");
    return new URLSearchParams({
      sort: $("#r-sort").value, minPct: $("#r-pct").value || 0, minVol: $("#r-vol").value || 0, markets: m.join(",") || "TSE",
      etf: $("#r-etf").checked ? 1 : 0, limit: $("#r-limit").checked ? 1 : 0,
    });
  }

  function render() {
    const body = $("#radar-body");
    if (!rows.length) { body.innerHTML = `<tr><td colspan="13" class="muted center">目前沒有符合條件的股票</td></tr>`; return; }
    body.innerHTML = rows.map((r, i) => {
      const prog = Math.max(0, Math.min(100, r.pct / 10 * 100));
      const status = r.atLimit ? `<span class="badge up-fill">漲停</span>`
        : r.touched ? `<span class="badge warn">打開</span>`
        : r.ticks <= 3 ? `<span class="badge hot">剩 ${r.ticks} 檔</span>` : "";
      const p = plan(r.limitUp);
      const can = p && !p.none;
      const lt = r.limitTime ? `<span class="ltime ${r.atLimit ? "lock" : "open"}">${esc(r.limitTime)}</span>`
        : r.limitTimePending ? `<span class="muted small">查詢中…</span>` : `<span class="muted">—</span>`;
      return `<tr data-i="${i}" data-sym="${esc(r.symbol)}" class="${r.atLimit ? "row-limit" : ""}">
        <td class="num muted small">${i + 1}</td>
        <td class="sym"><b>${esc(r.symbol)}</b>${esc(r.name)}${r.etf ? ' <span class="tag">ETF</span>' : ""}</td>
        <td class="muted small">${r.market}</td>
        <td class="num up"><b>${fmt(r.last, K.priceDigits(r.last))}</b></td>
        <td><div class="prog"><span style="width:${prog}%"></span><em>${fmt(r.pct, 2)}%</em></div></td>
        <td class="num">${fmt(r.limitUp, K.priceDigits(r.limitUp))}</td>
        <td class="num ${r.atLimit ? "muted" : ""}">${r.atLimit ? "—" : `${r.ticks} 檔 / ${fmt(r.gapPct, 2)}%`}</td>
        <td class="num">${lt}</td>
        <td>${status}</td>
        <td class="num">${fmtInt(r.volume)}</td>
        <td class="num">${can ? p.label + (p.capped ? ' <span class="badge warn">上限</span>' : "") : `<span class="muted small">金額不足</span>`}</td>
        <td class="num">${can ? fmtInt(p.cost) : "—"}</td>
        <td><button class="chase-btn" data-chase="${i}" ${can ? "" : "disabled"}>追漲停</button></td></tr>`;
    }).join("");
  }

  async function load() {
    if (busy) return;
    busy = true; lastRun = Date.now();
    try {
      const d = await K.get("/api/screener?" + params());
      rows = d.rows;
      const atLimit = rows.filter(r => r.atLimit).length, near = rows.filter(r => !r.atLimit && r.ticks <= 3).length;
      $("#radar-sum").innerHTML = `
        <div class="chip"><b>${rows.length}</b> 檔符合</div>
        <div class="chip up"><b>${atLimit}</b> 檔已漲停</div>
        <div class="chip warn"><b>${near}</b> 檔距漲停 ≤ 3 檔</div>
        <div class="chip"><b>${rows.filter(r => r.touched).length}</b> 檔曾觸漲停後打開</div>`;
      $("#radar-meta").textContent = `快照 ${Object.entries(d.snapshot).map(([k, v]) => `${k} ${v.slice(-6, -4)}:${v.slice(-4, -2)}:${v.slice(-2)}`).join(" · ")} · 更新 ${d.updated}`;
      render();
    } catch (e) {
      $("#radar-body").innerHTML = `<tr><td colspan="13" class="center down">${esc(e.message)}</td></tr>`;
    } finally { busy = false; }
  }

  $("#radar-body").addEventListener("click", e => {
    const btn = e.target.closest("[data-chase]");
    if (btn) { e.stopPropagation(); chase(rows[+btn.dataset.chase]); return; }
    const tr = e.target.closest("tr[data-i]");
    if (!tr || !K.openOrder) return;
    const r = rows[+tr.dataset.i], p = plan(r.limitUp);
    K.openOrder({ kind: "stock", symbol: r.symbol, side: "Buy", orderType: "Stock",
                  market: p && !p.none ? p.market : "Common", qty: p && !p.none ? p.qty : 1, price: r.limitUp });
  });
  ["#r-sort", "#r-pct", "#r-vol", "#r-tse", "#r-otc", "#r-etf", "#r-limit"].forEach(s => $(s).addEventListener("change", load));
  K.onTab("radar", load);
  setInterval(() => {
    if (K.current() === "radar" && $("#r-auto").checked && Date.now() - lastRun > 4500) load();
  }, 1000);
})();
