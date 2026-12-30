# Perpetual futures

FOMO also sells perpetual futures (perps): bets on a price with leverage, which never expire and
never deliver anything. They trade on Hyperliquid's own exchange, HyperCore, a chain of its own that
is neither an EVM chain nor Solana. Nothing there emits logs, so none of the listeners for the other
chains can see it; this document covers what is there instead and how to listen to it.

The perps are the largest part of FOMO's volume. Hyperliquid's own record of the orders that paid
FOMO a fee puts 2026-12-03 at 1,407,602,667 dollars of notional across 198,600 fills and 6,355
accounts.

## How a perp trade works

A FOMO user's perps account is an ordinary Hyperliquid account at the same address as their FOMO
wallet on every EVM chain. The app signs for it, and the user's cash sits in it as margin.

Three things tie that account to FOMO, and all three are public:

| What | Where it lives | What it says |
|---|---|---|
| The builder approval | the account's state; `approvedBuilders` | the account has agreed to pay FOMO's builder up to 0.1% of each order |
| The builder code | each order | this order came through FOMO, and pays it this fee |
| The referral code `TRYFOMO` | the account's state; `referral` | the account signed up to Hyperliquid through FOMO |

**The builder code is how FOMO is paid.** Hyperliquid lets an app attach its own address and a fee to
every order it places for a user (a builder code). The protocol charges that fee on top of its own
and pays it to the app, but only once the account has approved the builder, up to a cap it chooses.
FOMO's builder is `0x2a2b6b09…0d17` and its users approve a cap of 0.1%. The fee is set per account,
in each order:

| Fee | Accounts, 2026-12-03 | Share of the day's volume |
|---|---|---|
| 0.05% | 5,306 | 84.8% |
| 0.01% | 59 | 12.6% |
| others between 0 and 0.035% | about 45 | 2.6% |

**Each order also names a second FOMO account, which takes 40% of the fee.** An order can split its
builder fee with up to five other accounts (sub-builders), each share in units of 0.001%. FOMO's
orders name one, at 40000, which is 40%. The account it names is itself a FOMO account, and changes
from one order to the next, including between two orders by the same user; some orders name none.
Which account FOMO's servers put there, and why, is decided offchain and is out of scope here.

**The referral code is Hyperliquid's own referral program.** FOMO's referrer `0xa795fc88…b862ef`
owns `TRYFOMO` and is paid a share of the fees of every account it referred. On 2026-12-09 that was
97,761 accounts. Every account seen approving FOMO's builder was also referred under `TRYFOMO`.

**Where the fees go.** The builder's rewards are claimable, and anyone can read them: 6,806,431
dollars over the builder's life by 2026-12-09, of which 1,111,559 not yet claimed. Claimed fees
leave the builder as USDC sent to `0x2000…0000`, which is USDC's bridge onto HyperEVM, Hyperliquid's
EVM chain.

### Markets

FOMO's fills are on Hyperliquid's main venue and on venues other teams deploy on the same exchange
(HIP-3 venues), which carry stocks, indices and commodities under names like `xyz:SP500`. Each venue
settles in its own collateral, so a notional is not always in USDC:

| Collateral | Venues on 2026-12-09 |
|---|---|
| USDC | the main venue, `xyz`, `abcd`, `para`, `mkts`, `io` |
| USDH | `flx`, `vntl`, `km` |
| USDE | `hyna` |
| USDT0 | `cash` |

On every day read, 2026-11-03 to 2026-12-07, every fill FOMO was paid for was a perp: none was on
Hyperliquid's spot market, and none was a TWAP slice. Stop-losses and take-profits are trigger
orders, and made 1.4% of the volume on 2026-12-03.

## Margin

Cash reaches a perps account from the user's cash on Solana or an EVM chain, through Relay. On
Hyperliquid the deposit is a plain transfer of USDC (`send`) from Relay's solver, `0xf70d…dbef`,
which is the same address as its treasury on the EVM chains. A withdrawal is the user's own `send`
to Relay's collector, `0x66cf…2224`, which passes what it gathers on to the solver in batches
(`internalTransfer`). Both accounts serve every application Relay settles; on 2026-12-09 a 4-minute
window had 13 of the solver's 58 deposits going to FOMO accounts. Relay lists two more solvers on
Hyperliquid, `0xbbb1…ac0e` and `0xc1a6…9678`, which sent nothing in the 24 hours to 2026-12-15; the
listener follows them too, so a deposit moved onto either is still heard.

A deposit carries no Relay order id, so it cannot be joined to the payment that started it the way
a buy on an EVM chain is joined to its payment on Solana. That payment is a `PAY` with no fill on any
chain this repository reads as a token chain, and [`06-dataset.md`](06-dataset.md) counts it under
`chain unknown`.

The same lookup that marks a trade marks a deposit, with one catch: a new account's first deposit
arrives before its approval. The deposit opens the account, and the app approves the builder on it
next, 2 to 17 seconds later on all 46 new accounts timed on 2026-12-30. New accounts were 47 of the
282 FOMO accounts that Relay's solver paid in six hours that day. So a deposit to an account that
has not approved the builder is asked about again, 10 and 30 seconds after it landed, before it is
called another application's.

## Listening

Hyperliquid offers four ways to see trades, and only one of them reaches every FOMO trade as it
happens:

| Source | What it carries | Why it is or is not the one |
|---|---|---|
| `trades`, per market, on `wss://api.hyperliquid.xyz/ws` | every fill on that market, with both accounts | **used**: every market fits on one connection, but it does not say which app an order came through |
| `userFills` and `userEvents` | an account's fills, with the builder fee | ten accounts per IP address; FOMO had 6,355 on 2026-12-03 |
| `explorerTxs` on `wss://rpc.hyperliquid.xyz/ws` | transactions, with the builder in each order | one transaction per block, a sample |
| `blockDetails` on the explorer | every transaction in one block | 40 of the 1,200 weight an IP address has a minute, at about 15 blocks a second |
| The builder file, `stats-data.hyperliquid.xyz` | every fill that paid FOMO's builder, for one UTC day | **used to check**: complete, published a day or more after the day ends |

So a listener hears every trade on every market and decides per account. The rules,
[`07_listen_hyperliquid_trades.py`](../scripts/07_listen_hyperliquid_trades.py) applies all of them:

1. **Subscribe to `trades` on every market of every venue.** `perpDexs` lists the venues and `meta`
   each one's markets; there were 369 on 2026-12-09. Read the list again every ten minutes and
   subscribe to anything new, because markets are listed and delisted during the day. A read of
   the list that fails keeps the markets already subscribed.
2. **Look each account up once with `approvedBuilders`, on an info node.** An account that has
   approved `0x2a2b6b09…0d17` is a FOMO account. The public API allows about sixty of these lookups a
   minute, and a 10-minute run met 4,169 distinct accounts, so the lookups go to a node of your own:
   `HYPERLIQUID_MAINNET_INFO`. Ask a "no" again after an hour, since the account may sign up.
3. **Test both accounts in a fill.** `users` is the buyer and then the seller. A FOMO order can rest
   on the book and be filled as the maker, which was 4.6% of FOMO's volume on 2026-12-03.
4. **Skip what was before the run.** A market's first message after subscribing replays its last
   30 trades; a trade in it older than the subscription is history. Every later message is live,
   so no local clock decides it. On 2026-12-10 all 369 markets sent that first message within
   0.6 s of confirming, quiet ones too, and no trade in a replay was sent again.
5. **Skip TWAP slices.** A slice is placed by the protocol, carries no transaction, and the fill it
   crosses into has a hash of all zeros. FOMO places no TWAP orders, so a FOMO account on the side
   that crossed was trading elsewhere. The hash belongs to the side that crossed, `side` in the
   trade: a FOMO order resting on the book that a slice filled has the same hash and is FOMO's.
6. **Mark accounts that trade elsewhere.** A few FOMO accounts also trade through other apps or
   their own code, some of them in volume. When a FOMO account is first seen, read its last three
   days of fills (`userFillsByTime`, public API only, 2,000 fills a page and an account's latest
   10,000 at most); an account that placed a fifth or more of its own orders without paying a
   builder has its rows marked `?`. Neither an account's orders nor its order history name the
   builder, so its fills are the only evidence. Hold the account's first rows until that read
   returns, up to 5 seconds: an account trading elsewhere shows it in its very first fills. The
   reads share the public API's budget, so the first minutes of a run, which meet hundreds of FOMO
   accounts at once, can print rows before their account is read. Those rows are marked `?` too,
   and counted, and so are the rows of an account whose read failed, which is tried again a minute
   later: an unread account is not a clean one.
7. **Treat silence as a failure.** Send `ping` every 20 seconds; a socket that has delivered nothing,
   not even a `pong`, for 45 seconds is gone. The feed has no replay, so a run that loses its socket
   stops, and the builder file covers the gap.

What the rules cannot see is a FOMO account's position closed by the protocol (a liquidation): it
prints in `trades` like any other fill, and pays no builder fee. Orders that have not filled, open
limit orders and untriggered stop-losses, are never in `trades` at all.

[`08_listen_hyperliquid_margin.py`](../scripts/08_listen_hyperliquid_margin.py) listens to the
margin. `userNonFundingLedgerUpdates` on Relay's three solvers and on its collector, four of the ten
accounts a connection may follow, carry every deposit and every withdrawal, and the same
`approvedBuilders` lookup on the counterparty keeps FOMO's. Over six hours on 2026-12-10 the first
solver's and the collector's ledgers held user sends, the collector's batched `internalTransfer`s to
the solver, and one bridge `deposit`; the batches are Relay's own and counted, and so is any entry
that is not a transfer.

### How well it works

Measured on 2026-12-09 by holding every row of a live run against the fills of the account it
names, which say whether the order paid a builder. Which side to keep was settled first, over a
10-minute run of 639 rows:

| Rule | Rows that were FOMO's | FOMO volume caught |
|---|---|---|
| Approved accounts, either side | 99.4%, and 100.0% of the volume | 100% |
| The same, taker side only | 99.3% | 97.0% |

`07` as it stands, over 10 minutes from 17:45 UTC: 418 rows from 132 accounts. Every one of the 397
unmarked rows paid FOMO's builder, 98.5% of the volume, and none of the 21 rows marked `?` did. No
fill that paid FOMO's builder was missed, and no row printed before its account's history was read.
An earlier 20-minute run without the hold printed 141 rows, a million dollars, for one account that
trades mostly elsewhere before its history came back; that is what the hold is for.

Over 600 seconds the public feed delivered 35,931 trades with a median of 0.44 s from the trade's
time to arrival, and 1.3 s at the 99th percentile. Lookups on the node took 181 ms at the median and
failed none of 4,169 times; none of 1,000 accounts answered "no" became "yes" within the run.

## Checking a run

[`maintenance/builder_fills.py`](../scripts/maintenance/builder_fills.py) reads the builder file.
Given days, it totals each one; given `check` and a recording, it holds the recording's rows against
the file in both directions. A row the file does not hold is a liquidation or a trade placed
elsewhere; a fill the file holds and the run never printed is a hole in the recording. A run started
with wallets is checked with the same wallets after the recording. The first 30 seconds of a run,
spent reading the market list and subscribing, are not held against it, and the check ends at the
last fill a row names, since the recording does not say when the run stopped hearing.

Two recordings of `07` on 2026-12-10, held against that day's file once it was published: of 173
rows, 164 were confirmed outright, 6 confirmed though marked `?`, and the 3 the file does not hold
were all marked `?`. Neither window held a fill the run never printed, over 95,000 dollars of
notional between them.

| Day | Notional | Builder fees | Accounts | The largest account |
|---|---|---|---|---|
| 2026-11-03 | 48M | 20k | 1,503 | 19.5% |
| 2026-11-26 | 53M | 21k | 2,038 | 9.1% |
| 2026-12-01 | 376M | 168k | 3,848 | 42.1% |
| 2026-12-02 | 129M | 60k | 1,935 | 53.7% |
| 2026-12-03 | 1,408M | 620k | 6,355 | 30.6% |
| 2026-12-04 | 678M | 293k | 6,243 | 15.6% |
| 2026-12-07 | 279M | 129k | 4,853 | 28.5% |

One account, `0xcefb139f…3b912b`, was the largest every day from 2026-12-01 to 2026-12-07. On
2026-12-03 it traded 430M across about 10,000 fills, 95% of them crossing the spread, almost all in
BTC and ETH, and 0.02% of it against another FOMO account. Hyperliquid's referral record has it
joining under `TRYFOMO` on 2026-11-17, with 1.85 billion dollars of volume on Hyperliquid by
2026-12-09.

## Where this comes from

Read from Hyperliquid on 2026-12-09. The builder, its approvals and caps, and the `TRYFOMO` code
came from 25 FOMO wallets recorded by the listeners on the EVM chains: 7 had perps accounts, each had
approved one builder, the same one. The fee in an order, the sub-builder share, the order types and
the absence of TWAP orders were read from orders through `txDetails` on Hyperliquid's explorer and
from the builder files for 2026-11-03, 2026-11-26, 2026-12-01 to 2026-12-04 and 2026-12-07, which also give
every figure in the volume table and the fee table. The referral counts, the builder's rewards and
the way its fees leave were read from `referral` and `userNonFundingLedgerUpdates` on the builder
and the referrer. Relay's two accounts were read off their ledgers live, over 4- and 5-minute
windows, with every counterparty looked up for its approval and its referral code. The listening
rules were measured over live runs of 4 to 20 minutes, each row checked against the account's own
fills; the dead ends were each tried the same day. Which info requests a node answers was read
on Chainstack's Hyperliquid node. `maintenance/verify_registry.py` re-checks the builder, its cap
and fee, the referral code, Relay's accounts, Relay's published list of its Hyperliquid solvers and
every market's collateral. That list, and each listed solver's ledger history, was read on
2026-12-15. When a new account approves the builder was read on 2026-12-30: the solver's ledger marks a
deposit that opened an account with a 1 USDC fee, and the approval is the `approveBuilderFee` action
in the account's own transactions, which `userDetails` returns, with their times, on the same
Hyperliquid API that serves `txDetails`.

From Hyperliquid's documentation, read on 2026-12-09: the meaning of the builder and sub-builder
fields and their units, and the per-IP limits on connections, subscriptions, users and request
weight.

From FOMO's app. That it lists perps — iOS v1.87.1, captured 2026-08-31.
