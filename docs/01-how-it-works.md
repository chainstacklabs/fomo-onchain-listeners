# How it works

FOMO's onchain footprint is assembled from public standards and other parties' contracts, spread
across chains that do two different jobs: Solana holds the cash, and the tokens live wherever they
were issued — on Solana itself, or on one of the EVM chains Robinhood Chain, BNB Smart Chain, Base,
Ethereum, Monad, Elysium, Arc, Ink and X Layer. Perpetual futures are a third job, and trade on Hyperliquid's own
exchange, from an account at the user's EVM address; [`08-perps.md`](08-perps.md) covers them.

## What FOMO runs on

The ERC-4337 account standard, two routes across chains — a settlement protocol called
[Relay](https://docs.relay.link/references/protocol/overview), and a second route called here the
intent route — and ordinary AMM pools. None of the account layer, Relay's contracts or the pools
was deployed by FOMO. The intent route's contract was deployed by one EOA that nothing in this
reference ties to FOMO or to anyone else; who operates it is out of scope. What FOMO owns is the app
and the servers behind it — which tokens appear, what price is quoted, which route is chosen, who
follows whom.

That division decides what is knowable. The chain records what moved. It does not record why, and
it never records what a user is about to do.

| What | Readable from a node |
|---|---|
| That a trade happened, and for how much | yes |
| Which pool it touched | yes |
| Which token a crossing buy will deliver | no — the payment carries an amount and an order id, nothing else |
| Which token a same-chain swap traded | yes — one swap, both sides named |
| The price the user was shown | no |
| Trending lists, the social graph, who follows whom | no |

## Solana holds the cash

The balance the app displays as `$` is USDC in the user's own Solana wallet, whichever chain they
funded from. Money arriving on any other chain is paid into one of the two routes there and lands
on Solana as cash; nothing rests elsewhere. A FOMO wallet on an EVM chain holds no cash between trades, because the
stablecoin there is a quote asset a trade passes through rather than a balance anyone keeps.

Tokens behave the opposite way. A token stays on the chain it was issued on, and buying one puts it
in the user's wallet on that chain, where it stays until sold.

So most trades cross: cash on one side, token on the other. That single fact explains the rest of
this document — why a buy takes two transactions, why a listener on one chain sees half a trade, and
why a buy is paid for on Solana while the token it bought is delivered on the EVM chain that issued
it. Solana is the hub and every EVM chain is a spoke: a crossing trade always has one leg on Solana.

## The stack

```
 ┌─ the app ──────────────────────────────────────────────────────────────┐
 │  FOMO's servers: the token list, the price, the route, the fees        │   offchain
 │  Privy holds the keys, one per chain                                   │
 └───────────────────────┬────────────────────────────────────────────────┘
                         │  one signature per action
        ┌────────────────┴─────────────────┐
        ▼ each EVM chain                   ▼ Solana
   account layer                      no account layer
   operations contract + wallet       a plain keypair
        │                                  │
        ▼                                  ▼
   ┌──────────── Relay, or the intent route ───────┐
   │  paid on one chain, delivered on the other    │   crossing between chains
   │  out of somebody else's inventory             │
   └────────────────────┬──────────────────────────┘
                        │
        ┌───────────────┴──────────────┐
        ▼ each EVM chain               ▼ Solana
   Relay's router + executor,    a solver, when a buy lands here
   or the intent contract        an aggregator, when it stays on Solana
        │                              │
        ▼                              ▼
   Uniswap, Pancake, Aerodrome     Raydium, Meteora, Orca, PumpSwap
```

## The wallet

On every EVM chain a FOMO wallet is the same ordinary address with a private key, carrying an
**EIP-7702** delegation: a pointer that lets a plain address borrow a contract's behavior without
becoming a contract. Asking a node for its code returns that pointer, and it is identical for every
FOMO wallet on every chain. The delegation is set by the wallet's first operation on a chain, so a
wallet that has only ever received a token there still reads as a plain address.

The borrowed contract is `Simple7702Account`, the unmodified eth-infinitism reference. Unmodified
matters: there are no session keys, no permission system, no owner. A signature from the wallet's
own key is the only thing that can authorize anything, so FOMO cannot trade a user's account.

Actions reach the chain as **ERC-4337** operations. Rather than sending a transaction, the user
signs a request and a *bundler* submits it and pays the network fee. The operation declares a zero
fee, names no paymaster, and the bundler absorbs the real cost, so FOMO wallets never hold the
chain's native asset.

The borrowed contract is a public reference deployed at one address on every chain, so the pointer
alone names FOMO only where FOMO is its only tenant. On Elysium it is, and on Robinhood Chain nearly
so. On BNB Smart Chain, Base, Ethereum, Monad and Ink, other applications delegate to the same
contract and run their operations through the same bundlers, but they pay through a **paymaster** — a
contract that sponsors the gas and is named in the log line of every operation it pays for. A FOMO
operation names none. The delegation plus the absence of a paymaster is the test on every EVM chain.
A few other wallets pass it, on Robinhood Chain, BNB Smart Chain, Base and X Layer, but their
operations touch neither Relay nor the intent route; [`04-listening.md`](04-listening.md) covers them.

Every one of those requests passes through a single contract, and that contract is what makes each
EVM chain readable. The standard calls it the EntryPoint; this reference calls it the **operations
contract**. A bundler hands it a batch of signed requests; it checks each signature, calls the
wallet that signed, and writes one log line per operation carrying that wallet's address and its
paymaster; one batch holds many operations, each closed by its own line. Nothing a FOMO wallet does
reaches the chain any other way, so a single subscription to that one contract is the entire feed
of what FOMO wallets sign on its chain. A token delivered to a wallet is not among them: a solver or
a relayer sends it, in a transaction of its own, and it is read from the `Transfer` logs of Relay's
executor or the intent route's contract.

The standard has been revised, and each revision is a separate contract at its own address, all of
them live at once. FOMO uses **version 0.8** and nothing else — the version that accepts the 7702
delegation its wallets carry. The older versions carry other applications' traffic, so a listener
pointed at the wrong address sees none of FOMO.

Two consequences for anyone reading these chains:

- **Bundlers are not an identifier.** There are dozens, all vanity-prefixed, and the set rotates.
  Off Robinhood Chain the same fleet submits other applications' operations too. An allowlist of
  them goes stale silently and admits the wrong applications. Use the wallet's delegation code and
  the operation's paymaster.
- **`getNonce()` never moves.** FOMO derives a fresh nonce namespace from a timestamp for every
  operation so that many can be in flight at once, leaving the standard nonce permanently at zero.
  It says nothing about whether an account has traded.

Solana needs none of this. The wallet is a plain keypair, and a co-signer supplies the signature
that pays the fee — so the user's Solana address can hold no lamports and still trade.

## Two routes across, and why buys look strange

FOMO crosses by two routes, and both carry its trades at the same time. Relay is a settlement
network rather than a bridge: nothing is locked or minted, and no asset
crosses anything. The user pays into Relay's depository on the chain their money is on, carrying a
32-byte **order id** and nothing else; a **solver** holding its own capital on the destination chain
sends the bought token out of its own pocket, in its own transaction — the **fill**; Relay reimburses
the solver afterwards on a chain of its own.

That is why a buy cannot be read in advance. The payment moves USDC into a vault and says nothing
about the destination, and the token first appears in the fill, in a transaction the user never
signed. It is also why the trade feels instant: nobody is waiting for a bridge.

The same contracts are deployed at the same addresses on every EVM chain FOMO uses — a depository
that holds deposits, a router that users and solvers call, and an executor that moves the tokens —
and as a single program on Solana.

The intent route does the same job with less onchain. On Solana the user sends USDC straight to the
route's solver with an **intent id** in a memo; on the EVM chain a relayer calls the route's own
contract, which swaps from its own inventory and delivers the token. A sell runs the other way: the
wallet sends the chain's native asset into that contract, and the solver pays USDC out on Solana
with the same id. The contract is at one address on BNB Smart Chain, Robinhood Chain, Base,
Elysium and Ink, and absent from Ethereum, Monad, Arc and X Layer. [`05-crossing.md`](05-crossing.md) is the full account
of both routes.

## Routing and venues

On an EVM chain, FOMO's server builds the route and returns a ready-to-sign transaction. A trade
taking Relay reaches the pools through **Relay**: the operation approves Relay's router, calls it,
and Relay's executor makes the inner calls that run the swap. A sell taking the intent route calls
that route's own router instead, which runs the swap and sends the proceeds into the route's
contract. The slippage limit is compiled into the
route as a minimum acceptable output, so the contract enforces it rather than the app.

The executor is not always the address that touches the pools. On Robinhood Chain, in about a third
of bundles the trade passes through 0x Protocol's **Settler**, which runs the multi-hop route and
hands the proceeds back to the executor. No FOMO wallet ever calls it, so it is invisible to
anything that measures by transaction sender, and it emits almost nothing — the few logs it does
emit are anonymous, carrying no topic at all.

The venues underneath are ordinary AMMs. On Robinhood Chain Uniswap V4 and V3 carry most of the
flow, with a Pancake V3 fork and Uniswap V2 taking the rest; BNB Smart Chain adds PancakeSwap's
own V3 and Infinity pools, and Base adds Aerodrome. Some venues are not AMMs at all but owned
contracts that emit their own event shapes; a trade can complete through them without producing a
`Swap` log anywhere, which breaks any classifier keyed on swap topics.

On Solana, FOMO's own transaction touches no pool when the trade crosses chains: routing is the
solver's business. When the trade stays on Solana, an aggregator routes it across the usual venues —
at least three of them carry FOMO flow, so nothing should be keyed on one router program.

## Solana and the EVM chains side by side

| What | Every EVM chain | Solana |
|---|---|---|
| Wallet | one address on all of them, plus borrowed contract code | plain keypair |
| How an action reaches the chain | signed request, submitted by a bundler | signed transaction, submitted through Jito |
| Who pays the network fee | the bundler, with no paymaster | FOMO's co-signer, except a payout, which a solver signs and pays for |
| What marks it as FOMO's | the delegation, and no paymaster on the operation | the co-signer |
| Route chosen inside the user's transaction? | yes, run by Relay's router and executor or the intent route's router | only when the trade stays on Solana |
| Holds the cash balance | no | yes |

## Watching it

The listeners are in [`../scripts/`](../scripts/): `00_listen_fomo.py` for every chain in one feed,
`01_listen_evm_logs.py` for every trade landing on one EVM chain, `04_listen_solana_blocks.py` for
everything FOMO does on Solana alone, and `09_trace_trade.py` to join the two legs of one
cross-chain trade.
[`04-listening.md`](04-listening.md) explains what each vantage point sees.

## Address book

Every address this document names, with the rest of them, is in
[`07-addresses.md`](07-addresses.md) — the account layer and Relay shared by every EVM chain, the
intent route, what differs per chain, Solana, Relay Chain and the offchain hosts. The machine-readable copy is
[`../scripts/maintenance/registry.json`](../scripts/maintenance/registry.json).

## What the chains provide

The chain, and nothing else. No contract of any chain's operator is called at any point in a buy or
a sell: the account layer is a public standard, the crossing and the routing are Relay's or the
intent route's, and the pools are third-party deployments. FOMO is a tenant on every chain, not a partner.

## Where this comes from

Read from the chains. Robinhood Chain, BNB Smart Chain, Base, Ethereum, Monad, Elysium and Solana
mainnet, over Chainstack nodes. The addresses, topics, event signatures and decimals are
[`registry.json`](../scripts/maintenance/registry.json), re-verified 2026-11-09 on every chain
above, Elysium included, by
[`maintenance/verify_registry.py`](../scripts/maintenance/verify_registry.py). That the same
contracts serve FOMO on the four chains beyond Robinhood Chain, that wallets recorded on Robinhood
Chain carry the same delegation there, and that other applications share it was measured on
2026-10-30 by [`maintenance/probe_chain.py`](../scripts/maintenance/probe_chain.py). The paymaster
test was checked the same day against Relay's `referrer` field: of 16 deposits from wallets carrying
the delegation on BNB Smart Chain and Base, the 8 with no paymaster were all FOMO's and the 8
sponsored by one were all another application's. The Settler's share of the route was measured on
2026-09-08 over blocks 57993000–57993400, where it was a party to the token transfers in 70 of 221
bundles. Elysium was probed the same way on 2026-11-09, its launch day: every contract present, 171
of 172 senders through version 0.8 carrying the delegation, all of their operations submitted by the
`0x4337…` fleet and none naming a paymaster. The intent route, its deployer and its creation dates
were read the same day; [`05-crossing.md`](05-crossing.md) lists what. Arc was probed on
2026-12-15: every contract present but the intent route's, 131 of 300 recorded FOMO wallets
carrying the delegation there, and all 7 operations from delegated wallets over two hours submitted
by the `0x4337…` fleet with no paymaster. Ink and X Layer were probed on 2026-12-30: every contract
present, but for the intent route's on X Layer, and the delegation on 31 of 300 recorded FOMO
wallets on Ink and 6 of 300 on X Layer. Over one hour, 51 of Ink's 57 operations from delegated
wallets and 154 of X Layer's 178 were submitted by the `0x4337…` fleet with no paymaster. The same
day a sample of 60 recorded FOMO wallets was read on every EVM chain Relay lists: apart from the
chains named here, none carried the delegation.

From FOMO's app. The offchain hosts, which price is quoted and which route the server chooses, and
that the server returns a ready-to-sign transaction — app traffic, iOS v1.87.1, captured
2026-08-31. Relay Chain's own contracts are named from Relay's documentation and read over
`rpc.chain.relay.link`, which
[`maintenance/verify_registry.py`](../scripts/maintenance/verify_registry.py) does not reach.
