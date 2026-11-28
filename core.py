"""共用核心：路徑、登入狀態、頻率限制、看盤資料輪詢"""
VERSION = "1.6.0"
VERSION_DATE = "2026-11-28"
CHANGELOG = [
    ("1.6.0", "即時推播行情（WebSocket）、版號顯示、蛛網策略頁籤（回測 / 自動執行）"),
    ("1.5.0", "漲停時間與漲停快慢排序、ETF 前十大持股"),
    ("1.4.0", "exe 圖示、券商分公司代號、收盤後預掛單"),
    ("1.3.0", "單一 exe、左側頁籤、看盤下單合併、用金額追漲停"),
    ("1.2.0", "證券/期貨下單、漲停雷達、ETF 折溢價"),
    ("1.1.0", "看盤視窗：庫存、台指期、加權指數"),
]
import glob
import json
import os
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from fubon_neo.sdk import FubonSDK, Mode

# ---------------------------------------------------------------- 路徑（支援 PyInstaller 打包）
HERE = os.path.dirname(os.path.abspath(__file__))
FROZEN = getattr(sys, "frozen", False)
RES_DIR = getattr(sys, "_MEIPASS", HERE)                       # 唯讀資源（templates/static/測試憑證）
APP_DIR = os.path.dirname(sys.executable) if FROZEN else HERE   # 可寫入的程式資料夾
DATA_DIR = os.path.join(APP_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(os.path.join(APP_DIR, "certs"), exist_ok=True)   # 放憑證用（exe 旁邊）

TEST_CERT_DIR = os.path.join(RES_DIR, "certs_test")
TEST_URL = "wss://neoapitest.fbs.com.tw/TASP/XCPXWS"
TEST_IDS = ["41610792", "58581758"]
TEST_PASSWORD = "12345678"
INDEX_SYMBOL = "IX0001"
TW = timezone(timedelta(hours=8))

# ---------------------------------------------------------------- 設定檔
DEFAULT_CONFIG = {
    "port": 5001,
    "max_stock_lots": 10,        # 整股單筆上限（張）
    "max_odd_shares": 999,       # 零股單筆上限（股）
    "max_fut_lots": 2,           # 期貨單筆上限（口）
    "user_def": "KPWIN",         # 委託備註（≤10 英數字），方便辨識本程式送出的單
    "broker_codes": {},          # SDK 內部分公司代號 → 券商分公司代號（例 "20203": "9623"），會自動學習
}
CONFIG_PATH = os.path.join(APP_DIR, "config.json")


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return cfg


CONFIG = load_config()
_cfg_lock = threading.Lock()


def save_config():
    with _cfg_lock:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(CONFIG, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)


# ---------------------------------------------------------------- 券商分公司代號
# SDK 的 Account.branch_no 是富邦內部代號（如 20203），券商分公司代號（如 9623、期貨 F026000）
# 只出現在委託回報中；SDK 會把回報寫進執行資料夾的 log/notify.log.*，從這裡學習對照。
_COMP_RE = re.compile(r'"comp":"?(\d+)')
_COSY_RE = re.compile(r'"cosy_":"(\w{4,})"')


def learn_broker_codes():
    codes = CONFIG.setdefault("broker_codes", {})
    changed = False
    for d in {os.path.join(os.getcwd(), "log"), os.path.join(APP_DIR, "log")}:
        for f in glob.glob(os.path.join(d, "notify.log.*")):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if '"cosy_"' not in line:
                            continue
                        c, s = _COMP_RE.search(line), _COSY_RE.search(line)
                        if c and s and c.group(1) != "0" and codes.get(c.group(1)) != s.group(1):
                            codes[c.group(1)] = s.group(1)
                            changed = True
            except OSError:
                pass
    if changed:
        save_config()
    return codes


def broker_code(branch_no):
    return CONFIG.get("broker_codes", {}).get(str(branch_no), str(branch_no))


def acct_key(a):
    """內部使用的帳號鍵（SDK 內部分公司代號-帳號）"""
    return f"{a.branch_no}-{a.account}"


def acct_label(a):
    """顯示用：券商分公司代號-帳號"""
    return f"{broker_code(a.branch_no)}-{a.account}"


# ---------------------------------------------------------------- 工具
def now_tw():
    return datetime.now(TW)


def market_status(now=None):
    """(證券是否盤中, 期貨盤別 'regular'/'afterhours'/None)"""
    now = now or now_tw()
    wd, t = now.weekday(), now.hour * 60 + now.minute
    stock_open = wd < 5 and 9 * 60 <= t <= 13 * 60 + 30
    fut = None
    if wd < 5 and 8 * 60 + 45 <= t <= 13 * 60 + 45:
        fut = "regular"
    elif (wd < 5 and t >= 15 * 60) or (1 <= wd <= 5 and t <= 5 * 60):
        fut = "afterhours"
    return stock_open, fut


def cert_search_dirs():
    home = os.path.expanduser("~")
    return [r"C:\CAFubon", APP_DIR, os.path.join(APP_DIR, "certs"),
            os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents")]


def find_certs():
    found = []
    for d in cert_search_dirs():
        if not os.path.isdir(d):
            continue
        pattern = os.path.join(d, "**", "*.pfx") if d != APP_DIR else os.path.join(d, "*.pfx")
        for p in glob.glob(pattern, recursive=True):
            p = os.path.abspath(p)
            if "certs_test" not in p and "test_environment" not in p and p not in found:
                found.append(p)
    return found


def enum_name(v):
    return str(v).split(".")[-1] if v is not None else None


ORDER_TYPE_ZH = {"Stock": "現股", "Margin": "融資", "Short": "融券", "SBL": "借券", "DayTrade": "當沖"}


def pick_quote(q):
    if not q:
        return None
    last = q.get("lastPrice") or q.get("closePrice")
    ref = q.get("referencePrice") or q.get("previousClose")
    if last is None:
        last = ref
    total = q.get("total") or {}
    bids, asks = q.get("bids") or [], q.get("asks") or []
    ts_us = q.get("lastUpdated") or total.get("time") or (q.get("lastTrade") or {}).get("time")
    return {
        "ts": (ts_us / 1e6) if isinstance(ts_us, (int, float)) and ts_us > 1e12 else None,
        "symbol": q.get("symbol"), "name": q.get("name"), "date": q.get("date"),
        "last": last, "ref": ref, "prev": q.get("previousClose"),
        "change": q.get("change"), "changePct": q.get("changePercent"),
        "open": q.get("openPrice"), "high": q.get("highPrice"), "low": q.get("lowPrice"),
        "volume": total.get("tradeVolume"), "value": total.get("tradeValue"),
        "limitUp": bool(q.get("isLimitUpPrice")), "limitDown": bool(q.get("isLimitDownPrice")),
        "isClose": bool(q.get("isClose")),
        "bids": [{"p": b.get("price"), "s": b.get("size")} for b in bids[:5]],
        "asks": [{"p": a.get("price"), "s": a.get("size")} for a in asks[:5]],
    }


def candles_to_series(resp):
    data = (resp or {}).get("data") or []
    return [{"t": c.get("date"), "c": c.get("close")} for c in data if c.get("close") is not None]


# ---------------------------------------------------------------- 頻率限制（官方 intraday 300 次/分）
class RateLimiter:
    def __init__(self, per_min):
        self.per_min, self.ts, self.lock = per_min, deque(), threading.Lock()

    def acquire(self):
        while True:
            with self.lock:
                now = time.time()
                while self.ts and now - self.ts[0] > 60:
                    self.ts.popleft()
                if len(self.ts) < self.per_min:
                    self.ts.append(now)
                    return
                wait = 60 - (now - self.ts[0]) + 0.05
            time.sleep(wait)


INTRADAY_LIMIT = RateLimiter(270)
SNAPSHOT_LIMIT = RateLimiter(250)


# ---------------------------------------------------------------- 登入狀態
class Session:
    def __init__(self):
        self.lock = threading.RLock()
        self.sdk = None
        self.mode = None
        self.accounts = []
        self.stop = threading.Event()
        self.thread = None
        self.data = {}
        self.error = None
        self.stream = None

    @property
    def logged_in(self):
        return self.sdk is not None

    @property
    def stock_accounts(self):
        return [a for a in self.accounts if a.account_type == "stock"]

    @property
    def futopt_accounts(self):
        return [a for a in self.accounts if a.account_type == "futopt"]

    def find_account(self, kind, key):
        for a in (self.stock_accounts if kind == "stock" else self.futopt_accounts):
            if f"{a.branch_no}-{a.account}" == key:
                return a
        return None

    def rest(self):
        m = self.sdk.marketdata.rest_client
        return m.stock, m.futopt


S = Session()


def login(mode, pid, pwd, cert, cpwd):
    logout()
    sdk = FubonSDK(30, 2, url=TEST_URL) if mode == "test" else FubonSDK(30, 2)
    r = sdk.login(pid, pwd, cert, cpwd) if cpwd else sdk.login(pid, pwd, cert)
    if not r.is_success:
        try:
            sdk.logout()
        except Exception:
            pass
        return False, r.message or "登入失敗"
    sdk.init_realtime(Mode.Normal)     # Normal 模式才有 aggregates（完整報價）推播
    learn_broker_codes()
    from stream import Streamer
    with S.lock:
        S.sdk, S.mode, S.accounts = sdk, mode, list(r.data or [])
        S.stream = Streamer(sdk)
        S.data, S.error = {}, None
        S.stop = threading.Event()
        S.thread = threading.Thread(target=poll_loop, args=(sdk, S.stop), daemon=True)
        S.thread.start()
    return True, None


def logout():
    with S.lock:
        if S.thread:
            S.stop.set()
        sdk, S.sdk, S.thread, S.data, S.accounts = S.sdk, None, None, {}, []
        stream, S.stream = S.stream, None
    if stream:
        stream.close()
    if sdk:
        try:
            sdk.logout()
        except Exception:
            pass


# ---------------------------------------------------------------- 台指期近月
_near_cache = {}


def near_month(fo, product="TXF"):
    today = now_tw().strftime("%Y-%m-%d")
    hit = _near_cache.get(product)
    if hit and hit[0] == today:
        return hit[1]
    INTRADAY_LIMIT.acquire()
    t = fo.intraday.tickers(type="FUTURE", exchange="TAIFEX", session="REGULAR", product=product)
    cands = [x for x in t.get("data", []) if x.get("symbol", "").startswith(product)
             and "/" not in x.get("symbol", "") and (x.get("endDate") or "") >= today]
    cands.sort(key=lambda x: x.get("endDate") or "")
    c = cands[0] if cands else None
    _near_cache[product] = (today, c)
    return c


# ---------------------------------------------------------------- 庫存
def load_inventory(sdk, accounts):
    rows = {}
    for acc in accounts:
        inv = sdk.accounting.inventories(acc)
        if not inv.is_success:
            raise RuntimeError(f"庫存查詢失敗：{inv.message}")
        costs = {}
        try:
            un = sdk.accounting.unrealized_gains_and_loses(acc)
            if un.is_success:
                for u in un.data or []:
                    costs[(u.stock_no, enum_name(u.order_type))] = u.cost_price
        except Exception:
            pass
        for i in inv.data or []:
            odd = getattr(i, "odd", None)
            qty = (i.today_qty or 0) + ((odd.today_qty or 0) if odd else 0)
            if qty <= 0:
                continue
            raw = enum_name(i.order_type)
            key = (i.stock_no, raw)
            row = rows.setdefault(key, {"symbol": i.stock_no, "type": ORDER_TYPE_ZH.get(raw, raw), "rawType": raw,
                                        "qty": 0, "cost": costs.get(key),
                                        "account": f"{acc.branch_no}-{acc.account}"})
            row["qty"] += qty
    return sorted(rows.values(), key=lambda r: (r["symbol"], r["rawType"]))


# ---------------------------------------------------------------- 看盤輪詢
INVENTORY_REFRESH_SEC = 60
CANDLE_REFRESH_SEC = 30
_force_inventory = threading.Event()


def refresh_inventory_soon():
    _force_inventory.set()


def live_quote(kind, sym, rest_fn):
    """先用推播資料；沒有推播（未連線/尚未收到）時改用 REST。回傳 (quote, 來源)"""
    stream = S.stream
    if stream:
        stream.ensure([(kind, sym)])
        d = stream.get(kind, sym)
        if d:
            return pick_quote(d), "ws"
    INTRADAY_LIMIT.acquire()
    return pick_quote(rest_fn()), "rest"


def poll_loop(sdk, stop):
    """每秒整理一次看盤資料：推播優先，REST 補足（指數開高低、K 線、推播中斷時）"""
    st = sdk.marketdata.rest_client.stock
    fo = sdk.marketdata.rest_client.futopt
    holdings, inv_at, candles, candle_at, names = [], 0, {}, 0, {}
    idx_rest, idx_rest_at, rest_at = None, 0, {}

    def rest_due(key, sec):
        if time.time() - rest_at.get(key, 0) >= sec:
            rest_at[key] = time.time()
            return True
        return False

    last = {}
    while not stop.is_set():
        t0, err = time.time(), None
        try:
            if time.time() - inv_at > INVENTORY_REFRESH_SEC or _force_inventory.is_set():
                _force_inventory.clear()
                holdings = load_inventory(sdk, S.stock_accounts)
                inv_at = time.time()
            stream = S.stream
            txf = near_month(fo, "TXF")
            if stream:
                keys = [("index", INDEX_SYMBOL)] + [("stock", h["symbol"]) for h in holdings]
                if txf:
                    keys += [("fut", txf["symbol"]), ("fut_ah", txf["symbol"])]
                stream.ensure(keys)
            live = bool(stream and stream.status()["live"])
            rest_every = 1e9 if live else 3       # 推播正常時，REST 只做補充

            # 加權指數：REST 取開高低/昨收（每 15 秒），推播取最新點位
            if idx_rest is None or time.time() - idx_rest_at > (15 if live else 3):
                INTRADAY_LIMIT.acquire()
                idx_rest, idx_rest_at = pick_quote(st.intraday.quote(symbol=INDEX_SYMBOL)), time.time()
            idx = dict(idx_rest) if idx_rest else None
            idx_src = "rest"
            w = stream.get("index", INDEX_SYMBOL) if stream else None
            if idx and w and w.get("index") is not None:
                wts = (w.get("time") or 0) / 1e6
                if not idx.get("ts") or wts >= idx["ts"]:
                    idx["last"], idx["ts"], idx_src = w["index"], wts, "ws"
                    if idx.get("prev"):
                        idx["change"] = round(idx["last"] - idx["prev"], 2)
                        idx["changePct"] = round(idx["change"] / idx["prev"] * 100, 2)
                    idx["high"] = max(idx.get("high") or idx["last"], idx["last"])
                    idx["low"] = min(idx.get("low") or idx["last"], idx["last"])
            if idx:
                idx["src"] = idx_src

            # 台指期 日盤 / 夜盤
            fut = {"contract": txf, "regular": None, "afterhours": None}
            if txf:
                sym = txf["symbol"]
                for sess, kind, kw in (("regular", "fut", {}), ("afterhours", "fut_ah", {"session": "afterhours"})):
                    d = stream.get(kind, sym) if stream else None
                    if d:
                        fut[sess] = {**pick_quote(d), "src": "ws"}
                    elif rest_due(("fut", sess), rest_every) or ("fut", sess) not in last:
                        try:
                            INTRADAY_LIMIT.acquire()
                            fut[sess] = {**pick_quote(fo.intraday.quote(symbol=sym, **kw)), "src": "rest"}
                            last[("fut", sess)] = fut[sess]
                        except Exception:
                            pass
                    else:
                        fut[sess] = last.get(("fut", sess))

            # 走勢小圖（每 30 秒）
            if time.time() - candle_at > CANDLE_REFRESH_SEC:
                try:
                    INTRADAY_LIMIT.acquire()
                    candles["index"] = candles_to_series(st.intraday.candles(symbol=INDEX_SYMBOL))
                except Exception:
                    pass
                if txf:
                    _, sess = market_status()
                    try:
                        INTRADAY_LIMIT.acquire()
                        kw = {"session": "afterhours"} if sess == "afterhours" else {}
                        candles["fut"] = candles_to_series(fo.intraday.candles(symbol=txf["symbol"], **kw))
                    except Exception:
                        pass
                candle_at = time.time()

            # 庫存持股
            rows = []
            for h in holdings:
                d = stream.get("stock", h["symbol"]) if stream else None
                if d:
                    qt = {**pick_quote(d), "src": "ws"}
                elif rest_due(("stock", h["symbol"]), rest_every) or ("stock", h["symbol"]) not in last:
                    try:
                        INTRADAY_LIMIT.acquire()
                        qt = {**pick_quote(st.intraday.quote(symbol=h["symbol"])), "src": "rest"}
                        last[("stock", h["symbol"])] = qt
                    except Exception as e:
                        qt, err = None, f"{h['symbol']} 行情失敗：{e}"
                else:
                    qt = last.get(("stock", h["symbol"]))
                names[h["symbol"]] = (qt or {}).get("name") or names.get(h["symbol"], "")
                rows.append({**h, "name": names[h["symbol"]], "quote": qt})

            stock_open, fut_sess = market_status()
            feed = stream.status() if stream else {"live": False}
            with S.lock:
                if stop.is_set():
                    break
                S.data = {"updated": now_tw().strftime("%H:%M:%S"), "holdings": rows, "index": idx,
                          "futures": fut, "candles": candles, "stockOpen": stock_open,
                          "futSession": fut_sess, "mode": S.mode, "feed": feed, "serverTs": time.time()}
                S.error = err
        except Exception as e:
            with S.lock:
                S.error = f"{type(e).__name__}: {e}"
            if "429" in str(e):
                stop.wait(60)
                continue
        stop.wait(max(0.2, 1.0 - (time.time() - t0)))
