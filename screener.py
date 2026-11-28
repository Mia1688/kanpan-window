"""漲停雷達：全市場快照，找出接近漲停的股票"""
import threading
import time
from decimal import ROUND_FLOOR, Decimal

from core import INTRADAY_LIMIT, S, SNAPSHOT_LIMIT, now_tw

_cache = {}
_lock = threading.Lock()
CACHE_SEC = 5

# ---------------------------------------------------------------- 漲停時間（第一次觸及漲停價的分鐘）
_ltime = {}                 # (日期, 代號) -> "HH:MM"
_ltime_lock = threading.Lock()
MAX_LOOKUPS_PER_SCAN = 25   # 每次掃描最多查詢幾檔新的漲停時間（避免超過頻率限制）


def _limit_time(st, day, sym, lu):
    key = (day, sym)
    if key in _ltime:
        return _ltime[key]
    INTRADAY_LIMIT.acquire()
    c = st.intraday.candles(symbol=sym, timeframe="1")
    for b in (c or {}).get("data") or []:
        if (b.get("high") or 0) >= lu - 1e-9:
            t = str(b.get("date", ""))[11:16]
            with _ltime_lock:
                _ltime[key] = t
            return t
    return None   # 尚未查到（資料延遲）→ 不快取，下次再查


def fill_limit_times(rows, day):
    st, _ = S.rest()
    todo = [r for r in rows if (r["atLimit"] or r["touched"]) and (day, r["symbol"]) not in _ltime]
    for r in todo[:MAX_LOOKUPS_PER_SCAN]:
        try:
            _limit_time(st, day, r["symbol"], r["limitUp"])
        except Exception:
            pass
    for r in rows:
        r["limitTime"] = _ltime.get((day, r["symbol"])) if (r["atLimit"] or r["touched"]) else None
        r["limitTimePending"] = (r["atLimit"] or r["touched"]) and r["limitTime"] is None


def tick_size(price, is_etf):
    p = Decimal(str(price))
    if is_etf:
        return Decimal("0.01") if p < 50 else Decimal("0.05")
    for bound, t in ((10, "0.01"), (50, "0.05"), (100, "0.1"), (500, "0.5"), (1000, "1")):
        if p < bound:
            return Decimal(t)
    return Decimal("5")


def limit_up_price(ref, is_etf):
    raw = Decimal(str(ref)) * Decimal("1.1")
    t = tick_size(raw, is_etf)
    p = (raw / t).to_integral_value(ROUND_FLOOR) * t
    # 跨價格級距時，以新級距重新取整
    t2 = tick_size(p, is_etf)
    if t2 != t:
        p = (raw / t2).to_integral_value(ROUND_FLOOR) * t2
    return float(p)


def ticks_between(lo, hi, is_etf):
    lo, hi, n = Decimal(str(lo)), Decimal(str(hi)), 0
    while lo < hi and n < 500:
        lo += tick_size(lo, is_etf)
        n += 1
    return n


def _snapshot(market):
    with _lock:
        hit = _cache.get(market)
        if hit and time.time() - hit[0] < CACHE_SEC:
            return hit[1]
    st, _ = S.rest()
    SNAPSHOT_LIMIT.acquire()
    r = st.snapshot.quotes(market=market, type="ALLBUT0999")
    with _lock:
        _cache[market] = (time.time(), r)
    return r


def scan(min_pct=7.0, min_vol=500, include_etf=False, include_limit=True, markets=("TSE", "OTC"), sort="time"):
    rows, meta, day = [], {}, None
    for m in markets:
        r = _snapshot(m)
        meta[m] = f"{r.get('date', '')} {str(r.get('time', '')).zfill(6)}"
        day = day or r.get("date")
        for x in r.get("data") or []:
            sym = x.get("symbol", "")
            is_etf = sym.startswith("00")
            if is_etf and not include_etf:
                continue
            pct, last, chg = x.get("changePercent"), x.get("lastPrice") or x.get("closePrice"), x.get("change")
            if pct is None or last is None or chg is None or pct < min_pct:
                continue
            vol = x.get("tradeVolume") or 0
            if vol < min_vol:
                continue
            ref = round(last - chg, 2)
            if ref <= 0:
                continue
            lu = limit_up_price(ref, is_etf)
            at_limit = last >= lu - 1e-9
            if at_limit and not include_limit:
                continue
            high = x.get("highPrice") or last
            rows.append({
                "symbol": sym, "name": x.get("name"), "market": "上市" if m == "TSE" else "上櫃",
                "last": last, "change": chg, "pct": pct, "ref": ref, "limitUp": lu,
                "high": high, "open": x.get("openPrice"), "volume": vol, "value": x.get("tradeValue"),
                "ticks": 0 if at_limit else ticks_between(last, lu, is_etf),
                "gapPct": 0 if at_limit else round((lu - last) / last * 100, 2),
                "atLimit": at_limit, "touched": (not at_limit) and high >= lu - 1e-9, "etf": is_etf,
            })
    fill_limit_times(rows, day or now_tw().strftime("%Y-%m-%d"))
    if sort == "gap":     # 距漲停最近優先（已漲停排最後）
        rows.sort(key=lambda r: (r["atLimit"], r["ticks"], -r["pct"]))
    elif sort == "pct":   # 漲幅最大優先
        rows.sort(key=lambda r: (-r["pct"], r["ticks"]))
    else:                 # 漲停快慢：最早漲停的排最前面，接著是查詢中的，再來是尚未漲停（依距離）
        rows.sort(key=lambda r: (0 if r["limitTime"] else 1 if r["limitTimePending"] else 2,
                                 r["limitTime"] or "", r["ticks"], -r["pct"]))
    return {"rows": rows, "snapshot": meta, "updated": now_tw().strftime("%H:%M:%S")}
