"""蛛網（網格）交易策略：參數 → 網格價位、歷史回測、自動執行

策略說明
  以「中心價」為基準，每隔「間距」佈一層網：
  ・做多網格：中心價下方每層掛「買進」；某層買進成交後，在上方一格掛「賣出」停利；
             停利成交後，該層重新掛買進，如此循環，賺取來回震盪的價差。
  ・雙向網格（期貨）：另在中心價上方每層掛「賣出（放空）」，成交後在下方一格掛「買進」回補。
  ・停損：價格跌破下限或漲破上限時，停止策略並刪除所有未成交委託（已持有部位不會自動平倉）。
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from core import CONFIG, DATA_DIR, INTRADAY_LIMIT, RateLimiter, S, now_tw

HIST_LIMIT = RateLimiter(50)
POINT_VALUE = {"TXF": 200, "MXF": 50, "TMF": 10}
STOCK_FEE, STOCK_TAX, ETF_TAX = 0.001425, 0.003, 0.001


class SpiderError(Exception):
    pass


# ---------------------------------------------------------------- 價位
def stock_tick(p, etf=False):
    if etf:
        return 0.01 if p < 50 else 0.05
    for bound, t in ((10, 0.01), (50, 0.05), (100, 0.1), (500, 0.5), (1000, 1)):
        if p < bound:
            return t
    return 5


def round_price(p, kind, etf=False):
    if kind == "fut":
        return float(round(p))
    t = Decimal(str(stock_tick(p, etf)))
    return float((Decimal(str(p)) / t).quantize(Decimal(1), ROUND_HALF_UP) * t)


def normalize(p):
    """檢查並整理參數"""
    kind = p.get("kind")
    if kind not in ("stock", "fut"):
        raise SpiderError("請選擇證券或期貨")
    sym = str(p.get("symbol", "")).strip().upper()
    if not sym or len(sym) > 10 or not sym.isalnum():
        raise SpiderError("代號格式錯誤")

    def num(k, lo=None, hi=None, cast=float, required=True):
        v = p.get(k)
        if v in (None, ""):
            if required:
                raise SpiderError(f"請輸入 {k}")
            return None
        try:
            v = cast(v)
        except (TypeError, ValueError):
            raise SpiderError(f"{k} 格式錯誤")
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise SpiderError(f"{k} 需介於 {lo} ~ {hi}")
        return v

    max_lv = int(CONFIG.get("spider_max_levels", 10))
    q = {
        "kind": kind, "symbol": sym, "account": p.get("account", ""),
        "center": num("center", 0.01), "step": num("step", 0.01),
        "levelsDown": num("levelsDown", 1, max_lv, int), "levelsUp": num("levelsUp", 0, max_lv, int, False) or 0,
        "qty": num("qty", 1, 1000, int),
        "mode": "both" if (p.get("mode") == "both" and kind == "fut") else "long",
        "stopLow": num("stopLow", 0, None, float, False), "stopHigh": num("stopHigh", 0, None, float, False),
    }
    etf = sym.startswith("00")
    q["etf"] = etf
    q["center"] = round_price(q["center"], kind, etf)
    if q["mode"] == "long":
        q["levelsUp"] = 0
    if kind == "stock":
        if q["qty"] > CONFIG["max_stock_lots"]:
            raise SpiderError(f"每格張數不可超過單筆上限 {CONFIG['max_stock_lots']} 張")
        total = q["qty"] * q["levelsDown"]
        cap = int(CONFIG.get("spider_max_total_stock_lots", 20))
        if total > cap:
            raise SpiderError(f"全部網格合計 {total} 張，超過上限 {cap} 張（config.json 的 spider_max_total_stock_lots）")
        if q["step"] < stock_tick(q["center"], etf):
            raise SpiderError("間距小於最小跳動單位")
    else:
        if q["qty"] > CONFIG["max_fut_lots"]:
            raise SpiderError(f"每格口數不可超過單筆上限 {CONFIG['max_fut_lots']} 口")
        total = q["qty"] * (q["levelsDown"] + q["levelsUp"])
        cap = int(CONFIG.get("spider_max_total_fut_lots", 6))
        if total > cap:
            raise SpiderError(f"全部網格合計 {total} 口，超過上限 {cap} 口（config.json 的 spider_max_total_fut_lots）")
        q["step"] = float(max(1, round(q["step"])))
    if q["stopLow"] and q["stopLow"] >= q["center"]:
        raise SpiderError("停損下限必須低於中心價")
    if q["stopHigh"] and q["stopHigh"] <= q["center"]:
        raise SpiderError("停損上限必須高於中心價")
    if q["center"] - q["step"] * q["levelsDown"] <= 0:
        raise SpiderError("最下層價格小於 0，請減少層數或間距")
    return q


def build_levels(q):
    """回傳網格：[{id, side(entry 方向), entry, exit}]"""
    lv = []
    for i in range(1, q["levelsDown"] + 1):
        e = round_price(q["center"] - i * q["step"], q["kind"], q["etf"])
        lv.append({"id": f"B{i}", "side": "Buy", "entry": e, "exit": round_price(e + q["step"], q["kind"], q["etf"])})
    for i in range(1, q["levelsUp"] + 1):
        e = round_price(q["center"] + i * q["step"], q["kind"], q["etf"])
        lv.append({"id": f"S{i}", "side": "Sell", "entry": e, "exit": round_price(e - q["step"], q["kind"], q["etf"])})
    return lv


def multiplier(q):
    return 1000 * q["qty"] if q["kind"] == "stock" else POINT_VALUE.get(q["symbol"][:3], 200) * q["qty"]


def trade_cost(q, price, side_is_sell):
    """單邊交易成本（元）"""
    if q["kind"] == "stock":
        amt = price * 1000 * q["qty"]
        return amt * STOCK_FEE + (amt * (ETF_TAX if q["etf"] else STOCK_TAX) if side_is_sell else 0)
    pv = POINT_VALUE.get(q["symbol"][:3], 200)
    return q["qty"] * (float(CONFIG.get("fut_fee_per_lot", 50)) + price * pv * 0.00002)


# ---------------------------------------------------------------- 回測
def fetch_bars(q, days):
    st, fo = S.rest()
    if days <= 0:   # 今日 1 分 K
        INTRADAY_LIMIT.acquire()
        r = (st if q["kind"] == "stock" else fo).intraday.candles(symbol=q["symbol"], timeframe="1")
        tf = "1 分"
    else:
        to = now_tw().date()
        frm = to - timedelta(days=int(days * 1.6) + 3)
        HIST_LIMIT.acquire()
        kw = {"symbol": q["symbol"], "from": frm.isoformat(), "to": to.isoformat(), "timeframe": "5"}
        if q["kind"] == "fut":
            kw["product"] = q["symbol"][:3]
        r = (st if q["kind"] == "stock" else fo).historical.candles(**kw)
        tf = "5 分"
    bars = sorted((r or {}).get("data") or [], key=lambda b: b.get("date", ""))
    if days > 0:   # 只保留最近 N 個交易日
        dates = sorted({b["date"][:10] for b in bars})[-days:]
        bars = [b for b in bars if b["date"][:10] in dates]
    return [b for b in bars if None not in (b.get("open"), b.get("high"), b.get("low"), b.get("close"))], tf


def backtest(q, bars):
    if not bars:
        raise SpiderError("沒有可用的 K 線資料")
    bars = list(bars)
    levels = build_levels(q)
    mult = multiplier(q)
    held = {l["id"]: None for l in levels}      # 進場價
    realized = fees = 0.0
    trips = 0
    trades, equity = [], []
    peak, mdd, max_held = 0.0, 0.0, 0
    stopped = None
    for b in bars:
        o, h, lo, c, t = b["open"], b["high"], b["low"], b["close"], b["date"]
        # 0) 開盤價已超出停損範圍 → 不再進場，直接停止
        if (q["stopLow"] and o <= q["stopLow"]) or (q["stopHigh"] and o >= q["stopHigh"]):
            stopped = {"t": t, "price": o}
            break
        # 1) 先處理停利出場
        for l in levels:
            ep = held[l["id"]]
            if ep is None:
                continue
            if l["side"] == "Buy" and h >= l["exit"]:
                px = max(l["exit"], o) if o > l["exit"] else l["exit"]
                realized += (px - ep) * mult
                fees += trade_cost(q, px, True)
                trades.append({"t": t, "side": "Sell", "price": px, "level": l["id"], "pnl": round((px - ep) * mult)})
                held[l["id"]], trips = None, trips + 1
            elif l["side"] == "Sell" and lo <= l["exit"]:
                px = min(l["exit"], o) if o < l["exit"] else l["exit"]
                realized += (ep - px) * mult
                fees += trade_cost(q, px, False)
                trades.append({"t": t, "side": "Buy", "price": px, "level": l["id"], "pnl": round((ep - px) * mult)})
                held[l["id"]], trips = None, trips + 1
        # 2) 再處理進場
        for l in levels:
            if held[l["id"]] is not None:
                continue
            if l["side"] == "Buy" and lo <= l["entry"]:
                px = min(l["entry"], o) if o < l["entry"] else l["entry"]
                held[l["id"]] = px
                fees += trade_cost(q, px, False)
                trades.append({"t": t, "side": "Buy", "price": px, "level": l["id"], "pnl": None})
            elif l["side"] == "Sell" and h >= l["entry"]:
                px = max(l["entry"], o) if o > l["entry"] else l["entry"]
                held[l["id"]] = px
                fees += trade_cost(q, px, True)
                trades.append({"t": t, "side": "Sell", "price": px, "level": l["id"], "pnl": None})
        n_held = sum(1 for v in held.values() if v is not None)
        max_held = max(max_held, n_held)
        unreal = sum(((c - ep) if l["side"] == "Buy" else (ep - c)) * mult
                     for l in levels for ep in [held[l["id"]]] if ep is not None)
        eq = realized + unreal - fees
        peak, mdd = max(peak, eq), max(mdd, peak - eq)
        equity.append({"t": t, "eq": round(eq)})
        # 3) 停損
        if (q["stopLow"] and c <= q["stopLow"]) or (q["stopHigh"] and c >= q["stopHigh"]):
            stopped = {"t": t, "price": c}
            break
    last = bars[-1]["close"] if not stopped else stopped["price"]
    unreal = sum(((last - ep) if l["side"] == "Buy" else (ep - last)) * mult
                 for l in levels for ep in [held[l["id"]]] if ep is not None)
    return {
        "levels": levels, "trades": trades[-400:], "equity": equity[::max(1, len(equity) // 300)],
        "bars": [{"t": b["date"], "c": b["close"], "h": b["high"], "l": b["low"]} for b in bars][::max(1, len(bars) // 400)],
        "stats": {"roundTrips": trips, "realized": round(realized), "fees": round(fees),
                  "unrealized": round(unreal), "net": round(realized + unreal - fees), "maxDrawdown": round(mdd),
                  "openLevels": sum(1 for v in held.values() if v is not None), "maxHeld": max_held,
                  "bars": len(bars), "from": bars[0]["date"], "to": bars[-1]["date"], "stopped": stopped,
                  "perTrip": round(q["step"] * mult)},
    }


# ---------------------------------------------------------------- 自動執行
STATE_PATH = os.path.join(DATA_DIR, "spider_state.json")
LEVEL_TEXT = {"idle": "待掛單", "entry": "進場委託中", "holding": "持有中", "exit": "停利委託中", "off": "停用"}


class Broker:
    """實際券商介面（可在測試中替換）"""

    def place(self, q, side, price):
        import trading
        p = {"kind": q["kind"], "account": q["account"], "symbol": q["symbol"], "side": side,
             "priceType": "Limit", "price": str(price), "qty": q["qty"], "tif": "ROD"}
        if q["kind"] == "stock":
            p.update(market="Common", orderType="Stock")
            r = trading.place_stock(p)
        else:
            p.update(orderType="Auto", session="auto")
            r = trading.place_fut(p)
        return r["seq_no"]

    def statuses(self, q):
        import trading
        d = trading.list_orders()
        rows = d["stock"] if q["kind"] == "stock" else d["fut"]
        out = {}
        for o in rows:
            if o["acct"] != q["account"]:
                continue
            want = o.get("after_qty") if q["kind"] == "stock" else o.get("after_lot")
            got = o.get("filled_qty") if q["kind"] == "stock" else o.get("filled_lot")
            out[o["seq_no"]] = {"status": o["status"], "filled": got or 0, "qty": want or 0,
                                "error": o.get("error_message")}
        return out

    def cancel(self, q, seq):
        import trading
        trading.cancel(q["kind"], q["account"], seq)

    def last_price(self, q):
        import trading
        info = trading.stock_info(q["symbol"]) if q["kind"] == "stock" else trading.fut_info(q["symbol"])
        return (info.get("quote") or {}).get("last")

    def market_open(self, q):
        import preorder
        return preorder.window({"kind": q["kind"], "market": "Common", "session": "auto"})["open"]


class Engine:
    def __init__(self, q, broker=None, interval=2.0):
        self.q, self.broker, self.interval = q, broker or Broker(), interval
        self.levels = [{**l, "state": "idle", "seq": None, "entryPx": None, "fails": 0, "cool": 0} for l in build_levels(q)]
        self.lock = threading.RLock()
        self.stop_ev = threading.Event()
        self.status, self.reason = "running", ""
        self.realized = self.fees = 0.0
        self.trips = 0
        self.log = []
        self.last = None
        self.started = now_tw().isoformat(timespec="seconds")
        self.thread = None

    def _log(self, msg):
        self.log.append({"t": now_tw().strftime("%H:%M:%S"), "msg": msg})
        self.log = self.log[-200:]

    def start(self):
        self._log(f"策略啟動：{self.q['symbol']} 中心 {self.q['center']} 間距 {self.q['step']} "
                  f"下 {self.q['levelsDown']} 層 / 上 {self.q['levelsUp']} 層，每格 {self.q['qty']}")
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def _run(self):
        while not self.stop_ev.is_set():
            try:
                self.step()
            except Exception as e:
                with self.lock:
                    self._log(f"錯誤：{type(e).__name__}: {e}")
            save_state(self)
            self.stop_ev.wait(self.interval)

    def step(self):
        q, b = self.q, self.broker
        with self.lock:
            if self.status != "running":
                return
            if not b.market_open(q):
                self.reason = "非交易時段，等待開盤"
                return
            self.reason = ""
            self.last = b.last_price(q)
            if self.last is not None and ((q["stopLow"] and self.last <= q["stopLow"]) or
                                          (q["stopHigh"] and self.last >= q["stopHigh"])):
                self._log(f"觸發停損：現價 {self.last}")
                self._stop_locked("觸發停損")
                return
            st = b.statuses(q)
            now = time.time()
            for l in self.levels:
                if l["state"] == "off":
                    continue
                s = st.get(l["seq"]) if l["seq"] else None
                if l["state"] == "entry" and s:
                    if s["status"] == 50 or (s["qty"] and s["filled"] >= s["qty"]):
                        l["state"], l["entryPx"], l["seq"] = "holding", l["entry"], None
                        self.fees += trade_cost(q, l["entry"], l["side"] == "Sell")
                        self._log(f"{l['id']} 進場成交 {'買' if l['side'] == 'Buy' else '賣'} @ {l['entry']}")
                    elif s["status"] in (30, 40, 90):
                        self._fail(l, f"進場委託{'失敗' if s['status'] == 90 else '已取消'}：{s.get('error') or ''}")
                        l["state"] = "idle" if l["state"] != "off" else "off"
                        l["seq"] = None
                elif l["state"] == "exit" and s:
                    if s["status"] == 50 or (s["qty"] and s["filled"] >= s["qty"]):
                        mult = multiplier(q)
                        pnl = ((l["exit"] - l["entryPx"]) if l["side"] == "Buy" else (l["entryPx"] - l["exit"])) * mult
                        self.realized += pnl
                        self.fees += trade_cost(q, l["exit"], l["side"] == "Buy")
                        self.trips += 1
                        self._log(f"{l['id']} 停利成交 @ {l['exit']}，獲利 {round(pnl):,} 元（第 {self.trips} 次來回）")
                        l["state"], l["seq"], l["entryPx"] = "idle", None, None
                    elif s["status"] in (30, 40, 90):
                        self._fail(l, f"停利委託{'失敗' if s['status'] == 90 else '已取消'}：{s.get('error') or ''}")
                        l["state"], l["seq"] = ("holding" if l["state"] != "off" else "off"), None
                # 掛單
                if l["state"] == "idle" and now >= l["cool"]:
                    self._place(l, l["side"], l["entry"], "entry")
                elif l["state"] == "holding" and now >= l["cool"]:
                    self._place(l, "Sell" if l["side"] == "Buy" else "Buy", l["exit"], "exit")

    def _place(self, l, side, price, state):
        try:
            l["seq"] = self.broker.place(self.q, side, price)
            l["state"] = state
            self._log(f"{l['id']} 掛{'進場' if state == 'entry' else '停利'}：{'買' if side == 'Buy' else '賣'} @ {price}")
        except Exception as e:
            self._fail(l, f"掛單失敗：{e}")

    def _fail(self, l, msg):
        l["fails"] += 1
        l["cool"] = time.time() + 30
        self._log(f"{l['id']} {msg}")
        if l["fails"] >= 3:
            if l["state"] in ("holding", "exit"):
                self._log(f"{l['id']} 連續失敗 3 次，停用此層（仍持有部位，請手動處理）")
            else:
                self._log(f"{l['id']} 連續失敗 3 次，停用此層")
            l["state"] = "off"

    def _stop_locked(self, reason):
        self.status, self.reason = "stopped", reason
        self.stop_ev.set()
        for l in self.levels:
            if l["seq"] and l["state"] in ("entry", "exit"):
                try:
                    self.broker.cancel(self.q, l["seq"])
                    self._log(f"{l['id']} 已刪除未成交委託")
                except Exception as e:
                    self._log(f"{l['id']} 刪單失敗：{e}（請到委託回報手動刪單）")
                l["state"] = "holding" if l["state"] == "exit" else "idle"
                l["seq"] = None
        held = [l for l in self.levels if l["state"] == "holding"]
        if held:
            self._log(f"策略已停止。仍持有 {len(held)} 格部位（{', '.join(l['id'] for l in held)}），未自動平倉。")
        else:
            self._log("策略已停止。")

    def stop(self, reason="手動停止"):
        with self.lock:
            if self.status == "running":
                self._stop_locked(reason)
        save_state(self)

    def snapshot(self):
        with self.lock:
            mult = multiplier(self.q)
            unreal = sum(((self.last - l["entryPx"]) if l["side"] == "Buy" else (l["entryPx"] - self.last)) * mult
                         for l in self.levels if l["entryPx"] is not None and self.last is not None)
            return {"params": self.q, "status": self.status, "reason": self.reason, "started": self.started,
                    "last": self.last, "trips": self.trips, "realized": round(self.realized), "fees": round(self.fees),
                    "unrealized": round(unreal), "net": round(self.realized + unreal - self.fees),
                    "levels": [{k: l[k] for k in ("id", "side", "entry", "exit", "state", "seq", "entryPx")} |
                               {"stateText": LEVEL_TEXT.get(l["state"], l["state"])} for l in self.levels],
                    "log": list(reversed(self.log[-80:]))}


_engine = None
_engine_lock = threading.Lock()


def save_state(engine):
    try:
        snap = engine.snapshot()
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


def start_engine(p, broker=None):
    global _engine
    q = normalize(p)
    if q["kind"] == "stock" and not S.find_account("stock", q["account"]) and broker is None:
        raise SpiderError("找不到證券帳號")
    if q["kind"] == "fut" and not S.find_account("futopt", q["account"]) and broker is None:
        raise SpiderError("找不到期貨帳號")
    with _engine_lock:
        if _engine and _engine.status == "running":
            raise SpiderError("已有策略執行中，請先停止")
        _engine = Engine(q, broker).start()
    return _engine.snapshot()


def stop_engine():
    with _engine_lock:
        if _engine:
            _engine.stop()
            return _engine.snapshot()
    return None


def engine_state():
    if _engine:
        return _engine.snapshot()
    try:   # 程式重啟前的最後狀態
        with open(STATE_PATH, encoding="utf-8") as f:
            s = json.load(f)
        if s.get("status") == "running":
            s["status"], s["reason"] = "stopped", "程式曾重新啟動，策略已停止；請到委託回報確認是否有未成交的網格委託"
        return s
    except Exception:
        return None
