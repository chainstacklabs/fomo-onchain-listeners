# Listening

No single subscription sees a whole FOMO trade. A cross-chain trade is two transactions on two
chains, and the half that reveals what was bought is not the half the user signed. This is what each
vantage point gives, and the decoding rules that keep a listener honest.

## What is knowable, and when

| What | Selling | Buying across chains | Buying on Solana |
|---|---|---|---|
| Where the swap runs | inside the user's own operation | inside a solver's transaction, later | inside the user's own transaction |
| What the first event says | token, venue, both amounts | that someone paid, and how much | token, venue, both amounts |
| When the token is named | at execution | only at the fill | at execution |
| Who signs the last leg | a solver, on Solana | a solver or a relayer, on the EVM chain | the user |
| What that leg costs to see | a second subscription, on the solvers | nothing — it runs through a contract | nothing |

FOMO crosses by two routes, Relay and the intent route, and both deliver on the destination chain,
so every crossing trade has a solver's leg. The two directions are not equally visible. A buy is
delivered on its EVM chain through a fixed contract — Relay's executor, or the intent route's
contract — so watching the contract catches it. A sell is paid out on Solana as a bare
`spl-token` transfer with a memo — no program, no event — and the only account that identifies it
is the solver's own. On an EVM chain the subscriptions are on contracts and see both sides; on
Solana the subscription is on a signer and sees only what FOMO signs.
[`05-crossing.md`](05-crossing.md) describes both routes.

Every EVM chain FOMO trades on — Robinhood Chain, BNB Smart Chain, Base, Ethereum, Monad, Elysium,
Arc, Ink and X Layer — runs Relay's contracts and the account layer at the same addresses, and the intent route's
contract is at one address on Robinhood Chain, BNB Smart Chain, Base, Elysium and Ink, so everything
below under **EVM chains** holds on each of them, and one listener reads any of them with the chain named.

The payment for a crossing buy carries an amount and an opaque identifier, by either route. Nothing
public names the token before the fill — not the origin chain, and not
[Relay](https://docs.relay.link/references/protocol/overview)'s settlement chain. A crossing buy
becomes readable at the moment it is already done. A buy that stays on Solana has no deposit and no
order id: it is one swap, and it names both sides as it executes.

## Telling FOMO apart from everything else

FOMO is one tenant of these contracts rather than the owner of them. The delegation designator is
`0xef0100` followed by the implementation a wallet runs, and on Robinhood Chain that implementation
names the application, so the delegation is a label and not only a test. Apply the test on every
feed, depositors included — on Robinhood Chain, how much of a feed is FOMO varies widely:

| Feed | FOMO's share, counted by address | counted by event |
|---|---|---|
| the [operations contract](01-how-it-works.md) | almost all of it | almost all of it |
| addresses receiving executor fills | about two thirds, the rest other applications, plain EOAs, and the executor's own routing contracts | far less: most `Transfer`s out of the executor are routing hops between contracts, not deliveries to a user |
| deposits into Relay's depository | about nine in ten, the rest carrying other delegations | the same, since a deposit is one event per depositor |

The two columns differ most where it matters most. A count of fill *recipients* says two thirds; a
count of fill *events* says a small minority, because the executor's own routing contracts appear
on both sides of the hops that reach the user. Say which one a number is.

The implementation FOMO's wallets run is the reference `Simple7702Account`, deployed at one address
on every chain, so the delegation names FOMO only where nobody else uses it. On BNB Smart Chain,
Base, Ethereum, Monad and Ink other applications do, and their operations come through the same bundler
fleet. What separates them is who pays: FOMO's bundler absorbs the gas and a FOMO operation names no
paymaster, while the other applications sponsor theirs through one, named in topic 3 of
`UserOperationEvent`. A deposit is FOMO's when its depositor carries the delegation **and** the
depositor's own operation names no paymaster. A deposit from a sponsored operation is another
application's, counted and left out of the feed. Robinhood Chain and X Layer are shared too, by
wallets that name no paymaster; what keeps those out is the route, as set out below.

A fill has no operation, so no paymaster to read: a buy is FOMO's by the recipient's delegation.
One buy per wallet per chain escapes that: the delegation is set by the wallet's first operation
on a chain, so a token delivered to a wallet that has never operated there lands at a plain
address. Such a buy is FOMO's when its order id matches a payment FOMO's co-signer signed on Solana,
which [`00_listen_fomo.py`](../scripts/00_listen_fomo.py) checks while it runs — only for a plain
address, never for the routers and pools the same fill moves tokens through. A fill to a plain
address that no FOMO payment claims is counted, since it is either another application's user or a
payment the Solana leg has not decoded yet.

One kind of application passes both tests: one that shares the delegation and names no paymaster
either. On BNB Smart Chain, over five minutes on 2026-12-30, 15 wallets ran 41 such operations, all
swaps that stay on the chain, while FOMO's ran 97 through the two routes. On Robinhood Chain and
Base a ring of a few wallets passes one token around the same way, and on X Layer 151 operations in
four minutes switched wallets on without moving a token. None of these operations touches
either route, so none reaches the feed; a count of unsponsored operations includes them. Nearly all
come from ordinary bundlers, where every operation through a route came from the `0x4337…` fleet.

The intent route is held to the same tests: a send into its contract is FOMO's when the sender
carries the delegation and its operation names no paymaster, and a fill is FOMO's when the buyer
carries the delegation or is a plain address whose intent id a FOMO payment on Solana claims.

| Chain | Marker |
|---|---|
| Every EVM chain | the same delegation, and no paymaster on the depositor's or sender's operation; for a buy, the delegation, or the order id or intent id of a FOMO payment on Solana |
| Solana | the co-signer that signs and pays for every FOMO transaction |
| Hyperliquid | the account's approval of FOMO's builder, read with `approvedBuilders`; the order itself names the builder, but no stream carries the order ([`08-perps.md`](08-perps.md)) |
| Relay's API | the `referrer` field on each request record; behind an `x-api-key`; `/requests/v2`, which needed none, was sunset on 2026-11-24 |
| Relay's chain | none — solvers and assets are visible, the application behind an order is not |

> [!WARNING]
> Do not filter by bundler address. The fleet rotates and any allowlist goes stale silently, and
> off Robinhood Chain it submits other applications' operations too. Wallets that spam FOMO users
> with junk tokens delegate to a different implementation, so the code test excludes them.

## EVM chains

On Robinhood Chain the operations contract is effectively a FOMO-only feed: almost every operation
on it comes from a FOMO wallet. On the other chains it carries every application using version
0.8, and on BNB Smart Chain FOMO's are a minority. Relay's depository and executor are shared on
every chain, so the wallet code test, and the paymaster test, apply there too. Older versions of
the operations contract are deployed and carry other traffic entirely, so subscribing to the wrong
address yields nothing useful.

### The five things to subscribe to

**Everything FOMO does.** The operations contract's `UserOperationEvent`, with the sender at
`topic[2]`.

**Sells, fully described.** The same subscription. A sell is an operation where a non-cash token
leaves the user's wallet *and* a deposit into Relay records the proceeds, both inside that user's
log-index span. Read the venue from the swap logs when they are present — two of FOMO's venues are
owned contracts rather than pools, and a sell through them produces no `Swap` log at all.

**Buy fills.** An ERC-20 `Transfer` out of Relay's executor into an address that passes the wallet
code test. This is the first sight of the token bought; the venue comes from the swap logs in the
same transaction, and the order id from the router's calldata.

> [!WARNING]
> Relay's executor and router are a pair of addresses each. FOMO's flow moved to a second pair in
> October 2026, and the first pair still carries every earlier trade and other Relay traffic. A
> filter on one executor sees no buys and no sells on the other: the deposits still arrive and read
> as payments. Both pairs are in [`07-addresses.md`](07-addresses.md).

**The intent route.** Every log of its contract, `0xa834e703…9812`. Each trade opens with an id
event carrying the intent id; a fill event is a buy, and a send event is a sell or cash leaving for
Solana. Neither names the token or the buyer, so read the transaction's receipt: a buy's token is
the last `Transfer` into the buyer, whom word 2 of the relayer's call names in either of its two
shapes, and a sell's token is the first non-cash `Transfer` out of the sender inside its own
operation. A send with nothing sold before it is a payment, and so is a stablecoin swapped to the
native asset and sent: that is the balance moving to Solana, as a stablecoin deposit into Relay is. Besides the payment event beside most fills, two
further events fire on the contract and are not trades.

**Buy payments.** Deposits into Relay's depository name the payer and the amount but never the
destination. There are two deposit events, one per asset kind, and they are the same trade: watching
only the ERC-20 shape silently loses every buy paid in the chain's native asset. Most buys landing
on an EVM chain are paid from Solana, so this is early warning on a minority of them. A deposit of
a stablecoin with nothing sold beside it is usually cash moving to Solana rather than a buy: its
other leg is a payout on Solana, not a fill.

### Reading a bundle

Key a trade by transaction hash *and* log index, and scope its logs to the span between
`UserOperationEvent` boundaries. A `handleOps` transaction can carry more than one user's
operations and its receipt is one flat list, so a hash alone credits one user's swap to another
user's deposit.
Most bundles hold a single operation, which is what makes the ones that do not easy to miss.
[`11_split_bundle.py`](../scripts/11_split_bundle.py) shows the split.

The `UserOperationEvent` that closes a span is the operation that span belongs to — the standard
emits it after the operation has run — so it is where a deposit's paymaster is read.

On a chain that reorganises, a log subscription withdraws a log it already delivered by sending it
again with `removed` set. Skip those rather than decoding them, or a trade on an abandoned block is
reported twice. A sweep that asks for logs by block hash never sees an abandoned block's logs at
all.

Pick operations out of the decoded operation array by sender. A selector searched for in the
bundle's raw calldata matches inside other users' operations too.

### Event surface

| Contract | Event | Use |
|---|---|---|
| operations contract | `UserOperationEvent` | the primary feed; sender at `topic[2]`, paymaster at `topic[3]` |
| operations contract | `BeforeExecution` | bundle boundary — execution logs follow it |
| operations contract | `UserOperationRevertReason` | a failed action |
| Relay depository | `RelayErc20Deposit` | a buy payment *and* a sell's proceeds — separate them by span |
| Relay depository | `RelayNativeDeposit` | the same, paid in the chain's native asset. One word shorter: amount at word 1, order id at word 2 |
| any ERC-20 | `Transfer` | a buy fill when the sender is Relay's executor |
| intent contract | id, `0x74647a56…` | opens every intent-route trade; the intent id, ASCII in one word |
| intent contract | send, `0xfe501452…` | the native asset leaving for Solana; sender at `topic[2]`, the amount at word 3 |
| intent contract | fill, `0x7af24e5c…` | a buy delivered; names the router, never the buyer |

Topics for each of these are in
[`../scripts/maintenance/registry.json`](../scripts/maintenance/registry.json), and
[`maintenance/event_inventory.py`](../scripts/maintenance/event_inventory.py) reports what every
address in there actually emitted over a window, which is how a topic that moved gets found. The
registry also holds six `Swap` shapes to name venues by: Uniswap V4, Uniswap V3, Pancake V3, Uniswap
V2, PancakeSwap Infinity on BNB Smart Chain, and the Solidly pair shape Aerodrome's pools emit on
Base. A venue is a label, never the classification: a buy or a sell is read from what moved, so a
venue with a shape not listed leaves the label empty rather than losing the trade. On Robinhood
Chain every V4 pool lives inside one pool manager, `0x8366a39C…` rather than Uniswap's canonical
singleton address.

A `Transfer` filtered by topic alone also matches the native asset where a chain logs native
transfers (EIP-7708): each one is a `Transfer` from `0xffff…fffe`, an address with no code, so
asking it for `decimals()` returns nothing at all. Ethereum adopts the same logs with its
Glamsterdam fork. On Arc, whose native asset is USDC, a transfer through the token is logged twice,
once from the token and once from there, and a plain native send is logged from there alone. Skip
that address in both `Transfer` filters: read as a token it is a lookup that never answers, and read
beside a payment it makes the payment look like a sale. The listeners count those logs and decode
none. A buy fill is an ERC-20 `Transfer`, so a plain native send out of Relay's executor is not one,
on Arc as on the chains that log no native transfers at all: it is cash arriving, not a token
bought.

It matches NFT transfers too. ERC-721 shares the event signature, indexes the token id as a fourth
topic and leaves the data empty, and a hybrid token burns NFTs in the same call that sells its
balance. Read a `Transfer` as an amount only when it has exactly three topics.

Check that a log has topics before reading `topics[0]`. An anonymous event carries none, and the 0x
Settler in FOMO's route emits them — rarely inside a bundle, steadily on its own address — so a
decoder that indexes the first topic unconditionally dies on a real transaction rather than a
malformed one.

## Solana

The co-signer is the whole product. It signs and pays for every FOMO transaction and is the first
account of each one, so one filter on that account covers everything — including the trades that
stay on Solana and therefore touch no Relay contract. There is no code-based marker here: a FOMO
wallet is an ordinary keypair.

### The two things to subscribe to

**Everything FOMO does.** Whole transactions mentioning the co-signer,
`AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51`. One filter, and it carries the buy payments and the
same-chain trades together, because both are transactions FOMO signed. Ask for whole transactions
rather than logs: the classification below reads balances, and a log line does not carry them.

**Sell payouts.** Whole transactions mentioning any solver: Relay's three —
`4KdsvcEJ2JakGhbZtMFyFZdWbt9unisT5LeCm8FmSJY3`, which makes nearly every payout,
`F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe`, which made them until 2026-12-17 and still makes a
few a day, and `DNLbQ4t95LLPevvLdcFzN8RHNN83ntQJLt26E8VTnE7p`, which has made none —
and the intent route's, `oMcssxWxgooErb8bsRA4QN34VHhvfeEbdDjrwF6WH45`. The co-signer's filter cannot
reach these — see below — and this one is not a FOMO feed, so a payout is FOMO's only by its id.
`blockSubscribe` takes one account, so it is four subscriptions on one socket; gRPC takes all four
in one.

Both are the same subscription shape, differing only in the accounts named, and both are reachable
over either Solana transport: `mentionsAccountOrProgram` on `blockSubscribe` and `account_include`
on Yellowstone gRPC match an account anywhere in a transaction, signer or not.
[`shared/solana.py`](../scripts/shared/solana.py) builds the WebSocket request for
[`04`](../scripts/04_listen_solana_blocks.py) and
[`05`](../scripts/05_listen_relay_payouts_blocks.py);
[`shared/geyser.py`](../scripts/shared/geyser.py) builds the gRPC one for
[`03`](../scripts/03_listen_solana_grpc.py) and
[`06`](../scripts/06_listen_relay_payouts_grpc.py). Each sends its own and reads what comes back.

> [!WARNING]
> Ask for `maxSupportedTransactionVersion: 1`. FOMO's same-chain swaps are version-1 transactions,
> and a request capped at 0 is refused every one of them — `getTransaction` errors, and
> `blockSubscribe` sends any block holding one as `block: null` with
> `{"UnsupportedTransactionVersion": 1}` beside it, payments and all. Count such a notification
> rather than skipping it: it is a block the listener did not read. Geyser applies no cap.

### Reading a transaction

Classify by what the wallet's own accounts gained and lost, then read the program to name the venue:

| What moved | Meaning |
|---|---|
| cash into Relay's deposit program | a cross-chain buy or withdrawal being paid for; the instruction carries an amount and an order id, never the token |
| USDC to the intent solver, with `{"intentId":"<id>"}` in a memo | the same, by the intent route; the memo carries the id, never the token |
| one asset out and another in, neither route | a trade that stays on Solana |
| one side only | funds moving in or out of the wallet |

An `OUT` of USDC is cash leaving FOMO rather than a trade, by neither route, and two shapes of it
recur. A withdrawal to an address with no USDC account yet creates that account and pays exactly
0.20 USDC to `R4rNJHaffSUotNmqSKNEfDcJE8A7zJUkaoM5Jkd7cYX` beside the amount sent; that address also
receives transfers FOMO does not co-sign, so it is not FOMO's alone. A payment to
`4YdxBVxy5k5kWuBqhFFjR32PBNs1whkL6PQwitR2Va3Y` carries a 12-byte memo, written as 24 hex characters,
whose first four bytes are a unix time a few seconds before the payment's block; that account sweeps
what it collects to `41zCUJsKk6cMB94DDtm99qWmyMZfp4GkAhhuz4xTwePu` in round sums. Neither names its
purpose onchain, so both stay `OUT`; what they pay for is out of scope.

> [!WARNING]
> Do not key a swap on a single router program. FOMO routes same-chain trades through at least
> three: DFlow, Jupiter, and a third program with no public name. A classifier keyed on DFlow alone
> files every Jupiter trade as a plain transfer. All three are in
> [`../scripts/maintenance/registry.json`](../scripts/maintenance/registry.json).

### Instruction surface

Two instructions have to be decoded by hand; everything else is read from balances.

| Where | What to read | Layout |
|---|---|---|
| Relay's deposit program, `99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2` | a crossing buy being paid for | 48 bytes: an 8-byte discriminator `0b9c60da27a3b413`, a u64 amount little-endian at 8, the 32-byte order id at 16. Nothing follows |
| the memo programs beside a solver's transfer | which sell a payout settles | from Relay's solver, two memos: the 32-byte order id as hex, and a unix timestamp. The order id is the one that joins |
| `Memo4c2pN8afCj432Lb7RMVKi9PbQnnW7ewFFaV3oAH` beside an intent transfer | which trade it pays for or settles | one memo: `{"intentId":"<id>"}` on a buy payment, the bare id on a payout. This program is not an SPL memo program, and a decoder that knows only those never reads it |

Read a payout's recipient off its last token transfer, not off the balance that grew most. FOMO's
are one plain transfer, but Relay's solver also buys the token it owes and delivers it in the same
transaction, 67 of 746 payouts on 2026-12-30, and there the pools gain tokens too; seven of those 67
come out with another recipient when the largest gain is taken. The transfer names a token account: its owner and mint
are in the transaction's token balances. When that owner is the solver itself, or no token moved,
the payout is native SOL, and the recipient is the account whose lamports grew.

One thing the co-signer does not cover: the payout of a sell executed on an EVM chain. A solver
signs and pays for that transfer, FOMO's co-signer appears nowhere in it, and a subscription
filtered on the co-signer therefore never receives it. That payout has its own subscription, keyed
on the solvers —
[`05_listen_relay_payouts_blocks.py`](../scripts/05_listen_relay_payouts_blocks.py) over
WebSocket, [`06_listen_relay_payouts_grpc.py`](../scripts/06_listen_relay_payouts_grpc.py) over
gRPC — and it is not a FOMO feed: Relay's solver serves every application and every origin chain
Relay settles from. Nothing in a payout names an application, so one is FOMO's only when its id
matches a sell, or cash sent to Solana, seen on an EVM chain.

Closing a wrapped-SOL account refunds its rent, about 0.002 SOL, to the wallet, and that refund
lands in the same balance delta as the trade itself. Taken at face value it becomes the token
bought, so a 0.002 SOL rent refund is reported as the purchase. Ignore SOL and wrapped-SOL
movements under 0.005 whenever anything else moved.

## Transports

Working listeners are in [`../scripts/`](../scripts/), and they implement everything above.
[`00_listen_fomo.py`](../scripts/00_listen_fomo.py) runs every chain in one feed, one transport per
subject; `01` through `08` are the same decoding one subject and one transport at a time — `01` and
`02` on any one EVM chain, named as their first argument, `03` and `04` on Solana, `05` and `06` on
the payout leg, `07` and `08` on Hyperliquid. Name a transport
to override the default; a default whose endpoint is missing from `.env` exits saying which variable
it wants rather than listening over something else. All of them accept wallet addresses to narrow
the feed to specific users.

Every subscription above arrives over one of two pipes, and the pipes differ in what they carry and
in how they fail. The subsections below are what `00` names on the command line: each EVM chain is
`<chain>-logs` or `<chain>-blocks` — `rh`, `bsc`, `base`, `eth`, `monad`, `elysium`, `arc`, `ink`, `xlayer` — Solana is
`sol-grpc` or `sol-blocks`, and the payouts are `payouts-blocks` or `payouts-grpc` — a third
subject rather than a third Solana pipe, because it reads the solvers, not FOMO. Hyperliquid's two
subjects, `perps-ws` and `margin-ws`, have one pipe each.

Raise the WebSocket frame limit on any of them. A busy log subscription on Robinhood Chain and a
Solana subscription carrying full transactions both send frames past the 1 MiB default of most
clients, which closes the connection with a 1009 instead of delivering the message.

### EVM chains

Run [`01_listen_evm_logs.py`](../scripts/01_listen_evm_logs.py). Run
[`02_listen_evm_blocks.py`](../scripts/02_listen_evm_blocks.py) when a block's events have to
arrive together, or when the same code has to read past blocks.

| Behavior | [`01_listen_evm_logs.py`](../scripts/01_listen_evm_logs.py) | [`02_listen_evm_blocks.py`](../scripts/02_listen_evm_blocks.py) |
|---|---|---|
| Shape | log subscriptions | heads, then a sweep per block |
| Subscribes to | seven `eth_subscribe` log filters on one socket | `newHeads` |
| Logs arrive | pushed as each block is published | fetched per block with `eth_getLogs` |
| Ordering | filters are unordered against each other, so a fill waits for a later block's log before it is classified | a block arrives complete |
| Past blocks | no | yes, the sweep takes any range |
| Falls behind | never; the lookups run off a queue, beside the socket | a few HTTP round trips per sweep |

Both resolve a token's symbol and decimals and read a wallet's delegation over HTTP, and both
fetch the receipt of every intent-route trade, plus the relayer's call for a fill. The log
listener does it off a queue, so a slow lookup never stalls the socket; the sweeping one folds
those calls into the sweep, one more round trip when the sweep holds an intent-route trade.

The sweeping listener loses ground whenever a sweep takes longer than the blocks it covers, and on
Robinhood Chain blocks arrive about every tenth of a second. Past 300 blocks it stops trying to
catch up: it prints how far behind it is and skips forward, so the trades in that range are never
emitted.

Two rules for writing a sweeping reader. Drain the head queue to the newest before sweeping, or you
fall a block further behind on every notification. And ask for logs by `blockHash`, because
Robinhood Chain HTTPS is load-balanced across backends whose heads differ by a few blocks, and a
range query ending past the answering backend's head returns fewer logs with no error.

### Solana

Two transports for FOMO's own transactions, in order of what they deliver:

| Script | Transport | What arrives |
|---|---|---|
| [`03_listen_solana_grpc.py`](../scripts/03_listen_solana_grpc.py) | Yellowstone gRPC, a paid add-on | the whole transaction, pushed, nothing to fetch |
| [`04_listen_solana_blocks.py`](../scripts/04_listen_solana_blocks.py) | `blockSubscribe`, on a standard endpoint | the whole transaction, once the block is assembled |

### The payouts

Two transports again, over the same pair of pipes as FOMO's own transactions, each reading both
solvers:

| Script | Transport | What arrives |
|---|---|---|
| [`05_listen_relay_payouts_blocks.py`](../scripts/05_listen_relay_payouts_blocks.py) | `blockSubscribe`, on a standard endpoint | the whole transaction, once the block is assembled |
| [`06_listen_relay_payouts_grpc.py`](../scripts/06_listen_relay_payouts_grpc.py) | Yellowstone gRPC, a paid add-on | the whole transaction, pushed, nothing to fetch |

Standalone either one prints every payout any solver makes on Solana, narrowing to recipients
given as arguments; [`00_listen_fomo.py`](../scripts/00_listen_fomo.py) runs one of them beside the
other subjects and prints only the payouts whose id — Relay's order id or an intent id — matches a
sell, or cash sent to Solana, that it sees on an EVM chain, counting the rest.

Three facts are read differently over gRPC. A memo arrives as raw instruction data rather than as a
parsed string, so the order id is decoded out of the bytes. Balances are protobuf fields rather than
JSON. And `message.account_keys` holds only the accounts a transaction carries itself — whatever it
loaded from an address lookup table follows in `meta.loaded_writable_addresses` and
`meta.loaded_readonly_addresses`, while `meta.pre_balances` is indexed over the three together.
Reading lamports against the short list credits a payout to whichever account sits at that index,
which silently misattributes exactly the native-SOL payouts described below.

Because the stream is every application's, the payouts in it are not all one shape. FOMO's own
settle in USDC, as an `spl-token` transfer, but a minority of the solver's payouts are native SOL:
a system transfer carrying the same order-id memo, with no token account in the transaction at all.
A handful settle in other tokens. A decoder reading only token balance changes drops the SOL ones silently, so
read lamport gains when no token moved: those payouts are somebody else's sell, and dropping them
uncounted makes the solver look quieter than it is.

A rotated solver address makes this stream go quiet rather than wrong, so a run reporting sells and
no payouts means an address, not the market. `maintenance/verify_registry.py` checks it, and
`00_listen_fomo.py` prints `sells with no payout seen` for the same reason.

### Hyperliquid

Run [`07_listen_hyperliquid_trades.py`](../scripts/07_listen_hyperliquid_trades.py) for the perps
and [`08_listen_hyperliquid_margin.py`](../scripts/08_listen_hyperliquid_margin.py) for the cash
moving in and out through Relay. HyperCore streams only from Hyperliquid's own WebSocket, so both
subscribe there, and both look each account up on the info node in `HYPERLIQUID_MAINNET_INFO`, the
one endpoint they read from `.env`. The rules they follow, and what they were measured to catch, are
in [`08-perps.md`](08-perps.md).

### Measuring your own endpoints

How well a transport is served is a property of the endpoint behind it as much as of the protocol.
[`maintenance/compare_listeners.py`](../scripts/maintenance/compare_listeners.py) subscribes to
the FOMO-keyed transports named, or all of them, at once on one event loop, keys every event by
transaction and log index on an EVM chain and by signature on Solana, and compares transports only
against others on their own chain over the range all of them covered. The payout pair stays out of it: grouping
is by chain, so the two Solana subjects would each be charged for rows the other was never
subscribed to. So do the two Hyperliquid transports, which have no second pipe to compare with. Per transport it reports what it saw, how often it was first, its median and
90th-percentile lag behind whichever saw a trade soonest, and how many trades another transport on
that chain caught and it did not. Run it against your own endpoints before committing to one.

## Joining the two legs

Each route writes one id on both chains — Relay its order id, the intent route its intent id — so
nothing else is needed. It sits somewhere different in each direction, and in each direction one
half is the user's transaction and the other is a solver's:

| Route | Direction | EVM chain | Solana |
|---|---|---|---|
| Relay | Buy | solver's fill — the last 32 bytes of the call to Relay's router | user's payment — bytes 16 to 48 of the Relay deposit instruction, after the discriminator and the amount |
| Relay | Sell | user's deposit — the last word of the depository log | solver's payout — an `spl-memo` carrying the id |
| Relay | Cash moving to Solana | user's deposit — the last word of the depository log | solver's payout — an `spl-memo` carrying the id |
| intent | Buy | relayer's fill — the id event in the same transaction | user's payment — the memo `{"intentId":"<id>"}` |
| intent | Sell, or cash moving to Solana | user's send — the id event in the same transaction | solver's payout — the bare id in a memo |

Read those last 32 bytes only when the transaction's `to` is Relay's router. Executor `Transfer`s
also appear inside `handleOps` bundles, where the end of the calldata is unrelated data.

A sell's payout is reachable only by going to the solver. It is a plain `spl-token` transfer of
USDC into the seller's token account, so `getSignaturesForAddress` on the seller's wallet does not
list it either — an SPL transfer names the token account, and `getTokenAccountsByOwner` is what
turns a wallet into one. The solvers' addresses are in
[`registry.json`](../scripts/maintenance/registry.json) under `solana.settlement` and
`solana.intent`. Relay's solvers rotate the way the EVM chains' bundlers do, and Relay publishes
the current set per chain at `api.relay.link/chains`; `verify_registry.py` fails when that set and the
one the listeners read differ, so a new solver surfaces as a failed check rather than as a quiet
afternoon of sells that never settled.
The second memo a payout carries is a nonce whose first characters spell the unix time, not an
application tag: there is nothing on this side to attribute with.

That makes the join local and free, in both directions and by either route: hold recent payments by
id and match each fill against them. [`00_listen_fomo.py`](../scripts/00_listen_fomo.py) does exactly that while
every chain is streaming, printing a filled buy together with the payment that bought it, and a
payout together with the sell it settles or the cash it moved.
[`09_trace_trade.py`](../scripts/09_trace_trade.py) does it after the fact in either direction and
by either route, taking a transaction hash, a Solana signature, an order id or an intent id and
printing both legs. Nothing indexes a memo, so it reads the solvers' own recent transactions: a
Relay payout under the solver's address, and for the intent route both the solver's address, which
its payouts list under, and its USDC token account, which the payments into it list under. For a wallet rather than
one trade, [`10_wallet.py`](../scripts/10_wallet.py) reads its past on one EVM chain, and
[`maintenance/active_wallets.py`](../scripts/maintenance/active_wallets.py) mines recorded runs
for the addresses that keep trading, joining each one's two chains by the same order id.

## Where this comes from

Read from the chains. Every subscription and decoding rule here is implemented by the scripts in
[`../scripts/`](../scripts/), run against Chainstack endpoints on Robinhood Chain, BNB Smart
Chain, Base, Ethereum, Monad, Elysium and Solana mainnet. On 2026-10-30
[`maintenance/probe_chain.py`](../scripts/maintenance/probe_chain.py) found the same contracts on
all five EVM chains, and found the delegation on 287, 239, 155 and 33 of 300 wallets recorded on
Robinhood Chain when read on BNB Smart Chain, Base, Ethereum and Monad. It also measured the
paymasters: on BNB Smart Chain 25 of 199 operations from wallets carrying the delegation named
`0x8888888888…`, on Base 64 of 126, on Ethereum 75 of 182, on Robinhood Chain 1 of 77. The
same day, Relay's `referrer` on deposits from such wallets on BNB Smart Chain and Base read `fomo`
for all 8 with no paymaster and fun.xyz or tria for all 8 sponsored by `0x8888888888…`. Both
transports agreed on every trade on Robinhood Chain, BNB Smart Chain, Base and Ethereum over
four- and five-minute windows on 2026-10-30. In a ten-minute recording of every chain that day,
all 12 buys on EVM chains delivered to wallets carrying the delegation were FOMO's: 11 joined a
payment FOMO's co-signer signed on Solana, and one ran inside the wallet's own unsponsored
operation. Addresses, topics
and event shapes are [`registry.json`](../scripts/maintenance/registry.json), re-verified
2026-10-30; the transport comparison was last run 2026-10-30. The second Relay pair was identified
on 2026-10-30 by matching 21 Robinhood Chain fills to Solana deposits carrying the same order id:
every one was a call to the new router ending in that id, delivered out of the new executor. The
transaction version was read the same day off `getTransaction`, which refused every sampled swap
at a cap of 0 and returned it at 1. On 2026-12-15 a `blockSubscribe` on the co-signer capped at 0
received 392 notifications in 25 seconds, 384 of them `block: null` with
`{"UnsupportedTransactionVersion": 1}`. The tenancy shares count three
separate populations, sampled over the operations contract's own traffic, addresses receiving
executor fills, and depository deposits; the first was re-measured on 2026-09-08 over 600 blocks,
where 246 of 247 operations came from wallets carrying FOMO's delegation. The sell payout was
confirmed on 2026-09-08: over Robinhood blocks 57767865–57782865 one solver settled 166 of the
deposits in that window, and all 120 memo-carrying deliveries into a sample of 15 sellers' token
accounts came from the same address, the solver of the time.

On 2026-12-30 every listener was held against an independent read of the same blocks, slots or
ledgers, made with RPC and API calls outside these scripts. The payout recipients were settled the
same day on 746 payouts by Relay's current solver: on the 61 token payouts whose transaction also
names the recipient's wallet, by creating its token account, the last transfer led to that wallet
every time. The third kind of tenant was read off BNB Smart Chain's operations contract that day: 95
of the 97 operations through a route came from wallets the listeners had recorded before, and none of
the 41 swaps outside both did.

The Solana instruction layouts — the deposit's discriminator, amount and order-id offsets, and the
two memos beside a payout — were re-read from mainnet transactions on 2026-09-09.

The two payout transports were measured against each other on 2026-09-09, over 150 seconds and
Solana slots 445622460–445622934: both decoded the same 1,143 payouts, agreeing on kind, recipient,
amount and order id for every one, with gRPC ahead by a median of 0.33 s. 159 of those payouts were
native SOL rather than a token.

Arc was added on 2026-12-15. Over two hours its operations contract carried 9 operations, all 7 from
wallets carrying FOMO's delegation submitted by the `0x4337…` fleet with no paymaster. That a USDC
transfer through the token on Arc is also logged from `0xffff…fffe` at eighteen decimals was read
off the receipts of FOMO deposits that day. Over twelve hours, Relay's executor sent USDC 209 times:
126 through the token and 83 as plain native sends, logged from `0xffff…fffe` alone. None of the 209
reached a wallet carrying FOMO's delegation. Both EVM transports were run alone on Arc and checked
against `eth_getLogs` over the same blocks.

Ink and X Layer were added on 2026-12-30, off FOMO's help page, which lists both. Both EVM
transports were run on each and checked against `eth_getLogs` over the same blocks. In a 150-second
recording of the two chains and Solana that day, over gRPC, 5 crossing buys joined their payment on
Solana and 7 sells their payout. The two gRPC listeners were checked the same day against
`getSignaturesForAddress` on the co-signer and on the solvers, over the slots each had recorded, with
`getTransaction` telling a payout from a solver's other transactions: 104 trades and 45 payouts, none
missed and none extra.

The intent route and Elysium were added on 2026-11-09, Elysium's launch day. A ten-minute recording
of Robinhood Chain, BNB Smart Chain, Elysium and Solana that day held 710 FOMO payments on Solana
through the intent route and 239 through Relay; on the three EVM chains, 631 buys and 262 sells
through the intent route and 51 buys and 52 sells through Relay. 891 intent ids joined a Solana leg
to an EVM leg in the same run. Both EVM transports then agreed on every trade on Robinhood Chain,
BNB Smart Chain and Elysium over 120 seconds, 155 trades with none missed and no classification
disagreement. The intent route's memo program was read off the intent solver's own transactions
the same day, and the relayers and their two call shapes off the sender and selector of every
fill over 20 to 40 minutes on the same three chains. On Elysium [`maintenance/probe_chain.py`](../scripts/maintenance/probe_chain.py) found every
contract present, 171 of 172 senders through version 0.8 carrying the delegation, every one of
their operations submitted by the `0x4337…` fleet and none naming a paymaster. All 135 `OUT` rows in
the ten-minute recording were read back the same day: 84 single transfers, 30 withdrawals that
created the recipient's USDC account and paid 0.20 USDC to `R4rNJHaf…`, and 21 payments to
`4YdxBVxy…` whose memo time preceded the block by 2 to 20 seconds. Of the last 40 transactions
naming `R4rNJHaf…`, 34 were not co-signed by FOMO, and `4YdxBVxy…`'s own transactions were sweeps of
5,000 and 6,000 USDC to `41zCUJsK…`, their fee paid by `7N3vzw6W…`.

From FOMO's app and Relay's API. That Relay tags FOMO's requests with `referrer: fomo`, read from
`api.relay.link` on 2026-08-31. Nothing in this document decodes from it.
