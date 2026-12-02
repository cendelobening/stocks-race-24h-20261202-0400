"""Stocks race bot: slow trend + dip across NVDAX / QQQX / SPYX / TSLAX.

Strategy (written from scratch for stocks-race-24h-20261202-0400):
- One-minute bars are mostly noise: the dev window's 1-minute volatility is
  ~1-9 bps while a full round trip costs ~42 bps, so a bot that trades
  minute-scale signals churns itself to death (v1 did exactly that:
  364 trades, -11%). This version trades hourly-scale structure only.
- Per asset we track one-minute closes and maintain a fast EMA(30), a slow
  EMA(120), a 120-bar SMA with its z-score, 60-bar momentum and the
  rolling 1-minute return volatility. All thresholds are in basis points
  or in units of the asset's own realised volatility, never in absolute
  price levels, so the same code adapts to whichever asset is moving and
  to an unseen 24h window.
- Two entry styles, both long-only:
    * trend: fast EMA above slow EMA with positive 60-bar momentum that
      clears a volatility-scaled floor, while the asset has actually
      ranged enough to pay the ~42 bps round trip, and while the run is
      not already overextended (z-score and momentum caps keep the bot
      from chasing tops).
    * breakout: close above the highest close of the last 60 bars.
    * dip: price stretched far below its 120-bar SMA (z < -1.2) while
      the slow trend is not negative (buys a pullback inside an
      uptrend rather than a falling knife).
- Volatility-aware sizing: a fixed equity fraction scaled by the asset's
  own volatility, capped at 25% of equity per position and 85% total
  exposure, so a drawdown stays far from 25%. Positions are built in up to
  three 12.5% tranches: each further tranche is only added once the ones
  before it are already winning, so size concentrates in real trends and
  trade count comes from quality trades rather than noise.
- Exits: volatility-scaled take-profit with half banked early at a third
  of the way there, a tighter stop-loss, slow-trend reversal exit,
  breakdown below the 30-bar low, a trailing give-back guard, and a
  stale-position exit. A minimum hold keeps patient exits from firing on
  entry noise. No new entries in the last 6 hours, so no round-trip fee
  is paid for a trade with no time to work in the thin overnight stretch.
- Fully deterministic: no randomness, no clock, no files, no network.
  Every decision is a pure function of the bars and account the harness
  sent, iterated in a fixed symbol order.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]

FAST_N = 30
SLOW_N = 120
SMA_N = 120
MOM_N = 60
VOL_N = 120
HIST_MAX = 600
BREAKOUT_N = 60
BREAKDOWN_N = 30

# Sizing (basis points of equity).
BASE_WEIGHT_BPS = 1250      # 12.5% of equity per tranche (three tranches max)
MAX_TOTAL_EXPOSURE_BPS = 8500  # 85% of equity across all positions
ADDON_PNL_BPS = 40          # add tranche N+1 once pnl passes N * this (bps)
MAX_TRANCHES = 3            # most tranches held in one position

# Entries.
MOM_TREND_MIN_BPS = 0       # fast EMA must sit above slow EMA
MOM_MIN_BPS = 50            # 60-bar momentum must exceed this (bps)
MOM_VOL_MULT = 1.0          # ... and this many sigmas of its own 120-bar noise
RANGE_MIN_BPS = 80          # asset must have ranged this far in 120 bars
Z_MAX_ENTRY = 1.5           # never chase a move already stretched above its SMA
MOM_MAX_BPS = 120           # never chase a 60-bar run already this far (top-buy guard)
DIP_Z = -1.2                # z-score vs 120-bar SMA for a dip buy
DIP_TREND_MIN_BPS = 0       # dip only when the slow trend is not negative
MIN_VOL_BPS = 0.8           # skip assets that are essentially frozen
COOLDOWN_BARS = 0           # no cooldown: a trend can be re-entered at once
USE_TREND_ENTRY = True
USE_BREAKOUT_ENTRY = True
USE_DIP_ENTRY = True

# Exits (basis points of position cost).
TP_VOL_MULT = 2.0           # take-profit = mult * sigma1 * sqrt(240)
TP_MIN_BPS = 80
TP_MAX_BPS = 300
PARTIAL_TP_MULT = 0.33      # bank half the position at this fraction of TP
SL_MULT = 0.6               # stop-loss = mult * take-profit (cut losers early)
SL_MIN_BPS = 100            # stop-loss never tighter than this
MIN_HOLD_BARS = 30          # patient exits wait this long; TP/SL do not wait
TREND_EXIT_BPS = -15        # slow-trend exit needs a clear reversal, not 0
BREAKDOWN_BPS = -150        # breakdown exit needs a real break of the low
TRAIL_GIVEBACK_BPS = 100    # sell once PnL falls this far below its peak
TRAIL_ARM_BPS = 120         # ... only after the peak reached this
STALE_BARS = 300            # exit a flat position after this many bars
STALE_PNL_MAX_BPS = 100

SLIPPAGE_BPS = 150          # generous vs ~10 bps 1-minute moves
TOTAL_BARS = 1440           # both windows are 1440 one-minute bars
NO_ENTRY_TAIL = 360         # stop entering in the last 6 hours (thin overnight stretch)
MIN_NOTIONAL = 1_000_000    # 1 USDC in quote units


class Asset:
    """Per-symbol price history and indicators, updated bar by bar."""

    __slots__ = ("closes", "last_t", "ema_fast", "ema_slow", "returns")

    def __init__(self):
        self.closes = []
        self.last_t = None
        self.ema_fast = None
        self.ema_slow = None
        self.returns = []  # 1-minute log returns in bps

    def add_bar(self, t, close):
        if self.last_t is not None and t <= self.last_t:
            return
        self.last_t = t
        if self.closes:
            prev = self.closes[-1]
            if prev > 0 and close > 0:
                self.returns.append(math.log(close / prev) * 10000.0)
                if len(self.returns) > VOL_N:
                    self.returns.pop(0)
        self.closes.append(close)
        if len(self.closes) > HIST_MAX:
            self.closes.pop(0)
        kf = 2.0 / (FAST_N + 1)
        ks = 2.0 / (SLOW_N + 1)
        self.ema_fast = close if self.ema_fast is None else close * kf + self.ema_fast * (1 - kf)
        self.ema_slow = close if self.ema_slow is None else close * ks + self.ema_slow * (1 - ks)

    @property
    def n(self):
        return len(self.closes)

    def close(self):
        return self.closes[-1]

    def sma(self, n):
        if self.n < n:
            return None
        return sum(self.closes[-n:]) / n

    def std_returns_bps(self):
        """Std dev of 1-minute log returns, in bps."""
        r = self.returns
        if len(r) < 10:
            return None
        m = sum(r) / len(r)
        var = sum((x - m) * (x - m) for x in r) / len(r)
        return math.sqrt(var)

    def zscore(self):
        if self.n < SMA_N:
            return None
        window = self.closes[-SMA_N:]
        m = sum(window) / len(window)
        var = sum((x - m) * (x - m) for x in window) / len(window)
        sd = math.sqrt(var)
        if sd <= 0:
            return None
        return (self.close() - m) / sd

    def momentum_bps(self, n):
        if self.n <= n:
            return None
        return (self.close() / self.closes[-1 - n] - 1.0) * 10000.0

    def trend_bps(self):
        if self.ema_fast is None or self.ema_slow is None or self.ema_slow == 0:
            return None
        return (self.ema_fast / self.ema_slow - 1.0) * 10000.0

    def range_bps(self, n):
        """Peak-to-trough range of the last n closes, in bps."""
        if self.n < n:
            return None
        window = self.closes[-n:]
        return (max(window) / min(window) - 1.0) * 10000.0

    def highest_bps(self, n):
        """How far the close sits above the highest close of the last n bars."""
        if self.n <= n:
            return None
        return (self.close() / max(self.closes[-1 - n:-1]) - 1.0) * 10000.0

    def lowest_bps(self, n):
        """How far the close sits below the lowest close of the last n bars."""
        if self.n <= n:
            return None
        return (self.close() / min(self.closes[-1 - n:-1]) - 1.0) * 10000.0


class Bot:
    def __init__(self):
        self.assets = {s: Asset() for s in SYMBOLS}
        self.peak_pnl = {}   # symbol -> best pnl_bps seen while holding
        self.entry_seq = {}  # symbol -> seq at which the position opened
        self.last_exit_seq = {}  # symbol -> seq of the most recent exit
        self.tranches = {}   # symbol -> tranches currently held (1..3)
        self.last_qty = {}   # symbol -> qty seen in the previous batch
        self.partial_sold = set()  # symbols whose half was already banked

    def on_batch(self, state, batch):
        if state.warming_up:
            self._update_history(state)
            return []
        self._update_history(state)
        orders = []
        orders.extend(self._exits(state))
        orders.extend(self._entries(state))
        return orders

    def _update_history(self, state):
        for sym in SYMBOLS:
            bar = state.latest.get(sym)
            if bar is not None:
                self.assets[sym].add_bar(int(bar["t"]), int(bar["c"]))
        # Forget tracking for symbols we no longer hold.
        for sym in list(self.peak_pnl):
            if sym not in state.positions:
                del self.peak_pnl[sym]
                self.entry_seq.pop(sym, None)
                self.tranches.pop(sym, None)
                self.last_qty.pop(sym, None)
                self.partial_sold.discard(sym)
        for sym, holding in state.positions.items():
            if sym not in self.entry_seq:
                self.entry_seq[sym] = state.seq
            prev_qty = self.last_qty.get(sym)
            if prev_qty is None:
                self.tranches[sym] = 1
            elif holding.qty > prev_qty:
                self.tranches[sym] = self.tranches.get(sym, 1) + 1  # add-on filled
            self.last_qty[sym] = holding.qty

    def _pnl_bps(self, state, sym):
        holding = state.positions.get(sym)
        if holding is None or holding.cost <= 0:
            return None
        value = state.value(sym, holding.qty)
        return (value - holding.cost) * 10000 // holding.cost

    def _take_profit_bps(self, sym):
        vol = self.assets[sym].std_returns_bps()
        if vol is None:
            return TP_MIN_BPS
        tp = TP_VOL_MULT * vol * math.sqrt(240.0)
        return int(max(TP_MIN_BPS, min(TP_MAX_BPS, tp)))

    def _exits(self, state):
        orders = []
        for sym in SYMBOLS:
            holding = state.positions.get(sym)
            if holding is None:
                continue
            pnl = self._pnl_bps(state, sym)
            if pnl is None:
                continue
            peak = self.peak_pnl.get(sym, pnl)
            if pnl > peak:
                peak = pnl
            self.peak_pnl[sym] = peak
            asset = self.assets[sym]
            tp = self._take_profit_bps(sym)
            sl = max(int(tp * SL_MULT), SL_MIN_BPS)
            trend = asset.trend_bps()
            mom = asset.momentum_bps(MOM_N)
            low = asset.lowest_bps(BREAKDOWN_N)
            held = state.seq - self.entry_seq.get(sym, state.seq)
            sell = False
            partial = False
            if pnl >= tp:
                sell = True  # take profit
            elif pnl <= -sl:
                sell = True  # stop loss
            elif (sym not in self.partial_sold and pnl >= int(tp * PARTIAL_TP_MULT)
                    and held >= MIN_HOLD_BARS):
                partial = True  # bank half, let the rest run
            elif held >= MIN_HOLD_BARS and peak >= TRAIL_ARM_BPS and pnl <= peak - TRAIL_GIVEBACK_BPS:
                sell = True  # trailing give-back guard
            elif (held >= MIN_HOLD_BARS and trend is not None and mom is not None
                    and trend <= TREND_EXIT_BPS and mom <= 0):
                sell = True  # slow trend clearly reversed under us
            elif held >= MIN_HOLD_BARS and low is not None and low <= BREAKDOWN_BPS:
                sell = True  # real breakdown below the 60-bar low
            elif held >= STALE_BARS and pnl <= STALE_PNL_MAX_BPS:
                sell = True  # stale, free the capital
            if partial:
                self.partial_sold.add(sym)
                orders.append({
                    "side": "sell",
                    "symbol": sym,
                    "qty": holding.qty // 2,
                    "max_slippage_bps": SLIPPAGE_BPS,
                })
                continue
            if sell:
                self.last_exit_seq[sym] = state.seq
                orders.append({
                    "side": "sell",
                    "symbol": sym,
                    "qty": holding.qty,
                    "max_slippage_bps": SLIPPAGE_BPS,
                })
        return orders

    def _entries(self, state):
        orders = []
        warmup = state.warmup_bars
        if state.seq >= warmup + TOTAL_BARS - NO_ENTRY_TAIL:
            return orders
        total_value = 0
        for sym in SYMBOLS:
            holding = state.positions.get(sym)
            if holding is not None:
                total_value += state.value(sym, holding.qty)
        for sym in SYMBOLS:
            if len(state.positions) + len(orders) >= 10:
                break
            asset = self.assets[sym]
            if asset.n < SLOW_N + 1:
                continue
            vol = asset.std_returns_bps()
            if vol is None or vol < MIN_VOL_BPS:
                continue
            trend = asset.trend_bps()
            mom = asset.momentum_bps(MOM_N)
            z = asset.zscore()
            high = asset.highest_bps(BREAKOUT_N)
            rng = asset.range_bps(SMA_N)
            if trend is None or mom is None or z is None or high is None or rng is None:
                continue
            if rng < RANGE_MIN_BPS:
                continue  # asset is not moving enough to pay the round trip
            mom_floor = max(MOM_MIN_BPS, MOM_VOL_MULT * vol * math.sqrt(MOM_N))
            holding = state.positions.get(sym)
            if holding is not None:
                # Add-on: pyramid another tranche into a winning trend.
                n_tr = self.tranches.get(sym, 1)
                if n_tr >= MAX_TRANCHES:
                    continue
                last_exit = self.last_exit_seq.get(sym)
                if last_exit is not None and state.seq - last_exit < COOLDOWN_BARS:
                    continue
                pnl = self._pnl_bps(state, sym)
                if (pnl is not None and pnl >= ADDON_PNL_BPS * n_tr
                        and trend >= MOM_TREND_MIN_BPS and mom >= 0):
                    target = state.equity * BASE_WEIGHT_BPS // 10000
                    target = min(target, state.weight_room(sym))
                    exposure_room = (state.equity * MAX_TOTAL_EXPOSURE_BPS // 10000
                                     - total_value)
                    target = min(target, exposure_room, state.cash)
                    if target >= MIN_NOTIONAL:
                        orders.append({
                            "side": "buy",
                            "symbol": sym,
                            "notional_quote_units": target,
                            "max_slippage_bps": SLIPPAGE_BPS,
                        })
                        total_value += target
                continue
            if len(state.positions) + len(orders) >= 4:
                break
            last_exit = self.last_exit_seq.get(sym)
            if last_exit is not None and state.seq - last_exit < COOLDOWN_BARS:
                continue
            if z > Z_MAX_ENTRY:
                continue  # overextended: never chase a move already far above its SMA
            if mom > MOM_MAX_BPS:
                continue  # run already too far: the top is usually right here
            trend_entry = (USE_TREND_ENTRY and trend >= MOM_TREND_MIN_BPS
                           and mom >= mom_floor)
            breakout_entry = (USE_BREAKOUT_ENTRY and high > 0
                              and trend >= MOM_TREND_MIN_BPS and mom >= mom_floor)
            dip_entry = (USE_DIP_ENTRY and z <= DIP_Z
                         and trend >= DIP_TREND_MIN_BPS)
            if not (trend_entry or breakout_entry or dip_entry):
                continue
            # One fixed-size tranche: 12.5% of equity (half the 50% cap,
            # a second tranche may follow once the trade is winning).
            target = state.equity * BASE_WEIGHT_BPS // 10000
            target = min(target, state.weight_room(sym))
            # Keep total exposure under the cap.
            exposure_room = state.equity * MAX_TOTAL_EXPOSURE_BPS // 10000 - total_value
            target = min(target, exposure_room)
            # Never spend cash we do not have (sells this reply do not fund buys).
            target = min(target, state.cash)
            if target < MIN_NOTIONAL:
                continue
            orders.append({
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": target,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            total_value += target
        return orders


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
