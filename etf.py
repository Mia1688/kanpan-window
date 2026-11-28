"""ETF 折溢價：證交所公開「ETF 預估淨值」資料 (mis.twse.com.tw)，每 15 秒更新並記錄當日變化"""
import json
import os
import ssl
import threading
import time
import urllib.request

from core import DATA_DIR, RateLimiter, S, now_tw

SOURCE_URL = "https://mis.twse.com.tw/stock/data/all_etf.txt"
REFRESH_SEC = 15
MAX_POINTS = 2000

_lock = threading.Lock()
_state = {"rows": {}, "history": {}, "updated": None, "error": None, "day": None}
_started = False


def _num(v):
    try:
        f = float(str(v).replace(",", ""))
        return f
    except (TypeError, ValueError):
        return None


def _hist_path(day):
    return os.path.join(DATA_DIR, f"etf_{day}.json")


def _load_history(day):
    try:
        with open(_hist_path(day), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_history(day, hist):
    tmp = _hist_path(day) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False)
    os.replace(tmp, _hist_path(day))


def _ssl_context():
    # 證交所憑證缺少 Subject Key Identifier，Python 3.13 的嚴格模式會拒絕；
    # 仍完整驗證憑證鏈與主機名稱，只關閉 X509 嚴格檢查。
    ctx = ssl.create_default_context()
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


_SSL = _ssl_context()


def fetch_once():
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15, context=_SSL) as r:
        payload = json.loads(r.read().decode("utf-8"))
    rows = {}
    for grp in payload.get("a1", []):
        for m in grp.get("msgArray", []) or []:
            code = str(m.get("a", "")).strip()
            if not code:
                continue
            rows[code] = {
                "code": code, "name": m.get("b"), "units": _num(m.get("c")), "unitsChg": _num(m.get("d")),
                "price": _num(m.get("e")), "nav": _num(m.get("f")), "premium": _num(m.get("g")),
                "prevNav": _num(m.get("h")), "date": m.get("i"), "time": m.get("j"),
            }
    return rows


def _loop():
    last_save = 0
    while True:
        day = now_tw().strftime("%Y%m%d")
        try:
            rows = fetch_once()
            with _lock:
                if _state["day"] != day:
                    _state["day"], _state["history"] = day, _load_history(day)
                hist = _state["history"]
                for code, r in rows.items():
                    if r["premium"] is None or r["date"] != day:
                        continue
                    h = hist.setdefault(code, [])
                    if not h or h[-1][0] != r["time"]:
                        h.append([r["time"], r["premium"], r["price"], r["nav"]])
                        if len(h) > MAX_POINTS:
                            del h[: len(h) - MAX_POINTS]
                _state["rows"], _state["updated"], _state["error"] = rows, now_tw().strftime("%H:%M:%S"), None
                if time.time() - last_save > 60:
                    _save_history(day, hist)
                    last_save = time.time()
        except Exception as e:
            with _lock:
                _state["error"] = f"ETF 淨值資料取得失敗：{type(e).__name__}: {e}"
        time.sleep(REFRESH_SEC)


def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True).start()


def _stats(h):
    if not h:
        return {}
    ps = [p[1] for p in h]
    return {"min": min(ps), "max": max(ps), "first": ps[0], "delta": round(ps[-1] - ps[0], 2)}


def summary():
    with _lock:
        out = []
        for code, r in _state["rows"].items():
            h = _state["history"].get(code, [])
            spark = [p[1] for p in h[-120:]]
            out.append({**r, "spark": spark, **{f"h_{k}": v for k, v in _stats(h).items()}})
        return {"rows": out, "updated": _state["updated"], "error": _state["error"], "source": SOURCE_URL}


def detail(code):
    with _lock:
        return {"row": _state["rows"].get(code), "history": _state["history"].get(code, [])}


# ---------------------------------------------------------------- 前 10 大持股（富邦 API ownership/etf-holdings）
_hold_cache = {}
_HOLD_TTL = 1800
_HOLD_LIMIT = RateLimiter(50)


def holdings(code, top=10):
    hit = _hold_cache.get(code)
    if hit and time.time() - hit[0] < _HOLD_TTL:
        return hit[1]
    st, _ = S.rest()
    _HOLD_LIMIT.acquire()
    r = st.ownership.etf_holdings(symbol=code) or {}
    days = r.get("data") or []
    out = {"code": code, "date": None, "count": 0, "top": [], "topWeight": 0, "note": None}
    if not days:
        out["note"] = "此 ETF 無股票成分資料（可能為債券、期貨或海外型 ETF）"
    else:
        latest = max(days, key=lambda d: d.get("date") or "")
        comps = sorted(latest.get("components") or [], key=lambda c: -(c.get("weight") or 0))
        out.update(date=latest.get("date"), count=len(comps))
        out["top"] = [{k: c.get(k) for k in ("symbol", "name", "weight", "weightChange", "quantity", "quantityChange")}
                      for c in comps[:top]]
        out["topWeight"] = round(sum(c.get("weight") or 0 for c in comps[:top]), 2)
        out["note"] = "權重僅計股票部位，合計可能不等於 100%"
    _hold_cache[code] = (time.time(), out)
    return out
