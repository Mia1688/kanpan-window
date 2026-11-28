// 共用：格式化、API、頁籤、提示
window.KP = (() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const isNum = v => v != null && v !== "" && !isNaN(v);
  const fmt = (v, d = 2) => !isNum(v) ? "—" :
    Number(v).toLocaleString("zh-TW", { minimumFractionDigits: d, maximumFractionDigits: d });
  const fmtInt = v => !isNum(v) ? "—" : Math.round(v).toLocaleString("zh-TW");
  const signed = (v, d = 2) => !isNum(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + fmt(Math.abs(v), d);
  const signedInt = v => !isNum(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + fmtInt(Math.abs(v));
  const cls = v => v > 0 ? "up" : v < 0 ? "down" : "flat";
  const arrow = v => v > 0 ? "▲ " : v < 0 ? "▼ " : "";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const priceDigits = p => !isNum(p) ? 2 : (p >= 1000 ? 0 : 2);

  async function get(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (r.status === 401) { location.href = "/login"; throw new Error("未登入"); }
    const j = await r.json();
    if (j.ok === false) throw new Error(j.error || "錯誤");
    return j.data !== undefined ? j.data : j;
  }
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-KPWIN": "1" }, body: JSON.stringify(body) });
    if (r.status === 401) { location.href = "/login"; throw new Error("未登入"); }
    let j; try { j = await r.json(); } catch { throw new Error(`HTTP ${r.status}`); }
    if (!j.ok) throw new Error(j.error || "錯誤");
    return j.data;
  }

  let toastTimer;
  function toast(msg, kind = "") {
    const t = $("#toast");
    t.textContent = msg; t.className = "toast " + kind;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add("hidden"), 4500);
  }

  // 頁籤
  const listeners = {};
  let current = "trade";
  function show(tab) {
    if (tab === "watch" || tab === "order") tab = "trade";
    if (!$(`#pane-${tab}`)) tab = "trade";
    current = tab;
    $$("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
    $$(".tab-pane").forEach(p => p.classList.toggle("on", p.id === `pane-${tab}`));
    if (location.hash !== "#" + tab) history.replaceState(null, "", "#" + tab);
    (listeners[tab] || []).forEach(f => f());
  }
  const onTab = (tab, f) => (listeners[tab] = listeners[tab] || []).push(f);
  document.addEventListener("DOMContentLoaded", () => {
    $$("#tabs a").forEach(a => a.addEventListener("click", () => show(a.dataset.tab)));
    const vm = $("#ver-modal");
    if (vm) {
      $("#version").addEventListener("click", () => vm.classList.remove("hidden"));
      $("#ver-close").addEventListener("click", () => vm.classList.add("hidden"));
      vm.addEventListener("click", e => { if (e.target === vm) vm.classList.add("hidden"); });
    }
    show((location.hash || "#trade").slice(1));
  });

  // 簡易折線圖（SVG）
  function lineChart(svg, seriesList, { W = 400, H = 160, zero = null, pad = 8 } = {}) {
    const all = seriesList.flatMap(s => s.data).filter(isNum);
    if (all.length < 2) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" class="nodata">資料累積中…</text>`; return; }
    let lo = Math.min(...all), hi = Math.max(...all);
    if (zero != null) { lo = Math.min(lo, zero); hi = Math.max(hi, zero); }
    const span = (hi - lo) || 1; lo -= span * .08; hi += span * .08;
    const n = Math.max(...seriesList.map(s => s.data.length));
    const x = i => (i / Math.max(1, n - 1)) * W;
    const y = v => H - pad - ((v - lo) / (hi - lo)) * (H - pad * 2);
    let out = "";
    if (zero != null) out += `<line class="ref" x1="0" x2="${W}" y1="${y(zero)}" y2="${y(zero)}"/>`;
    out += `<text x="4" y="12" class="axis">${fmt(hi, 2)}</text><text x="4" y="${H - 4}" class="axis">${fmt(lo, 2)}</text>`;
    for (const s of seriesList) {
      const pts = s.data.map((v, i) => isNum(v) ? `${x(i).toFixed(1)},${y(v).toFixed(1)}` : null).filter(Boolean).join(" ");
      out += `<polyline points="${pts}" fill="none" stroke="${s.color}" stroke-width="1.8" vector-effect="non-scaling-stroke"/>`;
    }
    svg.innerHTML = out;
  }

  function sparkline(data, { w = 110, h = 26 } = {}) {
    const d = (data || []).filter(isNum);
    if (d.length < 2) return `<span class="muted small">—</span>`;
    let lo = Math.min(...d, 0), hi = Math.max(...d, 0); const span = (hi - lo) || 1;
    const x = i => (i / (d.length - 1)) * w, y = v => h - 2 - ((v - lo) / span) * (h - 4);
    const last = d[d.length - 1], color = last > 0 ? "var(--up)" : last < 0 ? "var(--down)" : "var(--flat)";
    return `<svg class="mini" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
      <line x1="0" x2="${w}" y1="${y(0)}" y2="${y(0)}" class="ref"/>
      <polyline points="${d.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="${color}" stroke-width="1.5"/></svg>`;
  }

  return { $, $$, isNum, fmt, fmtInt, signed, signedInt, cls, arrow, esc, priceDigits, get, post, toast, show, onTab,
           current: () => current, lineChart, sparkline, openOrder: null, sendOrder: null };
})();
