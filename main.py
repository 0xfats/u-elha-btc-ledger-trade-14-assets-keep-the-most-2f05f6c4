# BTC Ledger bot — dislocation-only trend rider (Python 3.13, standard library only).
#
# Strategy (see STRATEGY.md for the full reasoning and validation):
#   Per asset (ETH, SOL, RAY vs BTC) keep an independent slot of up to 34% of
#   total holdings. Buy when the asset jumps: its 8-step (2h) log return exceeds
#   +2.0%, at least 2 of the 3 assets show an 8-step return above +1.2% (the
#   move is a common BTC move, not one asset's noise), and the asset is not in a
#   clear downtrend (8-step MA not more than 0.5% below its 48-step MA).
#   Sell the whole position when the fast MA falls below the slow MA, or when
#   the price falls 5% below its peak since entry (trailing stop).
#   Nothing else trades. On the practice window this made 3 trades.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle line per asset per
# 15-minute step on stdin, answered with exactly one JSON decision line on
# stdout before the next line is read. Fills happen at the next candle's open,
# so the bot mirrors the ledger itself: it tracks its BTC balance, its
# quantities, and its pending orders, applying each fill when the asset's next
# line arrives (t == pending t + 15 min) and treating a later line as a
# rejected order. All prices are exact integers (pBTC); only log returns and
# moving averages use floats, and the bot is fully deterministic (no random
# input anywhere).

import json
import math
import sys

STEP_MS = 15 * 60_000
START_PBTC = 10 ** 12
FEE_NUM = 9970  # a fill keeps 9970/10000 of the gross (0.3% fee)

ASSETS = ("ETH", "SOL", "RAY")

# Strategy parameters (fitted on the practice window, stress-checked on
# block-bootstrapped, sign-flipped and time-rotated copies — see STRATEGY.md).
MOM_STEPS = 8        # momentum lookback, in 15-minute steps (2h)
ENTRY_RET = 0.020    # own 8-step log return needed to buy
CONFIRM_RET = 0.012  # 8-step log return each confirming asset needs
CONFIRM_N = 2        # how many of the 3 assets must confirm
SLOW_STEPS = 48      # slow moving average, in steps (12h)
FAST_STEPS = 8       # fast moving average, in steps (2h)
VETO_GAP = 0.005     # block entry only if fast MA is this far below slow MA
TRAIL_STOP = 0.05    # sell if price falls this far below its peak since entry
BUY_PCT = 34         # target size per asset, in percent of total holdings
MIN_PCT = 20         # the protocol's minimum trade size

HOLD = {"action": "hold"}


def value_pbtc(qty, price):
    """floor(qty * price / 10^12): the pBTC value of qty units at price."""
    return qty * price // 10 ** 12


class Bot:
    def __init__(self):
        # Ledger mirror (integers, exactly as the harness computes them).
        self.btc = START_PBTC
        self.qty = {a: 0 for a in ASSETS}
        self.last_close = {a: None for a in ASSETS}
        # Pending orders: asset -> {"side": "buy"/"sell", "t": int,
        # "spend": int} for buys or {"qty": int} for sells.
        self.pending = {}
        # Price history per asset: log closes, oldest first.
        self.hist = {a: [] for a in ASSETS}
        # Per-asset trade state: peak log close since entry.
        self.peak = {a: None for a in ASSETS}

    def total_holdings(self):
        total = self.btc
        for a in ASSETS:
            if self.qty[a] and self.last_close[a] is not None:
                total += value_pbtc(self.qty[a], self.last_close[a])
        return total

    def pending_buy_spend(self):
        return sum(
            o["spend"] for o in self.pending.values() if o["side"] == "buy"
        )

    def apply_pending(self, asset, line):
        """Apply (or reject) this asset's pending order now that its next line
        has arrived. A fill happens at this line's open, only when this line
        is the very next step; a later line means the order was rejected."""
        order = self.pending.get(asset)
        if order is None:
            return
        if line["t"] != order["t"] + STEP_MS:
            del self.pending[asset]
            return
        open_price = line["open"]
        if order["side"] == "buy":
            bought = (order["spend"] * FEE_NUM // 10000) * 10 ** 12 // open_price
            if bought > 0:
                self.btc -= order["spend"]
                self.qty[asset] += bought
        else:
            proceeds = value_pbtc(order["qty"], open_price) * FEE_NUM // 10000
            self.btc += proceeds
            self.qty[asset] -= order["qty"]
        del self.pending[asset]

    def decide(self, line):
        asset = line["asset"]
        close = line["close"]
        log_close = math.log(close)
        hist = self.hist[asset]
        hist.append(log_close)

        holding = self.qty[asset] > 0
        if holding:
            if self.peak[asset] is None:
                self.peak[asset] = log_close
            elif log_close > self.peak[asset]:
                self.peak[asset] = log_close
        elif self.peak[asset] is not None:
            self.peak[asset] = None

        if len(hist) < max(SLOW_STEPS, MOM_STEPS) + 1:
            return HOLD

        slow_ma = sum(hist[-SLOW_STEPS:]) / SLOW_STEPS
        fast_ma = sum(hist[-FAST_STEPS:]) / FAST_STEPS

        # Exit: trend reversal or trailing stop. Only on this asset's own line,
        # and never while an order for it is still pending.
        if holding:
            if asset in self.pending:
                return HOLD
            if fast_ma < slow_ma:
                return self._sell(asset, line["t"])
            if self.peak[asset] is not None and log_close < self.peak[asset] - TRAIL_STOP:
                return self._sell(asset, line["t"])
            return HOLD

        # Entry: dislocation + cross-asset confirmation + no clear downtrend.
        if asset in self.pending:
            return HOLD
        own_ret = hist[-1] - hist[-1 - MOM_STEPS]
        if own_ret <= ENTRY_RET:
            return HOLD
        if fast_ma <= slow_ma - VETO_GAP:
            return HOLD
        confirming = 0
        for other in ASSETS:
            other_hist = self.hist[other]
            if len(other_hist) >= MOM_STEPS + 1:
                if other_hist[-1] - other_hist[-1 - MOM_STEPS] > CONFIRM_RET:
                    confirming += 1
        if confirming < CONFIRM_N:
            return HOLD
        total = self.total_holdings()
        free = self.btc - self.pending_buy_spend()
        pct = BUY_PCT
        spend = total * pct // 100
        if spend > free:
            pct = free * 100 // total if total > 0 else 0
        if pct < MIN_PCT:
            return HOLD
        self.pending[asset] = {"side": "buy", "t": line["t"], "spend": total * pct // 100}
        return {"action": "buy", "pct": pct}

    def _sell(self, asset, t):
        self.pending[asset] = {
            "side": "sell",
            "t": t,
            "qty": self.qty[asset],
        }
        return {"action": "sell", "pct": 100}

    def handle(self, line):
        """One input line -> one decision dict. Lines the bot cannot read are
        answered hold, so it stays in lockstep whatever comes."""
        try:
            candle = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(candle, dict):
            return HOLD
        asset = candle.get("asset")
        t = candle.get("t")
        open_ = candle.get("open")
        close = candle.get("close")
        if asset not in ASSETS or type(t) is not int:
            return HOLD
        if not (
            isinstance(open_, str)
            and open_.isascii()
            and open_.isdigit()
            and isinstance(close, str)
            and close.isascii()
            and close.isdigit()
        ):
            return HOLD
        if len(open_) > 20 or len(close) > 20:
            return HOLD
        self.apply_pending(asset, {"t": t, "open": int(open_)})
        self.last_close[asset] = int(close)
        return self.decide(
            {"asset": asset, "t": t, "open": int(open_), "close": int(close)}
        )


def main():
    """Answer every line on stdin with one decision line on stdout, flushed at
    once, until end of input."""
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(
            json.dumps(bot.handle(line), separators=(",", ":")) + "\n"
        )
        out.flush()


main()
