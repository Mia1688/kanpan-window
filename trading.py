"""下單：證券 / 期貨 委託、查詢、刪單（含安全檢查）"""
import re
import threading
import time

from fubon_neo.constant import (BSAction, FutOptMarketType, FutOptOrderType, FutOptPriceType, MarketType,
                                OrderType, PriceType, TimeInForce)
from fubon_neo.sdk import FutOptOrder, Order

from core import (CONFIG, INTRADAY_LIMIT, S, acct_key, acct_label, enum_name, learn_broker_codes, live_quote,
                  market_status, near_month, refresh_inventory_soon)

STATUS_TEXT = {0: "預約單", 4: "傳送中", 8: "傳送中", 9: "逾時", 10: "委託成功", 30: "已刪單",
               40: "部分成交/餘刪", 50: "完全成交", 90: "失敗"}
SYMBOL_RE = re.compile(r"^[0-9A-Z]{2,10}$")

_ticker_cache = {}


class OrderError(Exception):
    pass


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 報價（下單視窗用）
def stock_info(symbol):
    st, _ = S.rest()
    q, src = live_quote("stock", symbol, lambda: st.intraday.quote(symbol=symbol))
    q["src"] = src
    t = _ticker_cache.get(symbol)
    if not t or time.time() - t[0] > 600:
        INTRADAY_LIMIT.acquire()
        tk = st.intraday.ticker(symbol=symbol)
        t = (time.time(), {k: tk.get(k) for k in ("name", "referencePrice", "limitUpPrice", "limitDownPrice",
                                                   "canDayTrade", "canBuyDayTrade", "securityType", "isAttention",
                                                   "isDisposition", "securityStatus")})
        _ticker_cache[symbol] = t
    return {"quote": q, "ticker": t[1]}


def fut_info(symbol=None, product=None):
    _, fo = S.rest()
    contract = None
    if not symbol:
        contract = near_month(fo, product or "TXF")
        symbol = contract["symbol"] if contract else None
    if not symbol:
        raise OrderError("找不到合約")
    _, sess = market_status()
    kw = {"session": "afterhours"} if sess == "afterhours" else {}
    q, src = live_quote("fut_ah" if sess == "afterhours" else "fut", symbol,
                        lambda: fo.intraday.quote(symbol=symbol, **kw))
    q["src"] = src
    return {"symbol": symbol, "contract": contract, "quote": q, "session": sess}


# ---------------------------------------------------------------- 結果轉換
STOCK_FIELDS = ["date", "seq_no", "order_no", "branch_no", "account", "stock_no", "buy_sell", "price_type", "price",
                "quantity", "after_qty", "filled_qty", "filled_money", "time_in_force", "order_type", "market_type",
                "status", "user_def", "last_time", "error_message", "is_pre_order"]
FUT_FIELDS = ["date", "seq_no", "order_no", "branch_no", "account", "symbol", "expiry_date", "buy_sell", "price_type",
              "price", "lot", "after_lot", "filled_lot", "filled_money", "time_in_force", "order_type", "market_type",
              "status", "user_def", "last_time", "error_message", "is_pre_order"]


def _to_dict(o, fields):
    d = {}
    for f in fields:
        v = getattr(o, f, None)
        d[f] = v if isinstance(v, (int, float, str, bool, type(None))) else enum_name(v)
    return d


def _cancellable(d, remain_key, filled_key):
    remain = (d.get(remain_key) or 0) - (d.get(filled_key) or 0)
    return d.get("status") in (0, 4, 8, 10) and remain > 0


# ---------------------------------------------------------------- 建立委託（只驗證、不送出）
def build_stock(p):
    acc = S.find_account("stock", p.get("account", ""))
    if not acc:
        raise OrderError("找不到證券帳號")
    symbol = str(p.get("symbol", "")).strip().upper()
    if not SYMBOL_RE.match(symbol):
        raise OrderError("股票代號格式錯誤")
    bs = {"Buy": BSAction.Buy, "Sell": BSAction.Sell}.get(p.get("side"))
    mkt = {"Common": MarketType.Common, "IntradayOdd": MarketType.IntradayOdd, "Odd": MarketType.Odd}.get(p.get("market"))
    ptype = {"Limit": PriceType.Limit, "Market": PriceType.Market, "LimitUp": PriceType.LimitUp,
             "LimitDown": PriceType.LimitDown, "Reference": PriceType.Reference}.get(p.get("priceType"))
    otype = {"Stock": OrderType.Stock, "Margin": OrderType.Margin, "Short": OrderType.Short,
             "DayTrade": OrderType.DayTrade}.get(p.get("orderType"))
    tif = {"ROD": TimeInForce.ROD, "IOC": TimeInForce.IOC, "FOK": TimeInForce.FOK}.get(p.get("tif"))
    if None in (bs, mkt, ptype, otype, tif):
        raise OrderError("委託條件不完整")
    qty_in = int(p.get("qty") or 0)
    if mkt == MarketType.Common:
        if not 1 <= qty_in <= CONFIG["max_stock_lots"]:
            raise OrderError(f"整股張數需介於 1 ~ {CONFIG['max_stock_lots']} 張（上限可在 config.json 調整）")
        quantity = qty_in * 1000
    else:
        if not 1 <= qty_in <= min(999, CONFIG["max_odd_shares"]):
            raise OrderError("零股股數需介於 1 ~ 999 股")
        quantity = qty_in
        if ptype == PriceType.Market:
            raise OrderError("零股不支援市價")
        if tif != TimeInForce.ROD:
            raise OrderError("零股僅支援 ROD")
        if otype != OrderType.Stock:
            raise OrderError("零股僅支援現股")
    if otype == OrderType.DayTrade and bs != BSAction.Sell:
        raise OrderError("「現沖先賣」只能是賣出；當沖買進請用現股")
    price = None
    if ptype == PriceType.Limit:
        pr = _f(p.get("price"))
        if not pr or pr <= 0:
            raise OrderError("請輸入限價")
        price = f"{pr:g}"
    order = Order(buy_sell=bs, symbol=symbol, price=price, quantity=quantity, market_type=mkt,
                  price_type=ptype, time_in_force=tif, order_type=otype, user_def=CONFIG["user_def"])
    return acc, order


def resolve_session(p):
    sess = p.get("session")
    if sess not in ("regular", "afterhours"):
        _, sess = market_status()
        sess = sess or "regular"
    return sess


def build_fut(p, session=None):
    acc = S.find_account("futopt", p.get("account", ""))
    if not acc:
        raise OrderError("找不到期貨帳號")
    symbol = str(p.get("symbol", "")).strip().upper()
    if not SYMBOL_RE.match(symbol):
        raise OrderError("合約代號格式錯誤")
    bs = {"Buy": BSAction.Buy, "Sell": BSAction.Sell}.get(p.get("side"))
    ptype = {"Limit": FutOptPriceType.Limit, "Market": FutOptPriceType.Market,
             "RangeMarket": FutOptPriceType.RangeMarket}.get(p.get("priceType"))
    otype = {"Auto": FutOptOrderType.Auto, "New": FutOptOrderType.New, "Close": FutOptOrderType.Close,
             "FdayTrade": FutOptOrderType.FdayTrade}.get(p.get("orderType"))
    tif = {"ROD": TimeInForce.ROD, "IOC": TimeInForce.IOC, "FOK": TimeInForce.FOK}.get(p.get("tif"))
    sess = session or resolve_session(p)
    mkt = FutOptMarketType.FutureNight if sess == "afterhours" else FutOptMarketType.Future
    if None in (bs, ptype, otype, tif):
        raise OrderError("委託條件不完整")
    if ptype == FutOptPriceType.Market and tif == TimeInForce.ROD:
        raise OrderError("期貨市價單請選 IOC 或 FOK")
    lots = int(p.get("qty") or 0)
    if not 1 <= lots <= CONFIG["max_fut_lots"]:
        raise OrderError(f"口數需介於 1 ~ {CONFIG['max_fut_lots']} 口（上限可在 config.json 調整）")
    price = None
    if ptype == FutOptPriceType.Limit:
        pr = _f(p.get("price"))
        if not pr or pr <= 0:
            raise OrderError("請輸入限價")
        price = f"{pr:g}"
    order = FutOptOrder(buy_sell=bs, symbol=symbol, price=price, lot=lots, market_type=mkt, price_type=ptype,
                        time_in_force=tif, order_type=otype, user_def=CONFIG["user_def"])
    return acc, order


# ---------------------------------------------------------------- 送出
_order_lock = threading.Lock()
_my_seq = set()   # 本程式送出的委託序號（預約單的 user_def 可能不會回傳）


def _check(r, fields):
    if not r.is_success:
        raise OrderError(r.message or "委託失敗")
    d = _to_dict(r.data, fields)
    _my_seq.add(d.get("seq_no"))
    if d.get("status") == 90:   # 券商/交易所拒絕（例如：時間未到）
        raise OrderError(d.get("error_message") or "委託失敗（券商拒絕）")
    return d


def place_stock(p):
    acc, order = build_stock(p)
    with _order_lock:
        r = S.sdk.stock.place_order(acc, order)
    refresh_inventory_soon()
    return _check(r, STOCK_FIELDS)


def place_fut(p, session=None):
    acc, order = build_fut(p, session)
    with _order_lock:
        r = S.sdk.futopt.place_order(acc, order)
    return _check(r, FUT_FIELDS)


# ---------------------------------------------------------------- 委託查詢 / 刪單
_learn_at = 0


def list_orders():
    global _learn_at
    if time.time() - _learn_at > 30:          # 從回報紀錄學習券商分公司代號
        _learn_at = time.time()
        learn_broker_codes()
    out = {"stock": [], "fut": [], "errors": []}
    for acc in S.stock_accounts:
        r = S.sdk.stock.get_order_results(acc)
        if r.is_success:
            for o in r.data or []:
                d = _to_dict(o, STOCK_FIELDS)
                d["acct"], d["acctLabel"] = acct_key(acc), acct_label(acc)
                d["statusText"] = STATUS_TEXT.get(d["status"], str(d["status"]))
                d["cancellable"] = _cancellable(d, "after_qty", "filled_qty")
                out["stock"].append(d)
        else:
            out["errors"].append(f"證券委託查詢：{r.message}")
    for acc in S.futopt_accounts:
        for mt in (FutOptMarketType.Future, FutOptMarketType.FutureNight):
            try:
                r = S.sdk.futopt.get_order_results(acc, mt)
            except Exception as e:
                out["errors"].append(f"期貨委託查詢：{e}")
                continue
            if r.is_success:
                for o in r.data or []:
                    d = _to_dict(o, FUT_FIELDS)
                    d["acct"], d["acctLabel"] = acct_key(acc), acct_label(acc)
                    d["statusText"] = STATUS_TEXT.get(d["status"], str(d["status"]))
                    d["cancellable"] = _cancellable(d, "after_lot", "filled_lot")
                    out["fut"].append(d)
            elif r.message and "查無" not in r.message:
                out["errors"].append(f"期貨委託查詢：{r.message}")
    mine = CONFIG["user_def"]
    for k in ("stock", "fut"):
        out[k].sort(key=lambda d: (d.get("last_time") or ""), reverse=True)
        for d in out[k]:
            d["mine"] = (d.get("user_def") or "").strip() == mine or d.get("seq_no") in _my_seq
    return out


def cancel(kind, key, seq_no):
    acc = S.find_account("stock" if kind == "stock" else "futopt", key)
    if not acc:
        raise OrderError("找不到帳號")
    if kind == "stock":
        r = S.sdk.stock.get_order_results(acc)
        targets = [o for o in (r.data or []) if o.seq_no == seq_no] if r.is_success else []
    else:
        targets = []
        for mt in (FutOptMarketType.Future, FutOptMarketType.FutureNight):
            r = S.sdk.futopt.get_order_results(acc, mt)
            if r.is_success:
                targets += [o for o in (r.data or []) if o.seq_no == seq_no]
    if not targets:
        raise OrderError("找不到這筆委託")
    with _order_lock:
        res = (S.sdk.stock if kind == "stock" else S.sdk.futopt).cancel_order(acc, targets[0])
    if not res.is_success:
        raise OrderError(res.message or "刪單失敗")
    return True
