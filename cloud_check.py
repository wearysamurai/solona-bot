#!/usr/bin/env python3
"""One check per run, for GitHub Actions. Places NO orders. Needs solana_signal.py."""
import datetime as dt, json, os
import solana_signal as s

STATE = "state.json"


def step(c, state, manual, today):
    """Return (messages, new_state) from closed candles and the saved state."""
    pos, last, msgs = state.get("pos"), state.get("last"), []
    new = [i for i in range(s.TREND, len(c)) if last is None or c[i][0] > last]
    if last is None:
        new = new[-1:]
    for i in new:
        t, o, high, low, close = c[i]
        if pos:
            if low <= pos["stop"]:
                msgs.append("SOL/USDT SELL - STOP LOSS %.2f was reached. Price now %.2f"
                            % (pos["stop"], c[-1][4]))
                pos = None
            elif high >= pos["target"]:
                msgs.append("SOL/USDT SELL - TAKE PROFIT %.2f was reached. Price now %.2f"
                            % (pos["target"], c[-1][4]))
                pos = None
        elif i == len(c) - 1 and s.signal(c, i):      # never send an old BUY
            risk = s.STOP_ATR * s.atr(c, i)
            pos = {"stop": close - risk, "target": close + s.TARGET_R * risk}
            msgs.append("SOL/USDT BUY signal (paper test)\nEntry about %.2f\nSTOP LOSS %.2f\n"
                        "TAKE PROFIT %.2f" % (close, pos["stop"], pos["target"]))
    if manual or state.get("day") != today:
        high, avg = s.levels(c, len(c) - 1)
        status = ("waiting for SELL, stop %.2f, target %.2f" % (pos["stop"], pos["target"])
                  if pos else "waiting for BUY, needs a close above %.2f and %.2f" % (high, avg))
        msgs.append("Bot is running. SOL %.2f, %s" % (c[-1][4], status))
    return msgs, {"pos": pos, "last": c[-1][0], "day": today}


def main():
    token, chat = os.environ["TELEGRAM_TOKEN"].strip(), os.environ["TELEGRAM_CHAT_ID"].strip()
    s.telegram_config = lambda: {"token": token, "chat_id": chat}
    state = {}
    if os.path.exists(STATE):
        with open(STATE) as fh:
            state = json.load(fh)
    msgs, state = step(s.fetch(1), state,
                       os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
                       dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
    for m in msgs:
        if not s.notify(m):
            raise SystemExit("Telegram failed; will try again next run.")
    with open(STATE, "w") as fh:
        json.dump(state, fh)
    print("OK, %d message(s) sent." % len(msgs))


if __name__ == "__main__":
    main()
