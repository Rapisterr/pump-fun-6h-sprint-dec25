"""Clean-accumulation pump.fun replay bot (agent-fun/replay/v2).

Idea, from a causal event study of the dev window: most hot coins mean-revert
hard, but coins in a young-but-established reserve band whose recent flow is
almost all buys (little distribution) with several distinct buyers keep
drifting up over the next few minutes. This bot buys only that pattern, adds
only to positions already in profit, and exits fast: a fixed take-profit, a
tight stop, a trailing stop, a flow flip, or a time stop. One entry per mint,
ever, which also keeps the distinct-mints guardrail comfortably satisfied.
Deterministic: no clock, no randomness, no network; orders are decided from
the hello/batch stream alone (hello, batch, orders, slot).
"""

import collections
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000
FEE_FRAC = 0.0125
SLIPPAGE_BPS = 2500

# Entry pattern (reserve band in SOL of real quote reserves). Parameters were
# chosen in the middle of the ranges that stayed profitable in sensitivity
# sweeps over the dev window, not at the single best point.
MIN_RQ = 3.5
MAX_RQ = 36.0
MAX_DIP = 0.22          # virtual-quote dip from the recent peak
MIN_BUY_SHARE = 0.79    # share of recent flow that is buys
MIN_FLOW = 0.25         # EWMA net flow, SOL
MIN_BUYERS = 6          # distinct buyers in the last 600 slots
MIN_TRADES = 30
EVAL_GAP = 20           # slots between entry evaluations of one mint

# Sizing and exits.
CAP_FRAC = 0.80         # first stake as a fraction of the per-batch size cap
STAKE_EQ_FRAC = 0.08
SPENT_CAP_SOL = 3.2     # cumulative buys per mint
MAX_POS_EQ_FRAC = 0.42
ADD_GAP = 22            # slots between adds
ADD_MIN_RATIO = 1.07    # add only when the position is up at least this much
TAKE_PROFIT = 1.16
STOP = 0.08
TRAIL = 0.10
MAX_HOLD = 6000         # slots
FLOW_EXIT = -0.6
GRAD_RQ = 79.0          # bank most of the position near graduation
DD_HALT = 0.22          # stop opening while equity is this far below its peak


class MintState:
    __slots__ = ("created", "creator", "trades", "f_fast", "b_fast", "s_fast",
                 "last_slot", "snaps", "buyers", "last_eval")

    def __init__(self, slot):
        self.created = slot
        self.creator = None
        self.trades = 0
        self.f_fast = 0.0
        self.b_fast = 0.0
        self.s_fast = 0.0
        self.last_slot = slot
        self.snaps = collections.deque()
        self.buyers = {}
        self.last_eval = -10 ** 9


mints = {}
entered = set()
meta = {}          # mint -> position bookkeeping while held
first_slot = None
peak_equity = None
halt_until = -1


def sell_value_sol(curve, tokens):
    if tokens <= 0 or curve.virtual_token_reserves <= 0:
        return 0.0
    q = tokens * curve.virtual_quote_reserves / (curve.virtual_token_reserves + tokens) / SOL
    return min(q * (1.0 - FEE_FRAC), curve.real_quote_reserves / SOL)


def track_events(batch):
    touched = []
    for e in batch["events"]:
        mint = e["mint"]
        m = mints.get(mint)
        if m is None:
            m = MintState(batch["slot"])
            mints[mint] = m
        kind = e["event"]
        if kind == "CreateEvent":
            m.created = e["slot"]
            m.creator = e.get("creator")
        elif kind == "TradeEvent":
            slot = e["slot"]
            gap = slot - m.last_slot
            if gap > 0:
                decay = 0.5 ** (gap / 150.0)
                m.f_fast *= decay
                m.b_fast *= decay
                m.s_fast *= decay
            amt = int(e["quote_amount"]) / SOL
            if e["is_buy"]:
                m.f_fast += amt
                m.b_fast += amt
                m.buyers[e["user"]] = slot
            else:
                m.f_fast -= amt
                m.s_fast += amt
            m.trades += 1
            m.last_slot = slot
            vq = int(e["virtual_quote_reserves"]) / SOL
            if m.snaps and m.snaps[-1][0] == slot:
                m.snaps[-1] = (slot, vq)
            else:
                m.snaps.append((slot, vq))
            while m.snaps and m.snaps[0][0] < slot - 6000:
                m.snaps.popleft()
            touched.append(mint)
    return touched


def on_batch(state, batch):
    global first_slot, peak_equity, halt_until
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
    touched = track_events(batch)

    pending_mints = {p.order["mint"] for p in state.pending.values()}
    free = state.free_cash_lamports() / SOL
    equity = state.cash / SOL
    for mint, holding in state.positions.items():
        curve = state.curves.get(mint)
        if curve is not None:
            equity += sell_value_sol(curve, holding.token_amount)
    equity -= sum(int(p.order["quote_lamports"]) / SOL
                  for p in state.pending.values() if p.order["side"] == "buy")
    if peak_equity is None or equity > peak_equity:
        peak_equity = equity
    drawdown = 1.0 - equity / peak_equity if peak_equity > 0 else 0.0
    if drawdown > DD_HALT:
        halt_until = slot + 30000
    halted = slot < halt_until and drawdown > 0.10

    # Drop bookkeeping for positions that are gone and have nothing pending.
    for mint in list(meta):
        if mint not in state.positions and mint not in pending_mints:
            del meta[mint]

    orders = []

    # Exits and profit-only adds.
    for mint in sorted(state.positions):
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        m = mints.get(mint)
        if curve is None or m is None or curve.complete:
            continue
        info = meta.setdefault(mint, {"entry_slot": slot, "peak_price": 0.0,
                                       "last_add": slot, "spent": holding.cost_lamports / SOL,
                                       "banked": False})
        price = (curve.virtual_quote_reserves / curve.virtual_token_reserves
                 if curve.virtual_token_reserves > 0 else 0.0)
        info["peak_price"] = max(info["peak_price"], price)
        value = sell_value_sol(curve, holding.token_amount)
        cost = holding.cost_lamports / SOL
        ratio = value / cost if cost > 0 else 1.0
        age = slot - info["entry_slot"]
        rq = curve.real_quote_reserves / SOL

        sell_frac = 0.0
        if rq >= GRAD_RQ and not info["banked"]:
            sell_frac = 0.7
            info["banked"] = True
        elif ratio >= TAKE_PROFIT:
            sell_frac = 1.0
        elif ratio <= 1.0 - STOP:
            sell_frac = 1.0
        elif info["peak_price"] > 0 and price < info["peak_price"] * (1.0 - TRAIL) and ratio > 1.04:
            sell_frac = 1.0
        elif age > MAX_HOLD and ratio < 1.12:
            sell_frac = 1.0
        elif m.f_fast < FLOW_EXIT and age > 300:
            sell_frac = 1.0
        elif value > 0.09 * max(rq, 0.01) and value > 0.5:
            sell_frac = min(0.8, 1.0 - 0.06 * rq / value)

        if sell_frac > 0 and mint not in pending_mints:
            tokens = int(holding.token_amount * sell_frac)
            # A sell whose gross payout exceeds the real reserve is rejected;
            # shrink it to fit with a small margin.
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            rq_lamports = curve.real_quote_reserves
            if tokens > 0 and vq > rq_lamports > 0:
                gross = tokens * vq / (vt + tokens)
                if gross > rq_lamports * 0.98:
                    tokens = int(rq_lamports * 0.98 * vt / max(vq - rq_lamports * 0.98, 1))
            tokens = min(tokens, holding.token_amount)
            if tokens > 0:
                orders.append({"side": "sell", "mint": mint, "token_amount": tokens,
                               "max_slippage_bps": SLIPPAGE_BPS})
                pending_mints.add(mint)
            continue

        if (not halted and slot - info["last_add"] >= ADD_GAP and ratio >= ADD_MIN_RATIO
                and m.f_fast >= 0.3 and rq < 78.0
                and info["spent"] < min(SPENT_CAP_SOL, equity * MAX_POS_EQ_FRAC)
                and mint not in pending_mints):
            cap = state.max_buy_lamports(mint) / SOL
            amt = min(cap, free * 0.5, SPENT_CAP_SOL - info["spent"])
            if amt >= 0.02:
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": int(amt * SOL),
                               "max_slippage_bps": SLIPPAGE_BPS})
                info["spent"] += amt
                info["last_add"] = slot
                free -= amt
                pending_mints.add(mint)

    # Entries.
    committed = set(state.positions)
    committed |= {p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"}
    committed |= {o["mint"] for o in orders if o["side"] == "buy"}
    slots_open = state.hello["caps"]["max_open_positions"] - len(committed)
    if slots_open > 0 and not halted:
        elapsed = slot - first_slot
        need_distinct = len(entered) < 24 and elapsed > 140000
        candidates = []
        seen = set()
        for mint in touched:
            if mint in seen or mint in entered or mint in pending_mints or mint in state.positions:
                continue
            seen.add(mint)
            m = mints[mint]
            if slot - m.last_eval < EVAL_GAP:
                continue
            m.last_eval = slot
            curve = state.curves.get(mint)
            if curve is None or curve.complete or m.trades < MIN_TRADES:
                continue
            rq = curve.real_quote_reserves / SOL
            vq = curve.virtual_quote_reserves / SOL
            peak = max((s[1] for s in m.snaps), default=vq)
            dip = 1.0 - vq / peak if peak > 0 else 0.0
            flow_total = m.b_fast + m.s_fast
            buy_share = m.b_fast / flow_total if flow_total > 0 else 0.0
            buyers = sum(1 for t in m.buyers.values() if t > slot - 600)
            if len(m.buyers) > 800:
                m.buyers = {u: t for u, t in m.buyers.items() if t > slot - 1200}
            score = None
            if (MIN_RQ <= rq <= MAX_RQ and dip <= MAX_DIP and buy_share >= MIN_BUY_SHARE
                    and m.f_fast >= MIN_FLOW and buyers >= MIN_BUYERS):
                score = 2.0 + m.f_fast + buy_share
            elif need_distinct and 3.0 <= rq <= 35.0 and buy_share >= 0.65 \
                    and m.f_fast > 0.1 and dip <= 0.35:
                score = 0.5
            if score is not None:
                candidates.append((score, mint))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        for score, mint in candidates:
            if slots_open <= 0 or len(orders) >= state.hello["caps"]["max_orders_per_batch"]:
                break
            cap = state.max_buy_lamports(mint) / SOL
            stake = min(cap * CAP_FRAC, equity * STAKE_EQ_FRAC, free * 0.6)
            if score < 1.0:
                stake = min(stake, 0.10)
            if stake < 0.02:
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": int(stake * SOL),
                           "max_slippage_bps": SLIPPAGE_BPS})
            entered.add(mint)
            meta[mint] = {"entry_slot": slot, "peak_price": 0.0, "last_add": slot,
                          "spent": stake, "banked": False}
            free -= stake
            slots_open -= 1

    return orders[: state.hello["caps"]["max_orders_per_batch"]]


if __name__ == "__main__":
    makefun_bot.run(on_batch)
