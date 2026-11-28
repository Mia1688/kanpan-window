"""看盤視窗 — 富邦新一代 API

頁籤：看盤（庫存 / 台指期 / 加權指數）· 下單（證券 / 期貨）· 漲停雷達 · ETF 折溢價
執行： .venv\\Scripts\\python.exe app.py   （打包版：雙擊 看盤視窗.exe）
密碼僅在瀏覽器輸入、只用於登入，不會被儲存。
"""
import os
import socket
import threading
import time
import traceback
import urllib.request
import webbrowser

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

import etf
import preorder
import screener
import spider
import trading
from core import (CHANGELOG, CONFIG, FROZEN, RES_DIR, S, TEST_CERT_DIR, TEST_IDS, TEST_PASSWORD, VERSION, VERSION_DATE,
                  acct_key, acct_label, find_certs, login, logout)

app = Flask(__name__, template_folder=os.path.join(RES_DIR, "templates"),
            static_folder=os.path.join(RES_DIR, "static"))
PORT = int(os.environ.get("KPWIN_PORT") or CONFIG.get("port", 5001))
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


# ---------------------------------------------------------------- 安全：只接受本機、API 需自訂標頭（防跨站送單）
@app.before_request
def guard():
    if request.host not in ALLOWED_HOSTS:
        abort(403)
    if request.path.startswith("/api/") and request.method != "GET":
        if request.headers.get("X-KPWIN") != "1" or not request.is_json:
            abort(403)


def need_login():
    if not S.logged_in:
        abort(401)


def ok(data=None, **kw):
    return jsonify({"ok": True, "data": data, **kw})


def fail(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


# ---------------------------------------------------------------- 頁面
@app.route("/")
def index():
    if not S.logged_in:
        return redirect(url_for("login_page"))
    return render_template(
        "dashboard.html", mode=S.mode, user=(S.accounts[0].name if S.accounts else ""),
        stock_accounts=[{"key": acct_key(a), "label": acct_label(a)} for a in S.stock_accounts],
        fut_accounts=[{"key": acct_key(a), "label": acct_label(a)} for a in S.futopt_accounts],
        cfg={k: CONFIG[k] for k in ("max_stock_lots", "max_odd_shares", "max_fut_lots", "user_def")})


@app.route("/login", methods=["GET", "POST"])
def login_page():
    mode = request.args.get("mode", "prod")
    mode = mode if mode in ("prod", "test") else "prod"
    certs = find_certs()
    default_cert = next((c for c in certs if not os.path.basename(c).upper().startswith("CAP-")),
                        certs[0] if certs else "")
    ctx = {"mode": mode, "certs": certs, "cert": default_cert, "pid": "", "error": None,
           "test_ids": TEST_IDS, "test_pwd": TEST_PASSWORD, "manual": ""}
    if request.method == "POST":
        f = request.form
        if mode == "test":
            pid = f.get("pid") if f.get("pid") in TEST_IDS else TEST_IDS[0]
            cert = os.path.join(TEST_CERT_DIR, f"{pid}.pfx")
            pwd = cpwd = TEST_PASSWORD
        else:
            pwd, cpwd = f.get("pwd", ""), f.get("cpwd", "")
            pid = f.get("pid", "").strip().upper()
            manual = f.get("manual", "").strip().strip('"')
            cert = manual if manual else (f.get("cert", "") if f.get("cert", "") in certs else "")
            ctx["manual"] = manual
        ctx.update(pid=pid, cert=cert or default_cert)
        if not cert or not os.path.isfile(cert) or not cert.lower().endswith(".pfx"):
            ctx["error"] = "找不到憑證檔（需為 .pfx）"
        else:
            try:
                success, msg = login(mode, pid, pwd, cert, cpwd)
                if success:
                    return redirect(url_for("index"))
                ctx["error"] = msg
            except Exception as e:
                ctx["error"] = f"{type(e).__name__}: {e}"
    return render_template("login.html", **ctx)


@app.route("/logout", methods=["POST"])
def logout_route():
    try:
        spider.stop_engine()        # 登出前先停止策略並刪除網格委託
    except Exception:
        pass
    logout()
    return redirect(url_for("login_page"))


# ---------------------------------------------------------------- 看盤
@app.route("/api/data")
def api_data():
    if not S.logged_in:
        return jsonify({"loggedIn": False}), 401
    with S.lock:
        return jsonify({"loggedIn": True, "error": S.error, **S.data})


# ---------------------------------------------------------------- 下單
@app.route("/api/stock/info")
def api_stock_info():
    need_login()
    sym = request.args.get("symbol", "").strip().upper()
    if not trading.SYMBOL_RE.match(sym):
        return fail("股票代號格式錯誤")
    try:
        return ok(trading.stock_info(sym))
    except Exception as e:
        return fail(f"查價失敗：{e}")


@app.route("/api/fut/info")
def api_fut_info():
    need_login()
    sym = request.args.get("symbol", "").strip().upper() or None
    prod = request.args.get("product", "TXF").strip().upper()
    if sym and not trading.SYMBOL_RE.match(sym):
        return fail("合約代號格式錯誤")
    if prod not in ("TXF", "MXF", "TMF"):
        prod = "TXF"
    try:
        return ok(trading.fut_info(sym, prod))
    except Exception as e:
        return fail(f"查價失敗：{e}")


@app.route("/api/window")
def api_window():
    need_login()
    a = request.args
    p = {"kind": a.get("kind", "stock"), "market": a.get("market", "Common"), "session": a.get("session", "auto")}
    return ok(preorder.window_info(p))


@app.route("/api/order", methods=["POST"])
def api_order():
    need_login()
    p = request.get_json(silent=True) or {}
    if p.get("confirm") is not True:
        return fail("未確認委託")
    if p.get("kind") not in ("stock", "fut"):
        return fail("未知的委託類型")
    try:
        if not preorder.window(p)["open"]:
            if p.get("queue") is not True:
                return fail("目前非交易時段，請以預掛單送出")
            return ok(preorder.add(p, {"name": p.get("name")}))
        return ok(trading.place_stock(p) if p["kind"] == "stock" else trading.place_fut(p))
    except trading.OrderError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"{type(e).__name__}: {e}", 500)


@app.route("/api/preorders")
def api_preorders():
    need_login()
    return ok(preorder.listing())


@app.route("/api/preorders/cancel", methods=["POST"])
def api_preorders_cancel():
    need_login()
    p = request.get_json(silent=True) or {}
    try:
        preorder.cancel(str(p.get("id", "")))
        return ok()
    except trading.OrderError as e:
        return fail(str(e))


@app.route("/api/orders")
def api_orders():
    need_login()
    try:
        return ok(trading.list_orders())
    except Exception as e:
        return fail(f"委託查詢失敗：{e}", 500)


@app.route("/api/cancel", methods=["POST"])
def api_cancel():
    need_login()
    p = request.get_json(silent=True) or {}
    try:
        trading.cancel(p.get("kind"), p.get("account", ""), p.get("seq_no", ""))
        return ok()
    except trading.OrderError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"{type(e).__name__}: {e}", 500)


# ---------------------------------------------------------------- 漲停雷達
@app.route("/api/screener")
def api_screener():
    need_login()
    a = request.args
    try:
        markets = tuple(m for m in a.get("markets", "TSE,OTC").split(",") if m in ("TSE", "OTC")) or ("TSE",)
        return ok(screener.scan(min_pct=float(a.get("minPct", 7)), min_vol=int(a.get("minVol", 500)),
                                include_etf=a.get("etf") == "1", include_limit=a.get("limit", "1") == "1",
                                markets=markets, sort=a.get("sort", "time")))
    except Exception as e:
        return fail(f"快照取得失敗：{e}", 500)


# ---------------------------------------------------------------- ETF 折溢價
@app.route("/api/etf")
def api_etf():
    need_login()
    return ok(etf.summary())


@app.route("/api/etf/<code>")
def api_etf_detail(code):
    need_login()
    return ok(etf.detail(code.upper()[:10]))


@app.context_processor
def inject_version():
    return {"version": VERSION, "version_date": VERSION_DATE, "changelog": CHANGELOG}


@app.route("/api/version")
def api_version():
    return jsonify({"version": VERSION, "date": VERSION_DATE, "changelog": CHANGELOG})


# ---------------------------------------------------------------- 蛛網策略
def _spider_call(fn):
    need_login()
    try:
        return ok(fn(request.get_json(silent=True) or {}))
    except spider.SpiderError as e:
        return fail(str(e))
    except trading.OrderError as e:
        return fail(str(e))
    except Exception as e:
        return fail(f"{type(e).__name__}: {e}", 500)


@app.route("/api/spider/preview", methods=["POST"])
def api_spider_preview():
    def run(b):
        q = spider.normalize(b.get("params") or {})
        return {"params": q, "levels": spider.build_levels(q), "perTrip": round(q["step"] * spider.multiplier(q))}
    return _spider_call(run)


@app.route("/api/spider/backtest", methods=["POST"])
def api_spider_backtest():
    def run(b):
        q = spider.normalize(b.get("params") or {})
        days = max(0, min(20, int(b.get("days", 5))))
        bars, tf = spider.fetch_bars(q, days)
        res = spider.backtest(q, bars)
        res["stats"]["timeframe"], res["params"] = tf, q
        return res
    return _spider_call(run)


@app.route("/api/spider/start", methods=["POST"])
def api_spider_start():
    def run(b):
        if b.get("confirm") is not True:
            raise spider.SpiderError("未確認啟動")
        return spider.start_engine(b.get("params") or {})
    return _spider_call(run)


@app.route("/api/spider/stop", methods=["POST"])
def api_spider_stop():
    return _spider_call(lambda b: spider.stop_engine())


@app.route("/api/spider/state")
def api_spider_state():
    need_login()
    return ok(spider.engine_state())


@app.route("/api/etf/<code>/holdings")
def api_etf_holdings(code):
    need_login()
    code = code.upper()[:10]
    if not trading.SYMBOL_RE.match(code):
        return fail("代號格式錯誤")
    try:
        return ok(etf.holdings(code))
    except Exception as e:
        return fail(f"持股資料取得失敗：{e}", 500)


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def already_running(url):
    """5001 埠上是否已經是看盤視窗"""
    try:
        with urllib.request.urlopen(url + "login", timeout=3) as r:
            return "看盤視窗" in r.read().decode("utf-8", "ignore")
    except Exception:
        return False


def main():
    url = f"http://127.0.0.1:{PORT}/"
    if port_in_use(PORT):
        if already_running(url):
            print("看盤視窗已經在執行中，直接開啟瀏覽器…")
            webbrowser.open(url)
            time.sleep(3)
            return
        raise RuntimeError(f"連接埠 {PORT} 已被其他程式占用。請關閉該程式，或修改 config.json 的 port（例如 5002）後再開啟。")
    etf.start()
    preorder.start()
    print(f"看盤視窗 v{VERSION}（{VERSION_DATE}）啟動中… 請用瀏覽器開啟 {url}  （關閉此視窗即結束程式）")
    if FROZEN or os.environ.get("KPWIN_OPEN") == "1":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # 打包版：發生錯誤時不要讓視窗一閃就關，顯示原因
        print("\n啟動失敗：")
        traceback.print_exc()
        if FROZEN:
            input("\n請截圖此畫面，按 Enter 關閉…")
        raise SystemExit(1)
