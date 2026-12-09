"""Listen to cash moving into and out of FOMO's perps accounts on Hyperliquid, through Relay.

A FOMO perps account is funded from the user's cash on Solana or an EVM chain, and Relay carries
it across. On Hyperliquid both directions pass through two of Relay's accounts. A deposit is a
plain send of USDC from Relay's solver to the user's account; a withdrawal is the user's own send
to Relay's collector, which passes what it gathers on to the solver in batches. Neither carries
Relay's order id, so a deposit cannot be joined to the payment that bought it the way a buy on an
EVM chain is joined to its payment on Solana.

Both accounts serve every application Relay settles, so most of what they move is somebody
else's. Hyperliquid's ledger feed is per account, and two of the ten a connection may follow
are enough to hear all of it: this subscribes to the solver's and the collector's, and asks the
node in `HYPERLIQUID_MAINNET_INFO` once per counterparty whether it approved FOMO's builder, the
marker 07 uses. Every account seen depositing or withdrawing for FOMO had approved the builder
before its first deposit, and the transfers for other applications are counted.

Emits IN for a deposit and OUT for a withdrawal, defined in shared/feed.py. `where` is the
transfer's time in milliseconds and `key` its transaction hash. Relay moving cash between its own
two accounts is counted, not printed.

Reference: docs/08-perps.md (Margin), docs/05-crossing.md.

    uv run scripts/08_listen_hyperliquid_margin.py [seconds] [wallet ...]     default 120
"""

import asyncio
import json
import time

import aiohttp
import websockets
from shared import cli, env
from shared.feed import Trade
from shared.hyperliquid import (
    PING,
    PING_FRAME,
    RELAY_COLLECTOR,
    RELAY_SOLVER,
    SILENCE,
    WEBSOCKET,
    approval,
    approves,
    subscription,
)

INFO = env.optional("HYPERLIQUID_MAINNET_INFO")
RECHECK = 3600  # seconds a "not FOMO" answer stands before the account is asked again
CONFIRM = 30  # seconds both subscriptions have to be confirmed in
FAILURES = 5  # failed lookups in a row that mean the node is gone, not one odd account
RELAY = {RELAY_SOLVER, RELAY_COLLECTOR}


def movement(followed, delta):
    """(kind, account) for one ledger entry, or None when it is not a user's transfer.

    The solver's sends out are deposits and the collector's sends in are withdrawals. What
    is left is Relay moving cash between its own two accounts, or a transfer that names
    neither direction this reads.
    """
    if delta.get("type") != "send":
        return None
    if followed == RELAY_SOLVER and delta["user"] == RELAY_SOLVER and delta["destination"] not in RELAY:
        return "IN", delta["destination"]
    if followed == RELAY_COLLECTOR and delta["destination"] == RELAY_COLLECTOR and delta["user"] not in RELAY:
        return "OUT", delta["user"]
    return None


def transfer(kind, account, entry):
    """One deposit or withdrawal as a Trade."""
    delta = entry["delta"]
    cash = f"{delta['amount']} {delta['token']}"
    gave, got = ("", cash) if kind == "IN" else (cash, "")
    return Trade(kind, gave, got, account, "fomo", "Relay", f"ms {entry['time']}", entry["hash"])


async def approved_builders(session, account, cache):
    """The builders `account` has approved, asked of the node and remembered in `cache`."""
    async with session.post(INFO, json=approval(account), timeout=aiohttp.ClientTimeout(total=30)) as response:
        response.raise_for_status()
        builders = [builder.lower() for builder in await response.json()]
    cache[account] = (builders, time.time())
    return builders


async def listen(deadline, watched, emit, counts):
    """Decode this transport until `deadline`, calling `emit` with one Trade per FOMO transfer.

    `watched` is a set of lower-case 0x accounts, empty for every FOMO account.
    """
    env.require("HYPERLIQUID_MAINNET_INFO")
    cache = {}
    failures = 0

    async def is_fomo(session, account):
        nonlocal failures
        held = cache.get(account)
        if held and (approves(held[0]) or time.time() - held[1] < RECHECK):
            return approves(held[0])
        try:
            builders = await approved_builders(session, account, cache)
        except Exception:
            failures += 1
            if failures >= FAILURES:
                raise RuntimeError(f"{FAILURES} approval lookups in a row failed on {cli.host(INFO)}") from None
            return None
        failures = 0
        return approves(builders)

    async with (
        aiohttp.ClientSession() as session,
        websockets.connect(WEBSOCKET, ping_interval=None, close_timeout=1) as socket,
    ):
        unconfirmed = set(RELAY)
        for account in RELAY:
            await socket.send(subscription("userNonFundingLedgerUpdates", user=account))
        opened = heard = pinged = time.time()

        while time.time() < deadline:
            if unconfirmed and time.time() - opened > CONFIRM:
                raise RuntimeError(f"no confirmation for the ledger of {', '.join(unconfirmed)}")
            if time.time() - pinged > PING:
                await socket.send(PING_FRAME)
                pinged = time.time()
            try:
                raw = await asyncio.wait_for(socket.recv(), timeout=max(0.1, min(deadline - time.time(), PING)))
            except TimeoutError:
                if time.time() - heard > SILENCE:
                    raise RuntimeError(f"Hyperliquid sent nothing for {SILENCE} s, not even a pong") from None
                continue
            heard = time.time()
            message = json.loads(raw)
            channel = message.get("channel")
            if channel == "subscriptionResponse":
                unconfirmed.discard(message["data"]["subscription"].get("user", "").lower())
                continue
            if channel == "error":
                raise RuntimeError(f"Hyperliquid refused a request: {message.get('data')}")
            if channel != "userNonFundingLedgerUpdates":
                continue
            data = message["data"]
            if data.get("isSnapshot"):
                # The account's history up to now, sent once on subscribing.
                counts["ledger entries before the run"] += len(data["nonFundingLedgerUpdates"])
                continue
            followed = data["user"].lower()
            for entry in data["nonFundingLedgerUpdates"]:
                moved = movement(followed, entry["delta"])
                if not moved:
                    counts["Relay's own transfers"] += 1
                    continue
                kind, account = moved
                account = account.lower()
                fomo = await is_fomo(session, account)
                if fomo is None:
                    counts["transfers whose account could not be looked up"] += 1
                    continue
                if not fomo:
                    counts[f"{'deposits' if kind == 'IN' else 'withdrawals'} for other applications"] += 1
                    continue
                if watched and account not in watched:
                    continue
                counts["FOMO deposits" if kind == "IN" else "FOMO withdrawals"] += 1
                emit(transfer(kind, account, entry))


if __name__ == "__main__":
    cli.run(
        "margin-ws",
        listen,
        f"approvals looked up on {cli.host(INFO or '')}; Relay's two accounts serve every application",
    )
