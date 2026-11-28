// ETF 折溢價
(() => {
  const K = window.KP, { $, fmt, fmtInt, signed, cls, esc, isNum } = K;
  let rows = [], selected = null, busy = false;

  function render() {
    const q = $("#e-q").value.trim().toLowerCase(), th = parseFloat($("#e-th").value) || 0, sort = $("#e-sort").value;
    let list = rows.filter(r => (!q || r.code.toLowerCase().includes(q) || (r.name || "").toLowerCase().includes(q))
      && (!th || (isNum(r.premium) && Math.abs(r.premium) >= th)));
    const by = {
      "premium-desc": (a, b) => (b.premium ?? -1e9) - (a.premium ?? -1e9),
      "premium-asc": (a, b) => (a.premium ?? 1e9) - (b.premium ?? 1e9),
      "delta-desc": (a, b) => (b.h_delta ?? -1e9) - (a.h_delta ?? -1e9),
      "delta-asc": (a, b) => (a.h_delta ?? 1e9) - (b.h_delta ?? 1e9),
      "units-desc": (a, b) => (b.unitsChg ?? -1e18) - (a.unitsChg ?? -1e18),
      code: (a, b) => a.code.localeCompare(b.code),
    }[sort];
    list.sort(by);
    $("#etf-body").innerHTML = list.length ? list.slice(0, 400).map(r => `
      <tr data-code="${esc(r.code)}" class="${r.code === selected ? "sel" : ""}">
        <td class="sym"><b>${esc(r.code)}</b><span class="ename">${esc(r.name)}</span></td>
        <td class="num">${fmt(r.price, 2)}</td><td class="num">${fmt(r.nav, 2)}</td>
        <td class="num"><span class="prem ${cls(r.premium)}">${signed(r.premium, 2)}%</span></td>
        <td>${K.sparkline(r.spark)}</td>
        <td class="num small">${isNum(r.h_min) ? `${fmt(r.h_min, 2)} ~ ${fmt(r.h_max, 2)}` : "—"}</td>
        <td class="num ${cls(r.h_delta)}">${isNum(r.h_delta) ? signed(r.h_delta, 2) : "—"}</td>
        <td class="num ${cls(r.unitsChg)}">${r.unitsChg ? (r.unitsChg > 0 ? "+" : "−") + fmtInt(Math.abs(r.unitsChg) / 1000) + " 張" : "—"}</td>
        <td class="num muted small">${esc(r.time || "")}</td>
      </tr>`).join("") : `<tr><td colspan="9" class="muted center">沒有符合的 ETF</td></tr>`;
  }

  async function load() {
    if (busy) return; busy = true;
    try {
      const d = await K.get("/api/etf");
      rows = d.rows;
      $("#etf-meta").innerHTML = d.error ? `<span class="down">${esc(d.error)}</span>` : `共 ${rows.length} 檔 · 更新 ${d.updated || "—"}`;
      render();
      if (selected) loadDetail(selected);
    } catch (e) { $("#etf-meta").textContent = e.message; }
    finally { busy = false; }
  }

  async function loadDetail(code) {
    try {
      const d = await K.get("/api/etf/" + encodeURIComponent(code));
      const r = d.row || {}, h = d.history || [];
      $("#ed-title").textContent = `${code}　${r.name || ""}`;
      $("#ed-prem").textContent = signed(r.premium, 2) + "%";
      $("#ed-prem").className = "big " + cls(r.premium);
      $("#ed-sub").textContent = `${r.premium > 0 ? "溢價" : r.premium < 0 ? "折價" : "平價"} · 資料時間 ${r.time || "—"}`;
      K.lineChart($("#ed-chart-prem"), [{ data: h.map(p => p[1]), color: r.premium >= 0 ? "var(--up)" : "var(--down)" }], { zero: 0 });
      K.lineChart($("#ed-chart-px"), [{ data: h.map(p => p[2]), color: "var(--brand)" }, { data: h.map(p => p[3]), color: "var(--warn)" }]);
      const ps = h.map(p => p[1]);
      const stat = (n, v, k = "") => `<div><dt>${n}</dt><dd class="${k}">${v}</dd></div>`;
      $("#ed-stats").innerHTML = stat("成交價", fmt(r.price, 2)) + stat("預估淨值", fmt(r.nav, 2)) + stat("前日淨值", fmt(r.prevNav, 2)) +
        stat("今日最高溢價", ps.length ? signed(Math.max(...ps), 2) + "%" : "—", "up") +
        stat("今日最大折價", ps.length ? signed(Math.min(...ps), 2) + "%" : "—", "down") +
        stat("發行單位", r.units ? fmtInt(r.units / 1000) + " 張" : "—") +
        stat("單位增減", r.unitsChg ? signed(r.unitsChg / 1000, 0) + " 張" : "—", cls(r.unitsChg)) + stat("記錄點數", h.length);
      $("#ed-order").dataset.code = code; $("#ed-order").dataset.price = r.price ?? "";
    } catch (e) { K.toast(e.message, "err"); }
  }

  // 前 10 大持股（選定時載入一次；資料每日更新）
  async function loadHoldings(code) {
    const box = $("#ed-hold"), meta = $("#ed-hold-meta");
    box.innerHTML = `<div class="muted small">載入中…</div>`; meta.textContent = "";
    try {
      const h = await K.get(`/api/etf/${encodeURIComponent(code)}/holdings`);
      if (code !== selected) return;
      if (!h.top.length) { box.innerHTML = `<div class="muted small">${esc(h.note || "無持股資料")}</div>`; return; }
      meta.textContent = `資料日 ${h.date} · 共 ${h.count} 檔 · 前十大合計 ${fmt(h.topWeight, 2)}%`;
      const max = Math.max(...h.top.map(c => c.weight || 0), 1);
      box.innerHTML = `<ol class="hold-list">${h.top.map((c, i) => `
        <li data-sym="${esc(c.symbol)}" title="點擊帶入下單">
          <span class="hr">${i + 1}</span>
          <span class="hn"><b>${esc(c.symbol)}</b> ${esc(c.name)}</span>
          <span class="hbar"><i style="width:${(c.weight || 0) / max * 100}%"></i></span>
          <span class="hw">${fmt(c.weight, 2)}%</span>
          <span class="hc ${cls(c.weightChange)}">${c.weightChange ? signed(c.weightChange, 2) : ""}</span>
        </li>`).join("")}</ol><div class="muted small hold-note">${esc(h.note || "")}；右側為較前一日權重變化</div>`;
    } catch (e) { box.innerHTML = `<div class="down small">${esc(e.message)}</div>`; }
  }
  $("#ed-hold").addEventListener("click", e => {
    const li = e.target.closest("li[data-sym]");
    if (li && K.openOrder) K.openOrder({ kind: "stock", symbol: li.dataset.sym, side: "Buy", orderType: "Stock", market: "Common", qty: 1 });
  });

  $("#etf-body").addEventListener("click", e => {
    const tr = e.target.closest("tr[data-code]"); if (!tr) return;
    selected = tr.dataset.code; render(); loadDetail(selected); loadHoldings(selected);
  });
  $("#ed-order").addEventListener("click", e => {
    const c = e.currentTarget.dataset.code;
    if (c && K.openOrder) K.openOrder({ kind: "stock", symbol: c, side: "Buy", orderType: "Stock", market: "Common", qty: 1, price: e.currentTarget.dataset.price });
  });
  ["#e-q", "#e-th", "#e-sort"].forEach(s => $(s).addEventListener("input", render));
  K.onTab("etf", load);
  setInterval(() => { if (K.current() === "etf") load(); }, 15000);
})();
