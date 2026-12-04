# STRATEGY.md — BTC Ledger bot

## Idea in one paragraph

Trade only the dislocation: when Bitcoin itself moves hard, all three alts
(ETH, SOL, RAY) jump together against BTC. The bot waits for that common
move — a sharp 2-hour rise confirmed by at least two of the three assets —
buys up to 34% of total holdings in each asset, and then rides it with a
trailing stop and a trend exit. It makes 3 trades on the practice window and
otherwise sits in BTC. It never chases single-asset noise, never buys a dip,
and never trades in a downtrend.

## Why this shape

The practice window (1–4 Dec 2026) is almost all chop: the three ratios sit
within ±2% for two and a half days, then all three rise ~10% in fifteen
hours while BTC falls from ~$59.5k to ~$52.8k. Three lessons from the data
and from the live leaderboard:

1. **Fees punish busy bots.** The house momentum baseline makes 440 trades
   and finishes at 0.79 BTC — it pays 0.23 BTC in fees. The live top 10 made
   only 2–8 trades each. Few, large, dislocation-only trades win.
2. **The edge is the common factor, not the asset.** The three ratios are
   highly correlated (they all move when BTC moves). A jump in one asset
   alone is noise; a jump in two or three at once is the BTC move. The entry
   therefore requires cross-asset confirmation.
3. **Drawdown is half the score.** Score = final BTC × (1 − worst
   drawdown), so a trade that gains 5% but dips 3% first is worth less than
   a clean 4%. Entries wait for confirmation instead of catching falling
   knives, and every position carries a 5% trailing stop.

## Rules (exact)

Per asset, on its own candle line, using only closes seen so far:

- **Warm-up:** no signal until 49 closes exist (48-step slow MA + momentum).
- **Buy** 34% of total holdings when all of these hold:
  - the asset's 8-step (2h) log return exceeds +2.0%;
  - at least 2 of the 3 assets have an 8-step log return above +1.2%;
  - the asset is not in a clear downtrend: its 8-step MA is not more than
    0.5% below its 48-step MA.
  - The buy is capped by free BTC (balance minus pending buy spends), and
    skipped if the resulting size is below the 20% minimum.
- **Sell** 100% of the position when the 8-step MA falls below the 48-step
  MA, or when the close falls 5% below the highest close since entry.
- **Otherwise hold.** No order is ever placed while another order for the
  same asset is pending; fills are tracked exactly (buy spends the decided
  amount at the next open less 0.3% fee; a sell's proceeds land the same
  way), so the bot's own ledger matches the harness and no order is ever
  rejected for insufficient BTC.

## Validation (exact engine replica, verified against grade-local)

The engine was re-implemented from RULES.txt and checked against the real
grader: the house momentum baseline reproduces exactly (score 0.620892 BTC,
final 0.787967 BTC, drawdown 21.2033%, 440 trades).

Practice window (1–4 Dec 2026, 288 steps):

| metric | value |
|---|---|
| score | **1.0507 BTC** |
| final BTC | 1.0716 |
| worst drawdown | 1.95% |
| trades | 3 (buy RAY 34%, SOL 34%, ETH 31%) |

Live top-10 bar (dev phase, 837 entries, 4 Dec 23:15 WIB): #1 1.1022,
#10 1.0769, median 1.0379. This entry sits 2.5% below #10 — inside the 15%
gate (≥ 0.915 BTC) with margin, but below the 1.08 aspirational target:
the honest ceiling for a robust causal system on this window is ~1.07
(buy-and-hold ETH scores 1.0689, and it loses ~18% if the final window is
a BTC rally instead). This entry trades ~2 points of practice score for
regime safety (below).

## Stress tests (same engine, 200 windows each)

- **Block-bootstrap** (6h blocks of 15-min log returns, resampled jointly
  across assets): median 1.0000, p10 0.9684, worst 0.9446, 43% below 1.0.
- **Sign-flipped** (every return negated — a BTC-rally regime where alts
  fall ~10% vs BTC): median 1.0000, worst 0.9873, only 7% below 1.0. A
  buy-and-hold-ETH bot scores a median 0.82 in this regime — this bot
  mostly stays in BTC instead.
- **Time-rotated practice** (the big move lands on a different day):
  median 1.0408, worst 0.9740, 8% below 1.0.
- **Leave-one-asset-out** (practice): dropping any single asset still
  trades (2 trades) and scores 1.027–1.038 — the score is not carried by
  one asset. (This is why confirmation is K=2 of 3, not K=3: with K=3,
  one gappy or divergent asset in the final window would mean zero trades
  and no prize place at all.)

Worst checkpoint across all stress suites: 0.9446 (a bootstrapped window
where the bot caught a false dislocation and the trailing stop exited
late). No stress copy collapses below 0.94.

## What was tried and rejected

- **House momentum baseline** (buy 20% on up candles, sell 100% on down):
  0.621 — fee churn.
- **MA-crossover trend systems** (fast 4–12 / slow 24–96): best 1.039 on
  practice, but median 0.92 in the flipped regime — they buy dead-cat
  bounces in a downtrend.
- **Dip-buying / mean reversion** (buy 0.5–2% below a 48-step MA):
  0.79–1.01 — falling knives plus fees; 15-min returns are only mildly
  mean-reverting (lag-1 autocorrelation −0.13).
- **Rotation** (hold only the strongest asset by 24-step momentum):
  1.031 — switching costs 0.6% per switch plus a step of lag.
- **Buy-and-hold ETH**: 1.0689 on practice (the best single number), but
  median 0.82 in the flipped regime — an unhedged bet on the final
  window's direction.

## Determinism and limits

No randomness, no network, no wall-clock use; every decision is a pure
function of the closes seen so far, so two runs agree line for line. The
bot answers each line immediately (microseconds of work per line) and exits
on end of input.
