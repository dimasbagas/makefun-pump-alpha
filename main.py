"""Pump.fun 6H paper sprint bot: small-stake momentum with hard exits.

Most new pump.fun coins die. We only buy coins that already show real
demand (many trades and price well above launch), stake little, and exit
on take-profit, stop-loss, or timeout so round trips complete and
drawdown stays bounded. Deterministic: no clock, no randomness.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

STAKE = 80_000_000            # 0.08 SOL
MIN_TRADES = 8
MIN_RISE = 1.8                # price vs first seen
MAX_AGE_SLOTS = 4000
TAKE_PROFIT = 1.6
STOP_LOSS = 0.65
TIMEOUT_SLOTS = 2500
MAX_POSITIONS = 40
assert STAKE >= 10_000_000, "round-trip guardrail needs >= 0.01 SOL"

first_price = {}
seen_slot = {}
entry_price = {}
entry_slot = {}
decided = set()
selling = set()


def price(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def on_batch(state, batch):
    caps = state.hello["caps"]
    orders = []
    max_orders = caps["max_orders_per_batch"]

    # Exits first: free slots and lock round trips.
    for mint, holding in list(state.positions.items()):
        if mint in selling or len(orders) >= max_orders:
            continue
        p = price(state.curves.get(mint))
        ep = entry_price.get(mint)
        aged = state.slot - entry_slot.get(mint, state.slot) >= TIMEOUT_SLOTS
        if p is None or ep is None:
            continue
        if p >= ep * TAKE_PROFIT or p <= ep * STOP_LOSS or aged:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": 3000})
            selling.add(mint)

    # Track launches.
    for e in batch["events"]:
        mint = e["mint"]
        if mint not in first_price:
            p = price(state.curves.get(mint))
            if p:
                first_price[mint] = p
                seen_slot[mint] = state.slot

    # Entries: proven demand only.
    free = state.free_cash_lamports()
    tx = state.tx_fee_lamports()
    slots = min(MAX_POSITIONS, caps["max_open_positions"]) - state.committed_position_count()
    for e in batch["events"]:
        if len(orders) >= max_orders or slots <= 0 or free < STAKE + tx:
            break
        mint = e["mint"]
        if mint in decided or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        p = price(curve)
        fp = first_price.get(mint)
        if curve is None or curve.complete or p is None or fp is None:
            continue
        if state.slot - seen_slot.get(mint, state.slot) > MAX_AGE_SLOTS:
            decided.add(mint)
            continue
        if curve.trades < MIN_TRADES or p < fp * MIN_RISE:
            continue
        if state.max_buy_lamports(mint) < STAKE:
            continue
        decided.add(mint)
        entry_price[mint] = p
        entry_slot[mint] = state.slot
        orders.append({"side": "buy", "mint": mint, "quote_lamports": STAKE,
                       "max_slippage_bps": 3000})
        free -= STAKE + tx
        slots -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
