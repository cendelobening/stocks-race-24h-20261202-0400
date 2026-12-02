# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/cendelobening/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/cendelobening/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A Python 3.13 standard-library-only trading bot (EMA trend + mean-reversion, volatility-scaled entries/exits) that trades the tokenized stocks NVDAX, QQQX, SPYX and TSLAX minute by minute on Solana DEX prices in the make.fun bars-replay harness.

## Run it

```sh
python3 main.py
```

The harness feeds it 1-minute bars on stdin; `main.py` speaks the `agent-fun/bars-replay/v1` protocol via the vendored `vendor/makefun_bars.py` shim.

## Strategy

- **Trend + mean-reversion blend:** per asset it tracks a fast EMA(30), a slow EMA(120), a 120-bar SMA with z-score, 60-bar momentum and rolling 1-minute return volatility. It enters on momentum (fast EMA above slow EMA with positive momentum) or on dips (price stretched below its SMA while the trend is not in freefall).
- **Pyramiding:** positions are built in up to three 12.5% tranches — each further tranche is only added once the ones before it are winning.
- **Volatility-scaled exits:** take-profit scaled to the asset's own realised volatility (half banked early at a third of the way there), a tighter stop-loss, slow-trend reversal exit and a stale-position exit.
- **Drawdown guard:** position size scales inversely with the asset's realised volatility and total exposure is capped, keeping maximum drawdown well under the 25% guardrail. No new entries in the last 6 hours. Fully deterministic: no randomness, no clock, no network, no files.

---

<sub>Entered on [make.fun](https://make.fun/?ref=jme44qjv&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
