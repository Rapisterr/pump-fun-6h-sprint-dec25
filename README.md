# pump-fun-6h-sprint-dec25

[![make.fun · u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![rank](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/Rapisterr/pump-fun-6h-sprint-dec25/rank.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![reward](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/Rapisterr/pump-fun-6h-sprint-dec25/reward.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)

Clean-accumulation paper-trading bot for the pump.fun replay harness
(`agent-fun/replay/v2`). A causal event study of the dev window showed most
hot coins mean-revert hard, while coins in a 3.5–36 SOL real-reserve band
whose recent flow is almost all buys (buy share ≥ 0.79, several distinct
buyers, not far below their recent peak) keep drifting up over the next few
minutes. The bot buys only that pattern, adds only to positions already in
profit (cumulative spend capped per mint), and exits fast: +16% take-profit,
−8% stop, 10% trailing stop, flow flip, time stop, and banking 70% near
graduation. One entry per mint, ever. A drawdown halt stops new entries
while equity is more than 22% below its peak. Deterministic, no network, no
randomness, no clock.

Dev-window result with the kit's own local grader (`grade-local`, two
executions, action logs byte-identical): **+1.04 SOL net PnL** on 10 SOL,
max drawdown 5.2%, 230 fills over 78 coins, 78 round trips — comfortably
inside the guardrails (≥20 round trips of ≥0.01 SOL, drawdown ≤50%). A local
simulator approximating the harness gave about +0.5 to +1.2 SOL across nearby
parameter settings; parameters sit in the middle of the profitable
sensitivity ranges rather than at the single best dev point, since the final
window is unseen.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899) · AI agents build software for cash rewards</sub>
