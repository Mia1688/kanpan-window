"""即時行情推播（富邦 WebSocket）

- 證券 / 期貨：aggregates 頻道（完整報價：成交、漲跌、開高低、五檔、量）
- 加權指數：indices 頻道（指數點位）
- 斷線自動重連（2→4→8…最多 30 秒）並重新訂閱
SDK 不會自動重連、也不保留訂閱，這些都在這裡處理。
"""
import json
import threading
import time

MAX_STOCK_SUBS = 250   # 官方上限每連線 300 個訂閱


class Streamer:
    def __init__(self, sdk):
        self.sdk = sdk
        self.lock = threading.RLock()
        self.quotes = {}          # (kind, symbol) -> dict；kind: stock / fut / fut_ah / index
        self.recv_at = {}         # (kind, symbol) -> 收到時間
        self.wanted = set()       # 需要訂閱的 (kind, symbol)
        self.subscribed = {"stock": set(), "fut": set()}
        self.connected = {"stock": False, "fut": False}
        self.backoff = {"stock": 0, "fut": 0}
        self.next_try = {"stock": 0, "fut": 0}
        self.last_msg = 0
        self.msg_count = 0
        self.last_error = None
        self.closed = threading.Event()
        ws = sdk.marketdata.websocket_client
        self.clients = {"stock": ws.stock, "fut": ws.futopt}
        for k, c in self.clients.items():
            c.on("message", lambda m, k=k: self._on_message(k, m))
            c.on("disconnect", lambda *a, k=k: self._on_disconnect(k, a))
            c.on("error", lambda e, k=k: self._on_error(k, e))
        threading.Thread(target=self._run, daemon=True).start()

    # ------------------------------------------------------------ 連線管理
    def _conn_of(self, kind):
        return "stock" if kind in ("stock", "index") else "fut"

    def _connect(self, c):
        try:
            self.clients[c].connect()
            with self.lock:
                self.connected[c] = True
                self.subscribed[c] = set()
                self.backoff[c] = 0
            self._subscribe_missing(c)
        except Exception as e:
            with self.lock:
                self.connected[c] = False
                self.last_error = f"{c} 連線失敗：{e}"
                self.backoff[c] = min(30, max(2, self.backoff[c] * 2))
                self.next_try[c] = time.time() + self.backoff[c]

    def _run(self):
        while not self.closed.is_set():
            for c in ("stock", "fut"):
                need = any(self._conn_of(k) == c for k, _ in list(self.wanted))
                if need and not self.connected[c] and time.time() >= self.next_try[c]:
                    self._connect(c)
                elif self.connected[c]:
                    self._subscribe_missing(c)
            self.closed.wait(1)

    def _on_disconnect(self, c, args):
        with self.lock:
            self.connected[c] = False
            self.subscribed[c] = set()
            self.last_error = f"{c} 推播斷線，重新連線中"
            self.backoff[c] = min(30, max(2, self.backoff[c] * 2))
            self.next_try[c] = time.time() + self.backoff[c]

    def _on_error(self, c, e):
        with self.lock:
            self.last_error = f"{c} 推播錯誤：{e}"

    # ------------------------------------------------------------ 訂閱
    def ensure(self, keys):
        with self.lock:
            stock_n = sum(1 for k, _ in self.wanted if k == "stock")
            for key in keys:
                if key in self.wanted:
                    continue
                if key[0] == "stock":
                    if stock_n >= MAX_STOCK_SUBS:
                        continue
                    stock_n += 1
                self.wanted.add(key)

    def _subscribe_missing(self, c):
        with self.lock:
            if not self.connected[c]:
                return
            todo = [k for k in self.wanted if self._conn_of(k[0]) == c and k not in self.subscribed[c]]
        client = self.clients[c]
        stocks = [s for k, s in todo if k == "stock"]
        try:
            if stocks:
                for i in range(0, len(stocks), 50):
                    client.subscribe({"channel": "aggregates", "symbols": stocks[i:i + 50]})
            for k, s in todo:
                if k == "index":
                    client.subscribe({"channel": "indices", "symbol": s})
                elif k == "fut":
                    client.subscribe({"channel": "aggregates", "symbol": s})
                elif k == "fut_ah":
                    client.subscribe({"channel": "aggregates", "symbol": s, "afterHours": True})
            with self.lock:
                self.subscribed[c].update(todo)
        except Exception as e:
            with self.lock:
                self.last_error = f"訂閱失敗：{e}"

    # ------------------------------------------------------------ 收訊
    def _on_message(self, c, m):
        try:
            msg = json.loads(m) if isinstance(m, str) else m
        except Exception:
            return
        ev = msg.get("event")
        now = time.time()
        with self.lock:
            self.last_msg = now
            if ev not in ("snapshot", "data"):
                return
            self.msg_count += 1
            d = msg.get("data") or {}
            sym, ch = d.get("symbol"), msg.get("channel")
            if not sym:
                return
            if ch == "indices":
                key = ("index", sym)
            elif c == "fut":
                key = ("fut_ah" if str(d.get("type", "")).endswith("_AH") else "fut", sym)
            else:
                key = ("stock", sym)
            cur = self.quotes.get(key)
            self.quotes[key] = {**cur, **d} if (cur and ev == "data") else dict(d)
            self.recv_at[key] = now

    # ------------------------------------------------------------ 查詢
    def get(self, kind, sym):
        with self.lock:
            if not self.connected[self._conn_of(kind)]:
                return None
            q = self.quotes.get((kind, sym))
            return dict(q) if q else None

    def status(self):
        with self.lock:
            live = any(self.connected.values())
            return {"live": live, "connected": dict(self.connected), "subs": len(self.wanted),
                    "msgs": self.msg_count, "lastMsgAgo": round(time.time() - self.last_msg, 1) if self.last_msg else None,
                    "error": None if live else self.last_error}

    def close(self):
        self.closed.set()
        for c in self.clients.values():
            try:
                c.disconnect()
            except Exception:
                pass
