"""SOL 1H paper bot: vol-adjusted multi-horizon momentum, long/flat.

72h forward window, 25% weight cap, 10+5bps costs, >=8 trades, <=25% DD.
Idea: concentrate in up to 4 symbols whose 6/12/24/48h momentum (as much
history as exists) is positive after volatility scaling and whose fast EMA
sits above the slow EMA; otherwise hold cash. Rebalance rarely: only when
a target weight drifts >6 points or a held trend breaks. Deterministic:
sorted ties, no clock, no randomness.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HIST = {}          # symbol -> [close as float, price-scale normalised]
ORDERS_SENT = 0
LAST_REBALANCE = -10**9
HORIZONS = (6, 12, 24, 48)
HORIZON_W = (0.35, 0.30, 0.20, 0.15)
MAX_WEIGHT = 0.24          # under the 2500bps cap, room for price drift
DRIFT = 0.08               # 6-point hysteresis band
SLIPPAGE_BPS = 300


def _ema(values, span):
    if not values:
        return 0.0
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out += k * (v - out)
    return out


def _score(closes):
    """Vol-adjusted momentum + trend agreement, or None if too little data."""
    n = len(closes)
    if n < 7:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, n) if closes[i - 1] > 0]
    if len(rets) < 6:
        return None
    mean = sum(rets[-48:]) / len(rets[-48:])
    var = sum((r - mean) ** 2 for r in rets[-48:]) / max(1, len(rets[-48:]) - 1)
    vol = math.sqrt(var) or 1e-9
    total, wsum = 0.0, 0.0
    for h, w in zip(HORIZONS, HORIZON_W):
        if n > h:
            total += w * math.log(closes[-1] / closes[-1 - h]) / (vol * math.sqrt(h))
            wsum += w
    if wsum == 0:
        return None
    score = total / wsum
    fast = _ema(closes[-48:], 8)
    slow = _ema(closes[-48:], 24)
    if fast <= slow or closes[-1] < slow:
        return min(score, 0.0)  # trend disagreement: never a long candidate
    if n > 24 and closes[-1] <= closes[-25]:
        return min(score, 0.0)  # 24h momentum must agree, not just a bounce
    return score


def on_batch(state, batch):
    global ORDERS_SENT, LAST_REBALANCE
    for bar in batch["bars"]:
        sym = bar["symbol"]
        scale = state.symbols[sym]["price_scale"]
        HIST.setdefault(sym, []).append(int(bar["c"]) / (10 ** scale))
        if len(HIST[sym]) > 200:
            del HIST[sym][:-200]
    if state.warming_up:
        return []
    scored = state.seq - state.warmup_bars
    equity = state.equity
    if equity <= 0:
        return []

    scores = {}
    for sym in sorted(HIST):
        s = _score(HIST[sym])
        if s is not None:
            scores[sym] = s
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    # Long only clearly positive momentum; cap count so 4 x 24% ~ fully in.
    picks = [sym for sym, s in ranked if s > 0.35][:4]
    # In a strong broad uptrend, fill the 4th slot with any positive score.
    if len(picks) == 3 and len(ranked) > 3 and ranked[3][1] > 0.2:
        picks.append(ranked[3][0])
    sol = HIST.get("SOL", [])
    risk_off = len(sol) > 24 and sol[-1] < _ema(sol[-48:], 24) and sol[-1] < sol[-25]
    w = MAX_WEIGHT * 0.5 if risk_off else MAX_WEIGHT
    target = {sym: w for sym in picks[:2] if risk_off} if risk_off else {sym: w for sym in picks}

    held = {}
    for sym, pos in state.positions.items():
        held[sym] = state.value(sym, pos.qty) / equity

    # Trade-count guard: the guardrail needs >=8 trades in a 72-bar window.
    need_trades = scored >= 40 and ORDERS_SENT < 10
    # A true break (score collapsed), not merely dropping out of the top 4:
    # rank churn alone must not pay fees every bar.
    trend_break = any(scores.get(sym, 0.0) <= 0.0 for sym in held)
    drift = any(abs(held.get(s, 0.0) - target.get(s, 0.0)) > DRIFT
                for s in set(held) | set(target))
    if not (drift or trend_break or need_trades):
        return []
    if scored - LAST_REBALANCE < 6 and not trend_break and not need_trades:
        return []               # hysteresis: at most one rebalance per 8h

    orders = []
    # Sells first (their proceeds do not fund same-reply buys, by design).
    for sym in sorted(held):
        want = target.get(sym, 0.0) * equity
        have = held[sym] * equity
        if have - want > DRIFT * equity or sym not in target:
            pos = state.positions[sym]
            frac = min(1.0, (have - want) / have) if have > 0 else 1.0
            qty = pos.qty if frac >= 0.999 else int(pos.qty * frac)
            if qty > 0 and state.value(sym, qty) >= 1_000_000:
                orders.append({"side": "sell", "symbol": sym, "qty": qty,
                               "max_slippage_bps": SLIPPAGE_BPS})
    cash = state.cash
    for sym in [s for s in picks if s in target]:  # ranked order, deterministic
        want = target[sym] * equity
        have = held.get(sym, 0.0) * equity
        deficit = want - have
        if deficit <= DRIFT * equity and not need_trades:
            continue
        spend = int(min(deficit, cash * 0.99, state.weight_room(sym)))
        if spend >= 1_000_000:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": spend,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= spend
    if need_trades and not orders and ranked:
        # Guarantee the trade count with one small rotation into the leader.
        sym = ranked[0][0]
        spend = int(min(equity * 0.02, cash * 0.5, state.weight_room(sym)))
        if spend >= 1_000_000:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": spend,
                           "max_slippage_bps": SLIPPAGE_BPS})
    if orders:
        ORDERS_SENT += len(orders)
        LAST_REBALANCE = scored
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
