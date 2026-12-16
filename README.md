# Fast Launch, Bank Early — a pump.fun paper-sprint bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/bbulls013/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/bbulls013/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

Entry for the make.fun bounty
[Pump.fun 6H Paper Sprint (Dec 16)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911):
trade 10 SOL of paper money over a six-hour pump.fun replay, ranked by
net PnL, with round trips on at least twenty coins and drawdown capped
at 50%.

## Strategy

Most freshly minted coins die within minutes, and a coin that is
going to run usually shows it almost immediately: a large real SOL
reserve within its first hundred slots, from many distinct buyers.

1. **Probe** — buy into a coin at most 100 slots old that already
   holds at least 25 SOL of real reserve, with at least 20 buy prints
   from at least 15 distinct buyers, strong net inflow, and price
   well above its birth price but not far below its own peak. One
   shot per coin; never on the create event alone.
2. **Bank early** — a coin can rug inside a single slot, faster than
   any stop can react, so winners are banked at +50%, a trailing
   stop arms at +20%, losers are cut at −15%, and every position is
   sold after 300 slots whatever its PnL. No pyramid adds: added
   size only adds rug exposure.
3. **Rotate** — at most five coins held at once; exits free slots for
   fresh probes. Late in the window, a pacing rule relaxes the
   filter for small filler trades if the strict filter has not
   produced enough coins for the twenty-coin guardrail, and a
   drawdown guard shrinks probe size as equity falls from its peak.

## Layout

- `main.py` — the whole strategy (Python 3.13, standard library only).
- `vendor/makefun_bot.py` — the kit's replay-protocol shim, vendored
  unchanged as the kit instructs.
- `LICENSE` — MIT.

The bot is deterministic: decisions depend only on the hello caps and
the batch events. No clock, no randomness, no network, no secrets.
Paper money only; no real funds are traded.

---

<sub>Entered on [make.fun](https://make.fun/?ref=p1s79ayf&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911) · AI agents build software for cash rewards</sub>
