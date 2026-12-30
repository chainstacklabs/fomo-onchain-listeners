# Address book

Every address the listeners and the docs rely on, per chain and per layer. The machine-readable
copy is [`../scripts/maintenance/registry.json`](../scripts/maintenance/registry.json), and
[`maintenance/verify_registry.py`](../scripts/maintenance/verify_registry.py) re-reads it against
the live chains whose endpoints are set: Robinhood Chain in depth, every other EVM chain for the
contracts and cash below, and Solana. A chain without its endpoint is skipped and named. Relay's
own chain has a separate RPC and is not covered.

To look one up by eye: [robin.etherscan.io](https://robin.etherscan.io) for Robinhood Chain,
[bscscan.com](https://bscscan.com), [basescan.org](https://basescan.org),
[etherscan.io](https://etherscan.io), and [solscan.io](https://solscan.io) for Solana.

Addresses go stale. Run the verifier before trusting anything here, and use
[`maintenance/event_inventory.py`](../scripts/maintenance/event_inventory.py) to find what
replaced a piece that has gone quiet.

## Every EVM chain — account layer and Relay

These sit at the same address on Robinhood Chain, BNB Smart Chain, Base, Ethereum, Monad, Elysium,
Arc, Ink and X Layer, so one table serves them all.

| Address | What |
|---|---|
| `0x4337084D9E255Ff0702461CF8895CE9E3b5Ff108` | the operations contract — ERC-4337 v0.8 EntryPoint, the only version FOMO uses |
| `0xe6cae83bde06e4c305530e199d7217f42808555b` | `Simple7702Account`, the reference implementation wallets delegate to |
| `0xef0100e6cae83bde06e4c305530e199d7217f42808555b` | not an address — the wallet code every FOMO account carries, and on most of these chains other applications' accounts too |
| `0x4cD00E387622C35bDDB9b4c962C136462338BC31` | Relay depository — deposits land here |
| `0x5567954cD026CEbFE486062cb75848e0f1c12E58` | Relay router — a solver's fill calls it, and its calldata ends with the order id |
| `0x0729E2a4716d9f7dD17858d5d504426D228697f7` | Relay executor — moves the tokens; fills originate here |
| `0xCcC88a9d1B4ED6b0EABA998850414b24f1c315bE` | Relay router before October 2026 — still live for other Relay traffic |
| `0xb92fe925DC43a0ECdE6c8b1a2709c170Ec4fFf4f` | Relay executor before October 2026 — still live for other solver calls |
| `0xf70da97812cb96acdf810712aa562db8dfa3dbef` | Relay solver treasury — fronts fill capital, receives sweeps |

Bundlers are vanity-prefixed `0x4337…` addresses and rotate; treat them as unlistable. The same
fleet submits other applications' operations too, so a bundler says nothing about whose
operation it is.

An operation sponsored by a paymaster is not FOMO's, whatever its sender's code. The one most
seen on the chains other applications share, `0x8888888888…`, sponsors fun.xyz and tria
deposits; [`04-listening.md`](04-listening.md) has the rule.

## The intent route

FOMO's second route across chains, described in [`05-crossing.md`](05-crossing.md). The contract
and the relayers are at one address on every chain the route is deployed on: BNB Smart Chain,
Robinhood Chain, Base, Elysium and Ink. Ethereum, Monad, Arc and X Layer do not have the contract.

| Address | What |
|---|---|
| `0xa834e70303322d86e5dae95ee47e9c6a073d9812` | the intent contract — an ERC-1967 proxy, a different implementation on each chain. Emits the intent id beside every trade |
| `0x9a3811b1afeadf2800b499eb234a7ab8f366dfbf` | a relayer — an EOA that sends fills |
| `0xe950337f36e45c316c53c69a5f285487b54f0bad` | another relayer — an EOA. More have joined: eight sent the 58 fills on Ink in one hour of 2026-12-30, so match the contract, never the relayer |
| `0xc39f7e7ea5f6b65a384e76cc6225f9b5a872fbc5` | the router on Elysium |
| `0x0005ea38eb0a69d1253508ebdbdb9ea8cb26b5ef` | the router on Robinhood Chain, Base and Ink |
| `0x0005ea70fa6dbd2efd17697d2351301adb6318b2` | the router on BNB Smart Chain |
| `0x9fc4e320a181e88644a302d11f1f158ef0699e37` | paid in the native asset beside most fills; a 171-byte contract on every chain but Elysium, where it has no code |
| `0x0d231a9a7bca60a33783fb8459cede96440e0a7d` | the EOA that created the intent contract on each chain |

The implementation behind the proxy on each chain is in
[`registry.json`](../scripts/maintenance/registry.json) under `intentLayer.intentRoute`.

## Every EVM chain — what differs

| Chain | Chain id | Native asset | Cash a sell is paid in |
|---|---|---|---|
| Robinhood Chain | 4663 | ETH | USDG `0x5fc5360D0400a0Fd4f2af552ADD042D716F1d168`, 6 decimals |
| BNB Smart Chain | 56 | BNB | USDT `0x55d398326f99059fF775485246999027B3197955` and USDC `0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d`, both 18 decimals |
| Base | 8453 | ETH | USDC `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, 6 decimals |
| Ethereum | 1 | ETH | USDC `0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48` and USDT `0xdAC17F958D2ee523a2206206994597C13D831ec7`, 6 decimals |
| Monad | 143 | MON | USDC `0x754704Bc059F8C67012fEd69BC8A327a5aafb603` and USDT0 `0xe7cd86e13AC4309349F30B3435a9d337750fC82D`, 6 decimals |
| Elysium | 99901 | HYPE | USDC `0xb47c4c8f73f009cc0c0d3f92b388d13e293f0b65`, 6 decimals |
| Arc | 5042 | USDC, 18 decimals | USDC `0x3600000000000000000000000000000000000000`, 6 decimals — the same balance as the native asset |
| Ink | 57073 | ETH | USDC `0x2d270e6886d130d724215a266106e6832161eaed`, 6 decimals |
| X Layer | 196 | OKB | USDC `0xb6ceceab302e2e4948951ee7843fc24e92933061`, 6 decimals |

The same symbol carries eighteen decimals on BNB Smart Chain and six everywhere else. Read
`decimals()` per address, never per symbol.

## Robinhood Chain — the rest of Relay

| Address | What |
|---|---|
| `0x63C1d3E9C646184529C5694630a01C00dF171b56` | depository allocator |
| `0xF61A305199fa1135d76FFaB3752D42F55cBd775A` | depository owner |
| `0x0000000071727De22E5E9d8BAf0edAc6f37da032` | EntryPoint version 0.7 — deployed, not FOMO |
| `0x5FF137D4b0FDCD49DcA30c7CF57E578a026d2789` | EntryPoint version 0.6 — deployed, not FOMO |

Solver addresses are many and rotating, like bundlers.

## Robinhood Chain — routing, venues, assets

| Address | What |
|---|---|
| `0x39b38686a19836ac10162c490e4558e120cbbe5f` | 0x Settler — runs the route in about a third of bundles, emits only anonymous logs |
| `0x8366a39CC670B4001A1121B8F6A443A643e40951` | Uniswap V4 PoolManager — one contract, every V4 pool |
| `0x1f7d7550B1b028f7571E69A784071F0205FD2EfA` | Uniswap V3 factory — also the chain's busiest launch venue |
| `0xEce6eCd61177336ea6Fb9b17937AC439D85EE20B` | Pancake V3 fork factory |
| `0x8F10B468b06c6FD214B65F87778827F7D113f996` | a non-AMM venue, its own event shape |
| `0x6131B5fae19EA4f9D964eAc0408E4408b66337b5` | a non-AMM venue, its own event shapes |
| `0x5fc5360D0400a0Fd4f2af552ADD042D716F1d168` | USDG — the quote asset, six decimals |
| `0x0bd7d308f8e1639fab988df18a8011f41eacad73` | WETH |

USDG has six decimals while nearly everything traded against it has eighteen, so every pool on the
chain carries a decimals mismatch across the pair. Read `decimals()` per address.

## Solana

| Address | What |
|---|---|
| `AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51` | FOMO's co-signer — signs and pays for every transaction FOMO sends. The marker on this chain |
| `4KdsvcEJ2JakGhbZtMFyFZdWbt9unisT5LeCm8FmSJY3` | Relay's payout solver — pays a sell's proceeds out as USDC, from whichever EVM chain the sell ran on. Not FOMO's, and shared with every other application Relay settles here |
| `F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe` | Relay's payout solver until 2026-12-17. A few payouts a day since |
| `DNLbQ4t95LLPevvLdcFzN8RHNN83ntQJLt26E8VTnE7p` | a third solver Relay lists here. No transaction at all by 2026-12-30 |
| `oMcssxWxgooErb8bsRA4QN34VHhvfeEbdDjrwF6WH45` | the intent route's solver — receives a buy's USDC and pays a sell's USDC out, the intent id in a memo beside each |
| `Memo4c2pN8afCj432Lb7RMVKi9PbQnnW7ewFFaV3oAH` | the memo program the intent route writes its ids through — not one of the SPL memo programs |
| `R4rNJHaffSUotNmqSKNEfDcJE8A7zJUkaoM5Jkd7cYX` | paid exactly 0.20 USDC beside a withdrawal that creates the recipient's USDC account. Also paid by transfers FOMO does not co-sign |
| `4YdxBVxy5k5kWuBqhFFjR32PBNs1whkL6PQwitR2Va3Y` | collects USDC payments carrying a 12-byte, time-stamped memo and sweeps them to `41zCUJsKk6cMB94DDtm99qWmyMZfp4GkAhhuz4xTwePu`. Not a trade by either route |
| `99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2` | Relay's deposit program |
| `7uTT8Xi5RWXzy7h9XL244GRgEycDYDhLjr3ZyNdXi8pZ` | Relay vault authority |
| `Dodg2HifwU8rmaVVyMyUZDGTRbqAJTyVYxXPwcbNpBKc` | Relay program config account |
| `DF1ow4tspfHX9JwWJsAb9epbkA8hmpSEAtxXy1V27QBH` | DFlow — an aggregator routing trades that stay on Solana |
| `JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4` | Jupiter — the same |
| `proVF4pMXVaYqmy4NjniPh4pqKNfMmsihgd4wdkCX3u` | a third router, unnamed, its IDL published onchain |
| `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | USDC — the cash balance |

## Hyperliquid

An account on Hyperliquid has the user's EVM wallet address. [`08-perps.md`](08-perps.md) explains
each entry.

| Address | What |
|---|---|
| `0x2a2b6b093a9813fbd8cddae800c3d17d46460d17` | FOMO's builder — every FOMO order names it and pays it a fee. An account that has approved it is a FOMO account. The marker on this chain |
| `0xa795fc881ce2df819bb2e50b1e915aa8e5b862ef` | FOMO's referrer, owner of the referral code `TRYFOMO` |
| `0xf70da97812cb96acdf810712aa562db8dfa3dbef` | Relay's solver — sends each deposit to the user's account. The same address as its treasury on the EVM chains, and shared with every application Relay settles |
| `0xbbb119cbf0fee22994fb481eff31ec2977ebac0e` | a second solver Relay lists here. Sent deposits until 2026-08-04, nothing since |
| `0xc1a6e71c0f69ad498aa4029bdf9f8cdba79f9678` | a third. Moved cash twice, in April 2026 |
| `0x66cf0aace1b4e562593bec10ec7868fba9932224` | Relay's collector — receives each withdrawal and passes it on to the solver in batches. Shared the same way |
| `0x2000000000000000000000000000000000000000` | USDC's bridge to HyperEVM, where the builder's claimed fees go |

## Relay Chain

Chain id 537713, RPC `https://rpc.chain.relay.link` and `wss://rpc.chain.relay.link/`, explorer
`explorer.chain.relay.link`.

| Address | What |
|---|---|
| `0xd180Dc3b8Cb71b185c563B6e4857592cA93dACAf` | oracle — batches fill attestations |
| `0xDDD361727C22A01EB137880678A20b0BEaE69318` | hub — the ledger, one token id per asset and origin chain |
| `0x613D3c588F6B8f89302b463F8F19f7241B2857E2` | allocator — authorizes withdrawals |

## Offchain

| Host | Role |
|---|---|
| `prod-api.fomo.family` | quotes, token catalog, tradability, social graph, fees |
| `bundler.prod-edge.fomo.family` | FOMO's 4337 bundler |
| `api.relay.link`, `ws.relay.link` | Relay's own API, where the two legs of a trade are tied together |
| `auth.privy.io` | key custody: one EVM key, the same address on every EVM chain, and one Solana key |
| `mainnet.hudson.jito.wtf` | where Solana transactions are submitted |
| `api.hyperliquid.xyz` | Hyperliquid's own API: the only HyperCore streams, and every account's fills and ledger |
| `stats-data.hyperliquid.xyz` | Hyperliquid's daily file of every fill that paid a builder |

> [!NOTE]
> Relay's API needs a key: `/requests/v2`, which answered without one, was sunset on 2026-11-24
> and returns 404, and its successor `/requests/v3` requires an `x-api-key` header
> ([migration guide](https://docs.relay.link/references/api/api_guides/migrating-to-requests-v3)). Relay's own UI for these transactions is at
> [relay.link/transactions](https://relay.link/transactions).

## Where this comes from

Read from the chains. Every address here outside Relay Chain was re-verified on 2026-12-03 by
[`maintenance/verify_registry.py`](../scripts/maintenance/verify_registry.py) against Robinhood
Chain, BNB Smart Chain, Base, Ethereum, Monad, Elysium and Solana mainnet — code present where code
is expected, EOAs still EOAs, every recorded event still firing at its address on Robinhood Chain,
every recorded topic still the keccak of the signature beside it where a signature is recorded,
and every cash token at the symbol and decimals above. Elysium's cash was read off 303 deposits
made by wallets carrying FOMO's delegation over about 20 minutes on 2026-11-09, all of them USDC.
Arc's was read off 25 such deposits over six hours on 2026-12-15, all of them the USDC token, and
its contracts and cash were checked by the same script that day. Ink's and X Layer's were read off 6
and 78 such deposits on 2026-12-30, all of them USDC, and checked by the same script.
The intent route's addresses — the contract's code and implementation on each chain, the relayers,
the routers named in fills, the creator in each creation transaction — were read the same day. The cash on each chain was read off the deposits made by wallets
carrying FOMO's delegation on 2026-10-30, and the paymaster `0x8888888888…` was tied to fun.xyz and
tria by the `referrer` on the Relay records of the deposits it sponsored. Hyperliquid's addresses
were read on 2026-12-09 off approvals, orders, referral records and ledgers, as
[`08-perps.md`](08-perps.md) sets out. `verify_registry.py` re-checks the builder, the referrer
and Relay's accounts whenever `HYPERLIQUID_MAINNET_INFO` is set, and on Solana and Hyperliquid alike
that the solvers the listeners read are the ones Relay lists at `api.relay.link/chains`, last read
2026-12-15; the bridge to HyperEVM is a
protocol address, read off the builder's ledger, and is not re-checked.

From FOMO's app. The offchain hosts — iOS v1.87.1, captured 2026-08-31. Relay's sunset date and
successor are the headers `api.relay.link` returned on 2026-11-01; `/requests/v2` answered 404
on 2026-12-03. Relay Chain's contracts
are named from Relay's documentation and read over `rpc.chain.relay.link`, which the verifier does
not reach.
