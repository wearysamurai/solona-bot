#!/usr/bin/env python3
"""Solana (SOL/USDT) signal checker. Reads public Binance prices. Places NO orders.

  python solana_signal.py                           signal now + past test
  python solana_signal.py --money 500 --risk 5      size a trade
  python solana_signal.py --watch                   check after every 15-minute candle
"""
import argparse, datetime as dt, json, os, time, urllib.parse, urllib.request

URL = "https://data-api.binance.vision/api/v3/klines?symbol=SOLUSDT&interval=15m&limit=1000"
STEP = 15 * 60 * 1000
PRICE_URL = "https://data-api.binance.vision/api/v3/ticker/price?symbol=SOLUSDT"
POSITION = os.path.join(os.path.dirname(os.path.abspath(__file__)), "position.json")
TELEGRAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "telegram.json")


def telegram_config():
    try:
        with open(TELEGRAM, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def telegram_call(method, **data):
    token = telegram_config().get("token", "")
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    with urllib.request.urlopen(url, urllib.parse.urlencode(data).encode(), timeout=30) as r:
        return json.load(r)


def notify(text):
    """Send to the Telegram group, if telegram.json is set up. Never stops the watch."""
    try:
        chat = telegram_config().get("chat_id")
        if not chat:
            return False
        telegram_call("sendMessage", chat_id=chat, text=text)
        return True
    except (OSError, ValueError) as e:
        print("Telegram message failed:", e)
        return False


def find_chat_id():
    seen = {}
    for u in telegram_call("getUpdates").get("result", []):
        chat = (u.get("message") or u.get("my_chat_member") or {}).get("chat")
        if chat:
            seen[chat["id"]] = chat.get("title") or chat.get("first_name")
    for cid, name in seen.items():
        print("chat_id %s  (%s)" % (cid, name))
    if not seen:
        print("Nothing found. Send /start in your group, then run this again.")
FEE = 0.001      # 0.1% per side; change to your exchange's fee
LOOKBACK = 20    # breakout above the highest high of this many candles
TREND = 200      # only buy when price is above this average
STOP_ATR = 2.0   # stop distance = 2 x average candle range
TARGET_R = 2.0   # target = 2 x the risk


def fetch(pages):
    rows, end = [], None
    for _ in range(pages):
        url = URL + ("&endTime=%d" % end if end else "")
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.load(r)
        if not batch:
            break
        rows = batch + rows
        end = batch[0][0] - 1
    now = time.time() * 1000
    return [(k[0], float(k[1]), float(k[2]), float(k[3]), float(k[4]))
            for k in rows if k[6] < now]          # closed candles only


def atr(c, i, n=14):
    return sum(max(c[j][2] - c[j][3], abs(c[j][2] - c[j-1][4]), abs(c[j][3] - c[j-1][4]))
               for j in range(i - n + 1, i + 1)) / n


def levels(c, i):
    """(price to break, trend average) for candle i."""
    return (max(x[2] for x in c[i - LOOKBACK:i]),
            sum(x[4] for x in c[i - TREND + 1:i + 1]) / TREND)


def signal(c, i):
    high, avg = levels(c, i)
    prev_high = max(x[2] for x in c[i - LOOKBACK - 1:i - 1])
    return c[i][4] > high and c[i-1][4] <= prev_high and c[i][4] > avg


def backtest(c):
    """Buy at the next open; if stop and target are in one candle, count the stop."""
    trades, i = [], TREND
    while i < len(c) - 1:
        if not signal(c, i):
            i += 1
            continue
        entry = c[i + 1][1]
        risk = STOP_ATR * atr(c, i)
        stop, target = entry - risk, entry + TARGET_R * risk
        exit_price, j = None, i + 1
        while j < len(c):
            _, o, h, low, _ = c[j]
            if low <= stop:
                exit_price = min(o, stop)
                break
            if h >= target:
                exit_price = target
                break
            j += 1
        if exit_price is None:
            break                                   # still open, not counted
        pnl = exit_price - entry - FEE * (entry + exit_price)
        trades.append(pnl / risk)
        i = j + 1
    return trades


def report(c, money, risk_money):
    i = len(c) - 1
    price = c[i][4]
    when = dt.datetime.fromtimestamp((c[i][0] + STEP) / 1000).strftime("%Y-%m-%d %H:%M")
    high, avg = levels(c, i)
    print("\nSOL/USDT %.2f  (candle closed %s, your time)" % (price, when))
    if signal(c, i):
        risk = STOP_ATR * atr(c, i)
        stop = price - risk
        loss_per_coin = risk + FEE * (price + stop)
        qty = min(risk_money / loss_per_coin, money / (price * (1 + FEE)))
        print("SIGNAL: BUY (rule matched, not a promise)")
        print("  entry about %.2f | STOP LOSS %.2f | TAKE PROFIT %.2f" % (price, stop, price + TARGET_R * risk))
        print("  buy %.3f SOL = $%.2f | loss at stop about $%.2f" % (qty, qty * price, qty * loss_per_coin))
    else:
        print("NO SIGNAL. Wait.")
        print("  needs a new close above %.2f while above the trend average %.2f" % (high, avg))


def history(c):
    t = backtest(c)
    days = len(c) * 15 / 1440
    print("\nPast test, last %.0f days, fees included: %d trades" % (days, len(t)))
    if t:
        wins = sum(x > 0 for x in t)
        print("  won %d (%.0f%%) | total %+.1f R | average %+.2f R per trade"
              % (wins, 100 * wins / len(t), sum(t), sum(t) / len(t)))
        print("  (1 R = the money risked on one trade)")
        if sum(t) <= 0:
            print("  WARNING: this rule LOST money in this period. Do not trade it with real money.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--money", type=float, default=100.0)
    p.add_argument("--risk", type=float, default=2.0)
    p.add_argument("--watch", action="store_true")
    p.add_argument("--chat-id", action="store_true", help="show your Telegram group id")
    p.add_argument("--test-telegram", action="store_true")
    a = p.parse_args()
    if a.chat_id:
        return find_chat_id()
    if a.test_telegram:
        print("Sent." if notify("Test: Solana signals are connected.") else "Not sent. Check telegram.json.")
        return
    if a.money <= 0 or a.risk <= 0:
        p.error("--money and --risk must be above 0")
    c = fetch(9)
    if len(c) < TREND + 50:
        raise SystemExit("Not enough price data.")
    history(c)
    if not a.watch:
        report(c, a.money, a.risk)
        return
    watch(c, a.money, a.risk)


def load_position():
    try:
        with open(POSITION) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None


def price_now():
    with urllib.request.urlopen(PRICE_URL, timeout=30) as r:
        return float(json.load(r)["price"])


def check_sell(pos, price):
    """SELL message if the price reached the stop or the target, else None."""
    if price <= pos["stop"]:
        return "SELL NOW - STOP LOSS: price %.2f is at or below %.2f" % (price, pos["stop"])
    if price >= pos["target"]:
        return "SELL NOW - TAKE PROFIT: price %.2f is at or above %.2f" % (price, pos["target"])
    return None


def watch(c, money, risk_money):
    """Every minute: SELL check while holding, BUY check on each new candle."""
    seen = None
    print("\nWatching. Keep this window open. Ctrl+C to stop.")
    while True:
        try:
            pos = load_position()
            if pos:
                price = price_now()
                msg = check_sell(pos, price)
                now = dt.datetime.now().strftime("%H:%M")
                if msg:
                    print("\a%s  %s" % (now, msg))
                    notify("SOL/USDT " + msg)
                    os.remove(POSITION)
                    print("Signals for a new BUY continue.")
                else:
                    print("%s  holding | price %.2f | stop %.2f | target %.2f"
                          % (now, price, pos["stop"], pos["target"]))
            else:
                if seen is not None:
                    c = fetch(1)
                if c[-1][0] != seen:
                    seen = c[-1][0]
                    report(c, money, risk_money)
                    i = len(c) - 1
                    if signal(c, i):
                        risk = STOP_ATR * atr(c, i)
                        notify("SOL/USDT BUY signal\nEntry about %.2f\nSTOP LOSS %.2f\nTAKE PROFIT %.2f"
                               % (c[i][4], c[i][4] - risk, c[i][4] + TARGET_R * risk))
                        with open(POSITION, "w") as fh:
                            json.dump({"stop": c[i][4] - risk,
                                       "target": c[i][4] + TARGET_R * risk}, fh)
                        print("\aNow watching for SELL. If you did NOT buy, delete position.json")
        except (OSError, ValueError) as e:
            print("Could not get prices, will retry:", e)
        time.sleep(60)


if __name__ == "__main__":
    main()
