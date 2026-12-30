"""Listen to cash moving into and out of FOMO's perps accounts on Hyperliquid, through Relay.

A FOMO perps account is funded from the user's cash on Solana or an EVM chain, and Relay carries
it across. On Hyperliquid both directions pass through two of Relay's accounts. A deposit is a
plain send of USDC from Relay's solver to the user's account; a withdrawal is the user's own send
to Relay's collector, which passes what it gathers on to the solver in batches. Neither carries
Relay's order id, so a deposit cannot be joined to the payment that bought it the way a buy on an
EVM chain is joined to its payment on Solana.

Both accounts serve every application Relay settles, so most of what they move is somebody
else's. Hyperliquid's ledger feed is per account, and four of the ten accounts one IP address may
follow are enough to hear all of it: this subscribes to the collector's and to each of the three
solvers Relay names, of which one does all the sending today, and asks the node in
`HYPERLIQUID_MAINNET_INFO` once per counterparty whether it approved FOMO's builder, the marker 07
uses. A new FOMO account approves it seconds after its first deposit lands, so a deposit whose
account has not is held and asked about again before it is called another application's.
Transfers for other applications are counted.

Emits IN for a deposit and OUT for a withdrawal, defined in shared/feed.py. `where` is the
transfer's time in milliseconds and `key` its transaction hash. A transfer is any ledger entry
that names a sender and a receiver: a send, a USDC transfer or a spot transfer. Relay moving cash
from its collector to its solver is on both ledgers and counted once on each, under its own
label, and every other entry is counted by its type; none is printed. Lookups run beside the
socket, so a slow node cannot hold up its pings.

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
    FRAME,
    PING,
    PING_FRAME,
    RELAY_COLLECTOR,
    RELAY_SOLVERS,
    SILENCE,
    WEBSOCKET,
    approval,
    approves,
    subscription,
)

INFO = env.optional("HYPERLIQUID_MAINNET_INFO")
RECHECK = 3600  # seconds a "not FOMO" answer stands before the account is asked again
# Seconds between the looks at a deposit whose account has not approved the builder. The first
# deposit opens the account and the app approves the builder on it next: 2 to 17 s later on 46
# accounts out of 46 on 2026-12-30. A run that ends first asks one last time as it ends, and an
# account still without the approval is then counted as undecided rather than as somebody else's.
SECOND_LOOKS = (10, 20)
CONFIRM = 30  # seconds every subscription has to be confirmed in
FAILURES = 5  # failed lookups in a row that mean the node is gone, not one odd account
LOOKUPS = 4  # approval lookups in flight on the node at once
RELAY = {*RELAY_SOLVERS, RELAY_COLLECTOR}
NAMES = {RELAY_COLLECTOR: "collector"} | {solver: f"solver {solver[:6]}…" for solver in RELAY_SOLVERS}


def movement(followed, delta):
    """(kind, account) for one ledger entry, or the label it is counted under instead.

    The solver's transfers out are deposits and the collector's transfers in are withdrawals.
    Relay passing cash from one of its accounts to the other shows on both ledgers.
    """
    sender, receiver = delta.get("user", "").lower(), delta.get("destination", "").lower()
    if not sender or not receiver:
        return f"{NAMES[followed]} ledger entries that are not transfers: {delta.get('type')}"
    if sender in RELAY and receiver in RELAY:
        return f"Relay's own transfers, on the {NAMES[followed]}'s ledger"
    if followed in RELAY_SOLVERS and sender == followed:
        return "IN", receiver
    if followed == RELAY_COLLECTOR and receiver == RELAY_COLLECTOR:
        return "OUT", sender
    return f"{NAMES[followed]} ledger transfers in the other direction: {delta.get('type')}"


def transfer(kind, account, entry):
    """One deposit or withdrawal as a Trade. A USDC transfer names its amount `usdc`."""
    delta = entry["delta"]
    cash = f"{delta.get('amount', delta.get('usdc'))} {delta.get('token', 'USDC')}"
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
    cache, asking, broken, tasks = {}, {}, [], set()
    gate = asyncio.Semaphore(LOOKUPS)
    failures = 0

    async def lookup(session, account):
        """Ask the node, once at a time per account. None when it did not answer."""
        nonlocal failures
        async with gate:
            try:
                builders = await approved_builders(session, account, cache)
            except Exception:
                failures += 1
                if failures >= FAILURES:
                    broken.append(f"{FAILURES} approval lookups in a row failed on {env.host(INFO)}")
                return None
        failures = 0
        return approves(builders)

    async def is_fomo(session, account):
        """True, False, or None when the node could not say."""
        held = cache.get(account)
        if held and (approves(held[0]) or time.time() - held[1] < RECHECK):
            return approves(held[0])
        if account not in asking:
            asking[account] = asyncio.ensure_future(lookup(session, account))
        try:
            return await asking[account]
        finally:
            asking.pop(account, None)

    async def handle(session, kind, account, entry):
        cut_short = kind == "IN" and time.time() + sum(SECOND_LOOKS) > deadline
        fomo = await is_fomo(session, account)
        for wait in SECOND_LOOKS if kind == "IN" else ():
            if fomo:
                break
            await asyncio.sleep(max(0, min(wait, deadline - time.time())))
            # Forget a "no" so the node is asked again, never a "yes" another transfer just got.
            if account in cache and not approves(cache[account][0]):
                del cache[account]
            fomo = await is_fomo(session, account)
        if fomo is None:
            counts["transfers whose account could not be looked up"] += 1
        elif not fomo and cut_short:
            counts["deposits too close to the end of the run to tell whose"] += 1
        elif not fomo:
            counts[f"{'deposits' if kind == 'IN' else 'withdrawals'} for other applications"] += 1
        else:
            counts["FOMO deposits" if kind == "IN" else "FOMO withdrawals"] += 1
            emit(transfer(kind, account, entry))

    def finished(task):
        # A decoding bug inside a task would otherwise vanish with the task.
        if not task.cancelled() and task.exception():
            broken.append(f"a transfer could not be handled: {task.exception()!r}")

    async with (
        aiohttp.ClientSession() as session,
        websockets.connect(WEBSOCKET, max_size=FRAME, ping_interval=None, close_timeout=1) as socket,
    ):
        unconfirmed = set(RELAY)
        for account in RELAY:
            await socket.send(subscription("userNonFundingLedgerUpdates", user=account))
        opened = heard = pinged = time.time()

        try:
            while time.time() < deadline:
                if broken:
                    raise RuntimeError(broken[0])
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
                    if isinstance(moved, str):
                        counts[moved] += 1
                        continue
                    kind, account = moved
                    if watched and account not in watched:
                        continue
                    task = asyncio.ensure_future(handle(session, kind, account, entry))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                    task.add_done_callback(finished)
            if tasks:
                await asyncio.wait(tasks, timeout=30)
            if broken:
                raise RuntimeError(broken[0])
        finally:
            # Whatever is left, after those 30 s or because the socket died: received, so counted.
            owned = list(tasks)
            if owned:
                counts["transfers still being looked up when the run stopped, not printed"] += len(owned)
            for pending in owned:
                pending.cancel()
            await asyncio.gather(*owned, return_exceptions=True)


if __name__ == "__main__":
    cli.run(
        "margin-ws",
        listen,
        f"approvals looked up on {env.host(INFO or '')}; Relay's accounts serve every application",
    )
