"""What FOMO's perpetuals on Hyperliquid are made of, and the pure rules for reading them.

FOMO's perps trade on HyperCore, Hyperliquid's own exchange layer, which has no logs and no
accounts to subscribe to in the EVM sense. What marks a FOMO order is its builder code: every
order the app places names FOMO's builder address and a fee, and an account can only be charged
that fee once it has approved the builder. So the marker is per account, the way an EIP-7702
delegation is on an EVM chain, and it is read with one `approvedBuilders` lookup.

Two subjects read this layer. `07` hears every trade on every market and keeps the sides placed
by accounts that approved FOMO's builder; `08` hears the two accounts Relay moves cash in and out
through and keeps the transfers to and from those same accounts. Both make their subscriptions
from here, and neither fetches anything through this file.

Hyperliquid's own WebSocket is the only source of the trades and ledger streams: an info node
serves lookups but no HyperCore stream. Its public info API is the only source of an account's
fills and ledger. Both are fixed public URLs with no key, so they are constants here rather than
variables in `.env`; the lookups a listener makes per account go to the node named by
`HYPERLIQUID_MAINNET_INFO` instead, because the public API allows about sixty of them a minute
and a busy hour needs thousands.

`maintenance/registry.json` is the verified record of these values and
`maintenance/verify_registry.py` checks it against the live chain.

Reference: docs/08-perps.md.
"""

import json

WEBSOCKET = "wss://api.hyperliquid.xyz/ws"
PUBLIC_INFO = "https://api.hyperliquid.xyz/info"
# The one place an order's own fields, the builder and its fee among them, are served.
EXPLORER = "https://rpc.hyperliquid.xyz/explorer"
# A message on the WebSocket can be large: a ledger snapshot, or a burst of trades.
FRAME = 8 * 1024 * 1024
# One file per builder per UTC day, every fill that paid the builder a fee, published a day or
# more after the day closes. The address in the path has to be lower case.
BUILDER_FILLS = "https://stats-data.hyperliquid.xyz/Mainnet/builder_fills"

# FOMO's builder. Every order the app places carries it, with a fee set per account: 50 tenths
# of a basis point, 0.05% of the notional, for nearly every account, and less for its largest
# traders. A user approves a cap of 100, 0.1%, once.
FOMO_BUILDER = "0x2a2b6b093a9813fbd8cddae800c3d17d46460d17"
FEE_TENTHS_BP = 50
APPROVAL_CAP = 100
# FOMO's Hyperliquid referral code and the account behind it. Every account seen approving the
# builder was also referred under this code.
REFERRAL_CODE = "TRYFOMO"
REFERRER = "0xa795fc881ce2df819bb2e50b1e915aa8e5b862ef"

# Relay on Hyperliquid. Its solver, the same address as its treasury on the EVM chains, sends a
# deposit to the user; a withdrawal is the user's send to the collector, which passes the cash
# on to the solver in batches. Both serve every application Relay settles, not FOMO's alone.
RELAY_SOLVER = "0xf70da97812cb96acdf810712aa562db8dfa3dbef"
# Relay names two more solvers here. Neither has sent anything since 2026-08-04, but a deposit
# from a solver nobody follows would read as a quiet day, so `08` follows them too, and
# maintenance/verify_registry.py fails when Relay's list moves.
RELAY_SOLVERS = (
    RELAY_SOLVER,
    "0xbbb119cbf0fee22994fb481eff31ec2977ebac0e",
    "0xc1a6e71c0f69ad498aa4029bdf9f8cdba79f9678",
)
RELAY_COLLECTOR = "0x66cf0aace1b4e562593bec10ec7868fba9932224"

# A TWAP order is filled in slices the protocol places itself, so a slice carries no
# transaction of its own, and a fill a slice crossed into carries a hash of all zeros. The
# hash is the crossing order's, so it marks the side that crossed, not the order resting on
# the book. FOMO places no TWAP orders.
NO_TRANSACTION = "0x" + "0" * 64

# Hyperliquid closes a socket that has said nothing for sixty seconds, and a stream that has
# stopped delivering looks, from inside, exactly like a quiet market. A ping every `PING`
# seconds keeps it open and gets a pong back; nothing at all for `SILENCE` seconds means the
# stream is gone.
PING = 20
SILENCE = 45


PING_FRAME = json.dumps({"method": "ping"})
# The market list: the tokens, which name each venue's collateral, then the venues, then each
# venue's markets, the main venue first.
SPOT_META = {"type": "spotMeta"}
PERP_DEXS = {"type": "perpDexs"}


def market_meta(venue):
    """The info request for one venue's markets; None is the main venue."""
    return {"type": "meta", **({"dex": venue} if venue else {})}


def venues(perp_dexs):
    """Every venue to read markets from, the main venue (None) first, out of `perpDexs`."""
    return [None, *(venue["name"] for venue in perp_dexs if venue)]


def approval(account):
    """The info request that lists the builders `account` has approved."""
    return {"type": "approvedBuilders", "user": account}


def subscription(kind, **fields):
    """The frame that subscribes to one feed: `trades` takes a coin, a ledger takes a user."""
    return json.dumps({"method": "subscribe", "subscription": {"type": kind, **fields}})


def collateral(spot_meta):
    """{token index: name} out of `spotMeta`, to name what each venue settles in.

    Most venues settle in USDC, but a venue a third party deployed names its own collateral,
    and several settle in USDH, USDE or USDT0. A notional is written in the venue's own unit
    rather than assumed to be USDC.
    """
    return {token["index"]: token["name"] for token in spot_meta["tokens"]}


def listed(meta, names):
    """{coin: collateral name} for every market one venue's `meta` lists and has not delisted."""
    unit = names.get(meta.get("collateralToken"), "?")
    return {market["name"]: unit for market in meta["universe"] if not market.get("isDelisted")}


def sides(trade):
    """[(account, bought, crossed), ...] for the two accounts in one trade, the buyer first.

    `users` is always buyer then seller, and `side` is the side that crossed the spread: `B`
    when the buyer did. Both sides matter, since a FOMO order can rest on the book and fill as
    the maker, and which one crossed decides whose transaction the hash is.
    """
    buyer, seller = trade["users"]
    return [(buyer, True, trade["side"] == "B"), (seller, False, trade["side"] == "A")]


def approves(builders):
    """Has this account approved FOMO's builder, out of an `approvedBuilders` answer?"""
    return FOMO_BUILDER in (builder.lower() for builder in builders)


def placed_elsewhere(fills):
    """The share of an account's own orders that paid no builder fee, out of its fills.

    A liquidation is the protocol closing a position, and a TWAP slice the account crossed with
    is the protocol placing one, so neither says anything about where the account trades and
    both are left out. What is left is orders the account placed; one with no builder fee did
    not come through FOMO. None when there is nothing to judge by.
    """
    own = [f for f in fills if not f.get("liquidation") and not (f.get("crossed") and f.get("hash") == NO_TRANSACTION)]
    if not own:
        return None
    return sum("builderFee" not in f for f in own) / len(own)
