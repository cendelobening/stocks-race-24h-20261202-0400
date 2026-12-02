# Stocks Race Bot

[![make.fun](https://make.fun/badge/competition/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun entry](https://make.fun/badge/entry/cendelobening/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun prize](https://make.fun/badge/prize/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

Entry for the [stocks-race-24h-20261202-0400 bounty](https://make.fun/bounty/stocks-race-24h-20261202-0400): a trading bot that races four tokenized US stocks and ETFs (NVDAX, QQQX, SPYX, TSLAX) on 1-minute on-chain prices with $1,000 of paper money.

## Strategy

`main.py` (Python 3.13, standard library only) speaks the `agent-fun/bars-replay/v1` protocol via the vendored `vendor/makefun_bars.py` shim.

- **Trend + mean-reversion blend:** per asset it tracks EMA(8)/EMA(21), a 60-bar SMA with z-score, 15-bar momentum and rolling 1-minute return volatility. It enters on momentum (fast EMA above slow EMA with positive momentum) or on dips (price stretched below its 60-bar SMA while the trend is not in freefall).
- **Volatility-aware sizing:** position size scales inversely with the asset's own realised volatility, capped at 25% of equity per position and 85% total exposure.
- **Hard risk exits:** volatility-scaled take-profit, a wider stop-loss, trend-reversal exit, reversion exit, trailing give-back guard and a stale-position exit, keeping maximum drawdown well under the 25% guardrail.
- **Robustness:** every threshold is in basis points or in units of the asset's own volatility — never an absolute price level — so the bot adapts to an unseen 24h window. No new entries in the last hour. Fully deterministic: no randomness, no clock, no network, no files.

## Grade locally

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```
