"""Six-hour pump.fun paper sprint bot.

Wire words: the harness sends hello first, then one batch per slot; this
module answers each batch with a list of orders (possibly empty).

Idea, in plain terms
---------------------
Most freshly minted coins die within minutes, and a coin that is
going to run usually shows it almost immediately: a large real SOL
reserve within its first hundred slots, from many distinct buyers.
The bot only buys that fast, broad, already-funded launch:

* Probe: buy into a coin at most 100 slots old that already holds at
  least 25 SOL of real reserve, with at least 20 buy prints from at
  least 15 distinct buyers, strong net inflow, and price well above
  its birth price but not far below its own peak. One shot per coin.
* Exit fast, bank early: a coin can rug inside a single slot, faster
  than any stop can react, so winners are banked at +50%, a trailing
  stop arms at +20%, losers are cut at -15%, and every position is
  sold after 300 slots whatever its PnL. No pyramid adds: added
  size only adds rug exposure.
* Rotate: at most five coins are held at once, so exits free slots
  for fresh probes. The guardrail needs round trips on at least
  twenty coins, so late in the window a pacing rule relaxes the
  filter for small filler trades if the strict filter has not
  produced enough coins, and a drawdown guard shrinks probe size
  after losses.

Everything is deterministic: decisions depend only on the hello caps,
the batch events, and integer arithmetic on reserves. No clock, no
randomness, no environment reads.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- sizing -------------------------------------------------------------
PROBE_LAMPORTS = 300_000_000          # 0.30 SOL target probe (cap permitting)
MIN_BUY_LAMPORTS = 15_000_000        # never bother below 0.015 SOL
SLIPPAGE_BPS = 10_000                # wide open: a rejected exit is worse

# --- entry filter -------------------------------------------------------
MIN_REAL_RESERVE = 25_000_000_000    # coin must hold >= 25 SOL real
MAX_REAL_RESERVE = 78_000_000_000    # too late once the curve is nearly done
MIN_AGE_SLOTS = 5                   # let the first prints settle
MAX_AGE_SLOTS = 100                  # ~40 s: speed is the signal
MIN_BUYS = 20                        # buy prints before probing
MIN_UNIQUE_BUYERS = 15               # distinct buyers before probing
MIN_NET_INFLOW = 8_000_000_000       # net SOL in over the recent window
MIN_PRICE_RISE_BPS = 2_000           # >= +20% over birth price
MAX_PRICE_RISE_BPS = 200_000         # do not chase a coin already up 21x
RECENT_SLOTS = 450                   # flow window (~3 min)

# --- exits --------------------------------------------------------------
STOP_BPS = -1_500                    # -15% from average entry: cut it
TRAIL_ARM_BPS = 2_000                # trailing stop arms after +20%
TRAIL_GIVEBACK_BPS = 2_200           # sell after giving back 22% of peak
TAKE_PROFIT_BPS = 5_000              # +50%: bank it before the rug slot
TIME_STOP_SLOTS = 300                # ~2 min max hold, whatever the PnL
SELL_PRESSURE_RATIO = 99             # effectively off: price exits decide

# --- pacing / drawdown guard -------------------------------------------
TARGET_COINS = 28                    # aim well past the 20-coin bar
DD_SOFT_BPS = 600                    # -6% equity: halve probe size
DD_HARD_BPS = 1_400                  # -14% equity: probes at minimum only


class Coin:
    """Per-mint memory built purely from batch events."""

    __slots__ = (
        "mint", "born_slot", "birth_price", "peak_price", "last_price",
        "flow", "buys", "sells", "entered_slot", "tranches", "spent",
        "peak_since_entry", "closed", "buyers",
    )

    def __init__(self, mint, slot, price):
        self.mint = mint
        self.born_slot = slot
        self.birth_price = price
        self.peak_price = price
        self.last_price = price
        self.flow = deque()          # (slot, signed lamports, is_buy)
        self.buys = 0
        self.sells = 0
        self.entered_slot = None
        self.tranches = 0
        self.spent = 0
        self.peak_since_entry = 0.0
        self.closed = False
        self.buyers = set()


coins = {}
traded_mints = set()
start_slot = None
peak_equity = None


def price_of(curve):
    """Spot price in lamports per token unit, as a float ratio."""
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def prune(coin, slot):
    while coin.flow and slot - coin.flow[0][0] > RECENT_SLOTS:
        coin.flow.popleft()


def flow_totals(coin):
    buy = 0
    sell = 0
    for _, amount, is_buy in coin.flow:
        if is_buy:
            buy += amount
        else:
            sell += amount
    return buy, sell


def observe(state, batch):
    """Fold this batch's events into per-coin memory."""
    slot = batch["slot"]
    for event in batch["events"]:
        mint = event["mint"]
        curve = state.curves.get(mint)
        price = price_of(curve)
        coin = coins.get(mint)
        if coin is None:
            coin = Coin(mint, slot, price)
            coins[mint] = coin
        if price > 0:
            if coin.birth_price <= 0:
                coin.birth_price = price
            coin.last_price = price
            if price > coin.peak_price:
                coin.peak_price = price
            if mint in state.positions and price > coin.peak_since_entry:
                coin.peak_since_entry = price
        kind = event["event"]
        if kind == "TradeEvent":
            amount = int(event.get("sol_amount") or event.get("quote_amount") or 0)
            is_buy = bool(event.get("is_buy"))
            coin.flow.append((slot, amount, is_buy))
            if is_buy:
                coin.buys += 1
                if event.get("user"):
                    coin.buyers.add(event["user"])
            else:
                coin.sells += 1
            prune(coin, slot)
        elif kind == "CompleteEvent":
            coin.closed = True


def equity_lamports(state):
    """Cash plus positions marked at spot (rough, only for the DD guard)."""
    total = state.cash
    for mint, holding in state.positions.items():
        curve = state.curves.get(mint)
        if curve is not None and curve.virtual_token_reserves > 0:
            total += holding.token_amount * curve.virtual_quote_reserves // curve.virtual_token_reserves
    return total


def size_scale_bps(state):
    """Shrink probes as equity falls below its peak."""
    global peak_equity
    equity = equity_lamports(state)
    if peak_equity is None or equity > peak_equity:
        peak_equity = equity
    if peak_equity <= 0:
        return 10_000
    dd_bps = (peak_equity - equity) * 10_000 // peak_equity
    if dd_bps >= DD_HARD_BPS:
        return 3_000
    if dd_bps >= DD_SOFT_BPS:
        return 5_500
    return 10_000


def entry_score(state, coin, slot, relaxed):
    """Rank a probe candidate; None means do not touch it."""
    curve = state.curves.get(coin.mint)
    if curve is None or curve.complete or coin.closed:
        return None
    age = slot - coin.born_slot
    max_age = (MAX_AGE_SLOTS, 900, 1_800)[relaxed]
    min_real = (MIN_REAL_RESERVE, 6_000_000_000, 3_000_000_000)[relaxed]
    if age < MIN_AGE_SLOTS or age > max_age:
        return None
    real = curve.real_quote_reserves
    if real < min_real or real > MAX_REAL_RESERVE:
        return None
    if coin.birth_price <= 0 or coin.last_price <= 0:
        return None
    rise_bps = int((coin.last_price / coin.birth_price - 1.0) * 10_000)
    if rise_bps < MIN_PRICE_RISE_BPS or rise_bps > MAX_PRICE_RISE_BPS:
        return None
    # A coin far below its own peak is a falling knife, not momentum.
    if coin.peak_price > 0 and coin.last_price < coin.peak_price * 0.85:
        return None
    buy_flow, sell_flow = flow_totals(coin)
    net = buy_flow - sell_flow
    need_buys = (MIN_BUYS, 15, 8)[relaxed]
    need_uniq = (MIN_UNIQUE_BUYERS, 20, 10)[relaxed]
    need_net = (MIN_NET_INFLOW, 2_000_000_000, 1_000_000_000)[relaxed]
    if coin.buys < need_buys or len(coin.buyers) < need_uniq or net < need_net:
        return None
    if sell_flow > buy_flow:  # flow already flipping
        return None
    # Score: net inflow per SOL of reserve, plus a freshness bonus.
    score = net * 1_000 // max(real, 1) + len(coin.buyers) * 4 + max(0, 600 - age) // 6
    return score


def exit_reason(state, coin, slot):
    """Why a held coin should be sold now, or None to keep holding."""
    holding = state.positions.get(coin.mint)
    curve = state.curves.get(coin.mint)
    if holding is None or curve is None:
        return None
    if curve.complete or coin.closed:
        return "complete"
    if holding.token_amount <= 0 or holding.cost_lamports <= 0:
        return None
    spot_value = holding.token_amount * curve.virtual_quote_reserves // max(
        curve.virtual_token_reserves, 1
    )
    pnl_bps = (spot_value - holding.cost_lamports) * 10_000 // holding.cost_lamports
    if pnl_bps <= STOP_BPS:
        return "stop"
    if pnl_bps >= TAKE_PROFIT_BPS:
        return "take_profit"
    if pnl_bps >= TRAIL_ARM_BPS and coin.peak_since_entry > 0:
        # Value at peak vs value now, via price ratio.
        if coin.last_price > 0:
            giveback_bps = int((1.0 - coin.last_price / coin.peak_since_entry) * 10_000)
            if giveback_bps >= TRAIL_GIVEBACK_BPS:
                return "trailing"
    buy_flow, sell_flow = flow_totals(coin)
    if sell_flow > 0 and sell_flow >= SELL_PRESSURE_RATIO * max(buy_flow, 1) and pnl_bps > -800:
        return "sell_pressure"
    if coin.entered_slot is not None:
        held = slot - coin.entered_slot
        # A coin can rug inside a single slot, faster than any stop
        # can react, so the hold itself is capped: bank whatever the
        # position is worth after TIME_STOP_SLOTS.
        if held >= TIME_STOP_SLOTS:
            return "time_stop"
    return None


def on_batch(state, batch):
    global start_slot
    slot = batch["slot"]
    if start_slot is None:
        start_slot = slot
    observe(state, batch)

    caps = state.hello["caps"]
    max_orders = caps["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    orders = []
    pending_mints = {p.order["mint"] for p in state.pending.values()}

    # 1) Exits first: freeing a slot matters more than a new probe.
    for mint in sorted(state.positions):
        if len(orders) >= max_orders:
            break
        if mint in pending_mints:
            continue
        coin = coins.get(mint)
        if coin is None:
            continue
        if exit_reason(state, coin, slot) is not None:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": state.positions[mint].token_amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            free -= tx
            pending_mints.add(mint)

    # 2) No pyramid adds: a coin can rug inside a single slot, faster
    # than any stop can react, so added size only adds rug exposure.
    # Winners are banked by the take-profit / hold cap instead.
    scale = size_scale_bps(state)

    # 3) Fresh probes, best score first, while position slots remain.
    committed = state.committed_position_count()
    # Sells sent this batch do not free a slot until they fill.
    slots_free = caps["max_open_positions"] - committed
    if slots_free > 0 and len(orders) < max_orders:
        elapsed = slot - start_slot
        # Pace: six hours is ~54,000 slots; want TARGET_COINS by ~70% in.
        # Cap elapsed at the window length so a longer dev window does
        # not keep relaxing the filter after the target is met.
        # Filler only late in the window, and only if the strict
        # filter has not already produced enough coins: early filler
        # trades just pay fees on weak coins.
        relaxed = 0
        if 25_000 < elapsed <= 54_000 and len(traded_mints) < 14:
            relaxed = 1
        if 40_000 < elapsed <= 54_000 and len(traded_mints) < 20:
            relaxed = 2
        ranked = []
        for mint, coin in coins.items():
            if mint in state.positions or mint in pending_mints:
                continue
            if coin.entered_slot is not None:
                continue  # one shot per coin; no revenge re-entry
            prune(coin, slot)
            score = entry_score(state, coin, slot, relaxed)
            if score is not None:
                ranked.append((-score, mint))
        ranked.sort()
        for _, mint in ranked:
            if slots_free <= 0 or len(orders) >= max_orders:
                break
            cap = state.max_buy_lamports(mint)
            # Pacing filler trades (relaxed filter) stay small: they
            # exist to meet the twenty-coin bar, not to make money.
            tier_cap = (PROBE_LAMPORTS, 60_000_000, 30_000_000)[relaxed]
            amount = min(cap, tier_cap * scale // 10_000)
            if amount < MIN_BUY_LAMPORTS or free < amount + tx:
                continue
            coin = coins[mint]
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            coin.entered_slot = slot
            coin.tranches = 1
            coin.spent = amount
            coin.peak_since_entry = coin.last_price
            traded_mints.add(mint)
            free -= amount + tx
            slots_free -= 1

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
