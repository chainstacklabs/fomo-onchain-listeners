<img width="1200" alt="Labs" src="https://user-images.githubusercontent.com/99700157/213291931-5a822628-5b8a-4768-980d-65f324985d32.png">

<p>
 <h3 align="center">Chainstack is the leading suite of services connecting developers with Web3 infrastructure</h3>
</p>

<p align="center">
  • <a target="_blank" href="https://chainstack.com/?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners">Homepage</a> •
  <a target="_blank" href="https://chainstack.com/protocols/?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners">Supported protocols</a> •
  <a target="_blank" href="https://chainstack.com/blog/?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners">Chainstack blog</a> •
  <a target="_blank" href="https://docs.chainstack.com/reference/blockchain-apis?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners">Blockchain API reference</a> • <br> 
  • <a target="_blank" href="https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners">Start for free</a> •
</p>

# FOMO onchain

> **Experimental.** A reference implementation, not for production use.

FOMO is a cross-chain social trading app. It trades on Solana, on the EVM chains Robinhood Chain,
BNB Smart Chain, Base, Ethereum, Monad, Elysium, Arc, Ink and X Layer, and in perpetual futures on
Hyperliquid. This
repository maps how it works onchain and ships listeners that print FOMO's trades as they happen,
counting whatever they could not read rather than dropping it. The reference is in
[`docs/`](docs/README.md).

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and endpoints for the chains you listen to.

```bash
uv sync
cp .env.example .env    # then fill in the endpoints: WSS and HTTPS per chain, HYPERLIQUID_MAINNET_INFO
uv run scripts/00_listen_fomo.py 60
```

Every chain is on by default; a missing endpoint stops the run and names the variable. Turn a chain
off by name, or follow one person by their addresses. A `0x` address filters every EVM chain and
Hyperliquid, a base58 one filters Solana; pass only one and the other side still prints everyone:

```bash
uv run scripts/00_listen_fomo.py 60 eth-off monad-off
uv run scripts/00_listen_fomo.py 300 <0x address> <base58 address>
```

## How FOMO works onchain

| Layer | What it is | Who runs it |
|---|---|---|
| Wallets | [ERC-4337](https://eips.ethereum.org/EIPS/eip-4337) accounts with an [EIP-7702](https://eips.ethereum.org/EIPS/eip-7702) delegation, one address on every EVM chain; plain keypairs on Solana | public standards |
| Crossing | [Relay](https://docs.relay.link/references/protocol/overview), which takes payment on one chain and delivers on another, and a second route called here the intent route | Relay; the intent route's operator |
| Routing | Relay's router and executor, the intent route's router, Solana aggregators | Relay, solvers, aggregators |
| Venues | Uniswap, PancakeSwap and Aerodrome pools on the EVM chains; Raydium, Meteora, Orca and PumpSwap on Solana | third parties |
| Perps | Hyperliquid's exchange, with FOMO's builder code on every order | Hyperliquid |
| Product | token list, prices, routes, fees, social graph | FOMO |

The chain records amounts, tokens, wallets and venues; FOMO's servers hold prices, rankings and
intent. What that means for a listener:

- **Cash lives on Solana** as USDC, so most trades cross to an EVM chain. A crossing trade is two
  transactions sharing one id, Relay's order id or the intent id, which joins them without FOMO.
  See [`docs/05-crossing.md`](docs/05-crossing.md).
- **A buy's payment never names the token.** The token first appears when the solver delivers it.
- **A sell's payout is a plain USDC transfer** from a solver, with nothing saying FOMO. It counts
  as FOMO's only when its id matches a sell already seen.
- **Other apps share FOMO's delegation** on most of these chains. FOMO's operations name
  no paymaster; most of theirs do. See [`docs/04-listening.md`](docs/04-listening.md).
- **On Hyperliquid, approving FOMO's builder marks the account.** No stream names the app behind an
  order, so the perps listener hears every market and looks each new account up once. See
  [`docs/08-perps.md`](docs/08-perps.md).

## Listeners

`00_listen_fomo.py` runs one transport per subject, joins the two halves of a crossing trade, and
prints one feed. Every transport also runs on its own.

| Script | Chain | What it prints | Transport |
|---|---|---|---|
| [`00_listen_fomo.py`](scripts/00_listen_fomo.py) | all | everything below, crossing trades joined | any of the below |
| [`01_listen_evm_logs.py`](scripts/01_listen_evm_logs.py) | one EVM chain | `BUY` token delivered, `SELL` token swapped into a route, `PAY` cash into a route | `eth_subscribe` logs |
| [`02_listen_evm_blocks.py`](scripts/02_listen_evm_blocks.py) | one EVM chain | the same, a block at a time | `newHeads` + `eth_getLogs` |
| [`03_listen_solana_grpc.py`](scripts/03_listen_solana_grpc.py) | Solana | `SWAP` on Solana, `PAY` cash for a buy elsewhere, `IN`/`OUT` transfers | Yellowstone gRPC |
| [`04_listen_solana_blocks.py`](scripts/04_listen_solana_blocks.py) | Solana | the same | `blockSubscribe` |
| [`05_listen_relay_payouts_blocks.py`](scripts/05_listen_relay_payouts_blocks.py) | Solana | `FILL` a solver paying out on Solana: a sell, or cash moving back | `blockSubscribe` |
| [`06_listen_relay_payouts_grpc.py`](scripts/06_listen_relay_payouts_grpc.py) | Solana | the same, one commitment earlier | Yellowstone gRPC |
| [`07_listen_hyperliquid_trades.py`](scripts/07_listen_hyperliquid_trades.py) | Hyperliquid | `PERP` a perps fill by a FOMO account, maker or taker | `trades` on every market, lookups on your node |
| [`08_listen_hyperliquid_margin.py`](scripts/08_listen_hyperliquid_margin.py) | Hyperliquid | `IN`/`OUT` margin moved through Relay | ledger subscriptions on four Relay accounts |

EVM listeners take the chain first: `rh`, `bsc`, `base`, `eth`, `monad`, `elysium`, `arc`, `ink` or `xlayer`.

```bash
uv run scripts/01_listen_evm_logs.py bsc 60
```

A transaction a listener received but could not classify prints as `OTHER` rather than being
dropped. Every kind is defined once in [`scripts/shared/feed.py`](scripts/shared/feed.py).

### Choosing transports in `00`

`00` has one slot per subject. Each slot has a default, so a command names only what it changes.

| Subject | Choices, default first | Trade-off |
|---|---|---|
| Each EVM chain | `bsc-logs`, `bsc-blocks`, `bsc-off` (same for every chain) | the same trades; blocks groups them per block at a few more requests |
| Solana | `sol-blocks`, `sol-grpc`, `sol-off` | blocks is `confirmed` on a standard WSS; gRPC is `processed` and needs Geyser |
| Payouts | `payouts-blocks`, `payouts-grpc`, `payouts-off` | the far leg of a sell; off, a sell ends where it left its chain |
| Perps | `perps-ws`, `perps-off` | Hyperliquid's public WebSocket, one lookup per new account |
| Margin | `margin-ws`, `margin-off` | four ledger subscriptions on the same WebSocket |

```bash
uv run scripts/00_listen_fomo.py 60 sol-grpc payouts-grpc          # Geyser where it helps
uv run scripts/00_listen_fomo.py 60 bsc-blocks base-blocks         # a block's events together
uv run scripts/00_listen_fomo.py 60 perps-off margin-off           # no Hyperliquid
uv run scripts/00_listen_fomo.py 60 rh-off bsc-off base-off eth-off monad-off elysium-off arc-off ink-off xlayer-off perps-off margin-off  # Solana alone
```

Which pipe is better depends on your endpoint. `compare_listeners.py` runs them side by side and
reports coverage and lag per chain. It leaves out Hyperliquid, which has one pipe, and the payouts,
whose rows a per-chain comparison would charge to the wrong Solana subject:

```bash
uv run scripts/maintenance/compare_listeners.py 120 bsc-logs bsc-blocks
```

## Tools

| Script | What it does |
|---|---|
| [`09_trace_trade.py`](scripts/09_trace_trade.py) | explains one trade on an EVM chain |
| [`10_wallet.py`](scripts/10_wallet.py) | explains one wallet |
| [`11_split_bundle.py`](scripts/11_split_bundle.py) | splits one bundle into its users' operations |
| [`maintenance/verify_registry.py`](scripts/maintenance/verify_registry.py) | re-checks [`registry.json`](scripts/maintenance/registry.json), the addresses and topics, on every chain with an endpoint |
| [`maintenance/probe_chain.py`](scripts/maintenance/probe_chain.py) | tests whether FOMO runs on a new EVM chain the way the listeners expect |
| [`maintenance/volume.py`](scripts/maintenance/volume.py) | totals FOMO's volume per chain from recorded runs |
| [`maintenance/relay_share.py`](scripts/maintenance/relay_share.py) | measures FOMO's share of Relay's deposit volume |
| [`maintenance/builder_fills.py`](scripts/maintenance/builder_fills.py) | totals FOMO's perps for a day from Hyperliquid's builder file, and checks a recording against it |

## Endpoints

[Chainstack](https://chainstack.com/?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners)
serves every chain here: [Robinhood Chain](https://docs.chainstack.com/reference/robinhood-getting-started?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners),
BNB Smart Chain, Base, Ethereum, Monad, Elysium, Arc, Ink, X Layer and Solana, which also offers the
[Yellowstone gRPC Geyser plugin](https://docs.chainstack.com/docs/yellowstone-grpc-geyser-plugin?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners).

A [Hyperliquid](https://docs.chainstack.com/docs/hyperliquid-node-configuration?utm_source=github&utm_medium=referral&utm_campaign=fomo-onchain-listeners)
node answers the perps and margin listeners' account lookups, thousands an hour, where the public
API allows about sixty a minute. The streams themselves, and account history, come from
Hyperliquid's public WebSocket and API.

Robinhood Chain's sequencer broadcasts transactions before they land in a block. For that edge, see
[chainstacklabs/robinhood-chain-sequencer-feed](https://github.com/chainstacklabs/robinhood-chain-sequencer-feed).
