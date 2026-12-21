# SOL 1H Paper — vol-adjusted momentum, cash when nothing trends

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d) [![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/kimikuman12/sol-1h-paper-20261221/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d/leaderboard) [![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/kimikuman12/sol-1h-paper-20261221/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d/leaderboard)

Deterministic long/flat paper-trading bot for the make.fun `solana-bars-1h`
template (`bars-forward-72h`, ranked by net PnL; 25% weight cap, 10bps fee +
5bps slippage, at least 8 trades, max 25% drawdown).

Strategy: score each symbol by volatility-adjusted momentum over
6/12/24/48h horizons (as much history as the warm-up provides), requiring
fast-EMA > slow-EMA, price above the slow EMA, and positive 24h momentum —
a short bounce inside a downtrend is never bought. Concentrate at 24% each
in up to 4 qualifying symbols; sit in cash when nothing qualifies. If SOL
itself is in a downtrend (below its slow EMA and down over 24h), halve
exposure to the top 2 at 12% each. Rebalance only on >8-point weight drift
or a held trend break, at most every 6h, so fees are paid rarely. A
trade-count guard forces activity late in the window if fewer than 10
orders have been sent. No clock, no randomness, sorted tie-breaks.

Measured on the kit dev window (136 hourly bars, 64 warm-up + 72 scored,
local simulator: next-open fills, 10bps fee + 5bps slippage): net PnL
-$115.22 on $10,000 (-1.15%), 33 trades, max drawdown 1.27%, versus
equal-weight buy-and-hold -$274.73 (-2.75%) over the same scored window.
Repeated runs produce identical orders.

`vendor/makefun_bars.py` is the kit SDK shim, copied unchanged.
