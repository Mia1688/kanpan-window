"""預掛單：非交易時段的委託先存在本機，於下一個交易時段開始時自動送出

交易時段（台北時間，週一～週五；國定假日無法預知 → 被拒時會重試，超過時段則順延下一個交易日）
  證券 整股        08:30–13:30
  證券 盤中零股    09:00–13:30
  證券 盤後零股    13:40–14:30
  期貨 日盤        08:30–13:45
  期貨 夜盤        14:50–隔日 05:00
程式需保持開啟並維持登入，預掛單才會送出。
"""
import json
import os
import threading
import time
import uuid
from datetime import datetime, timedelta

import trading
from core import DATA_DIR, S, acct_label, now_tw

PATH = os.path.join(DATA_DIR, "preorders.json")
SEND_DELAY = timedelta(seconds=5)       # 開盤後延遲幾秒送出
RETRY_SEC = 30
MAX_ROLLS = 3                           # 最多順延幾個交易日（假日）
WEEK = "一二三四五六日"

WINDOWS = {
    ("stock", "Common"): [("regular", (8, 30), (13, 30), False)],
    ("stock", "IntradayOdd"): [("regular", (9, 0), (13, 30), False)],
    ("stock", "Odd"): [("regular", (13, 40), (14, 30), False)],
    ("fut", "regular"): [("regular", (8, 30), (13, 45), False)],
    ("fut", "afterhours"): [("afterhours", (14, 50), (5, 0), True)],
}
WINDOWS[("fut", "auto")] = WINDOWS[("fut", "regular")] + WINDOWS[("fut", "afterhours")]

_lock = threading.Lock()
_items = []
_started = False


# ---------------------------------------------------------------- 時段計算
def _key(p):
    if p.get("kind") == "fut":
        s = p.get("session")
        return ("fut", s if s in ("regular", "afterhours") else "auto")
    return ("stock", p.get("market") or "Common")


def _windows_around(p, now):
    tz = now.tzinfo
    out = []
    for offset in range(-1, 12):
        day = (now + timedelta(days=offset)).date()
        if day.weekday() >= 5:
            continue
        for sess, (oh, om), (ch, cm), overnight in WINDOWS[_key(p)]:
            start = datetime(day.year, day.month, day.day, oh, om, tzinfo=tz)
            end = datetime(day.year, day.month, day.day, ch, cm, tzinfo=tz) + (timedelta(days=1) if overnight else timedelta())
            out.append((start, end, sess))
    return sorted(out)


def window(p, now=None):
    """回傳 {'open': bool, 'session', 'start', 'end'}；未開盤時為下一個時段"""
    now = now or now_tw()
    wins = _windows_around(p, now)
    for start, end, sess in wins:
        if start <= now < end:
            return {"open": True, "session": sess, "start": start, "end": end}
    start, end, sess = next(w for w in wins if w[0] > now)
    return {"open": False, "session": sess, "start": start, "end": end}


def fmt_dt(dt):
    return f"{dt.month}/{dt.day}({WEEK[dt.weekday()]}) {dt:%H:%M}"


def window_info(p):
    w = window(p)
    return {"open": w["open"], "session": w["session"], "next": fmt_dt(w["start"] + (SEND_DELAY if not w["open"] else timedelta())),
            "sessionText": {"regular": "日盤", "afterhours": "夜盤"}.get(w["session"], "")}


# ---------------------------------------------------------------- 儲存
def _load():
    global _items
    try:
        with open(PATH, encoding="utf-8") as f:
            _items = json.load(f)
    except Exception:
        _items = []


def _save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


# ---------------------------------------------------------------- 新增 / 取消 / 列表
def add(p, display):
    kind = p.get("kind")
    if p.get("tif") != "ROD":
        raise trading.OrderError("預掛單請使用 ROD")
    if kind == "fut" and p.get("priceType") != "Limit":
        raise trading.OrderError("期貨預掛單請使用限價")
    if kind == "stock" and p.get("priceType") == "Market":
        raise trading.OrderError("預掛單不支援市價，請改用限價或漲停/跌停價")
    w = window(p)
    if w["open"]:
        raise trading.OrderError("目前為交易時段，請直接下單")
    # 先完整驗證（不送出）
    if kind == "stock":
        acc, _ = trading.build_stock(p)
    else:
        acc, _ = trading.build_fut(p, w["session"])
    run_at = w["start"] + SEND_DELAY
    item = {
        "id": uuid.uuid4().hex[:12], "created": now_tw().isoformat(timespec="seconds"),
        "payload": {k: v for k, v in p.items() if k not in ("confirm", "queue")},
        "session": w["session"], "runAt": run_at.isoformat(timespec="seconds"), "end": w["end"].isoformat(timespec="seconds"),
        "status": "pending", "attempts": 0, "rolls": 0, "message": "", "seqNo": None,
        "acctLabel": acct_label(acc), "name": display.get("name") or "",
    }
    with _lock:
        _items.append(item)
        _save()
    return {"queued": True, "id": item["id"], "runAt": fmt_dt(run_at)}


def cancel(item_id):
    with _lock:
        for it in _items:
            if it["id"] == item_id and it["status"] == "pending":
                it["status"], it["message"] = "cancelled", "已取消"
                _save()
                return True
    raise trading.OrderError("找不到可取消的預掛單")


STATUS_TEXT = {"pending": "等待送出", "sending": "送出中", "sent": "已送出", "failed": "失敗", "cancelled": "已取消"}


def listing():
    cutoff = now_tw() - timedelta(days=3)
    with _lock:
        out = []
        for it in reversed(_items):
            if it["status"] != "pending" and datetime.fromisoformat(it["created"]) < cutoff:
                continue
            p = it["payload"]
            unit = "口" if p.get("kind") == "fut" else ("張" if p.get("market") == "Common" else "股")
            out.append({**{k: it[k] for k in ("id", "status", "message", "seqNo", "acctLabel", "name", "session", "attempts")},
                        "statusText": STATUS_TEXT.get(it["status"], it["status"]),
                        "created": fmt_dt(datetime.fromisoformat(it["created"])),
                        "runAt": fmt_dt(datetime.fromisoformat(it["runAt"])),
                        "kind": p.get("kind"), "symbol": p.get("symbol"), "side": p.get("side"),
                        "qty": p.get("qty"), "unit": unit, "priceType": p.get("priceType"), "price": p.get("price"),
                        "market": p.get("market"), "orderType": p.get("orderType")})
        return out


# ---------------------------------------------------------------- 自動送出
def _process(it, now):
    run_at, end = datetime.fromisoformat(it["runAt"]), datetime.fromisoformat(it["end"])
    if now < run_at:
        return False
    p = it["payload"]
    if now >= end:                                  # 這個時段結束仍未送出（假日或未登入）→ 順延
        if it["rolls"] >= MAX_ROLLS:
            it["status"], it["message"] = "failed", f"連續 {MAX_ROLLS} 個時段未能送出：{it['message'] or '未登入或休市'}"
            return True
        w = window(p, now + timedelta(minutes=1))
        it["runAt"] = (w["start"] + SEND_DELAY).isoformat(timespec="seconds")
        it["end"], it["session"] = w["end"].isoformat(timespec="seconds"), w["session"]
        it["rolls"] += 1
        it["message"] = f"順延至 {fmt_dt(w['start'])}（{it['message'] or '前一時段未送出'}）"
        return True
    if not S.logged_in:
        it["message"] = "等待登入"
        return False
    kind = p.get("kind")
    if not S.find_account("stock" if kind == "stock" else "futopt", p.get("account", "")):
        it["message"] = "目前登入的帳號不符"
        return False
    it["attempts"] += 1
    try:
        r = trading.place_stock(p) if kind == "stock" else trading.place_fut(p, it["session"])
        it["status"], it["seqNo"] = "sent", r.get("seq_no")
        it["message"] = f"已送出（{trading.STATUS_TEXT.get(r.get('status'), r.get('status'))}）"
    except trading.OrderError as e:
        msg = str(e)
        if "時間" in msg or "稍待" in msg:          # 尚未開始收單 / 休市 → 稍後重試，時段結束則順延
            it["message"] = f"券商回覆：{msg}，{RETRY_SEC} 秒後重試"
            it["runAt"] = (now + timedelta(seconds=RETRY_SEC)).isoformat(timespec="seconds")
        else:
            it["status"], it["message"] = "failed", msg
    except Exception as e:                           # 連線問題 → 重試
        it["message"] = f"{type(e).__name__}: {e}，{RETRY_SEC} 秒後重試"
        it["runAt"] = (now + timedelta(seconds=RETRY_SEC)).isoformat(timespec="seconds")
        if it["attempts"] >= 20:
            it["status"] = "failed"
    return True


def _loop():
    while True:
        try:
            now = now_tw()
            with _lock:
                pending = [it for it in _items if it["status"] == "pending"]
            changed = False
            for it in pending:
                with _lock:
                    if it["status"] != "pending":
                        continue
                    changed |= _process(it, now)
            if changed:
                with _lock:
                    _save()
        except Exception:
            pass
        time.sleep(1)


def start():
    global _started
    if not _started:
        _started = True
        _load()
        threading.Thread(target=_loop, daemon=True).start()
