"""Listen to FOMO's perpetual futures on Hyperliquid: every fill a FOMO account takes part in.

FOMO's perps are orders on Hyperliquid's own exchange, placed from the user's own account, which
has the same address as their FOMO wallet on every EVM chain. Each order names FOMO's builder
and pays it a fee, and the protocol refuses that fee unless the account has approved the
builder first. The approval is the marker: an account that has approved FOMO's builder is a FOMO
account, the way a wallet carrying FOMO's delegation is on an EVM chain.

No stream says which builder an order came through. Hyperliquid's trades feed names both
accounts in every fill and nothing else, its per-account feeds take ten accounts per connection,
and its transaction feed is a sample. So this subscribes to the trades feed on every market
there is, main venue and every third-party venue, and asks the node in
`HYPERLIQUID_MAINNET_INFO` once per account it has not seen whether it approved FOMO's builder.
Both sides of a fill are tested: a FOMO order can rest on the book and be filled as the maker.

What is read and not printed is counted, never dropped quietly:

- The trades each market replays when it is subscribed to: its first message, the last 30
  trades, which is history unless a trade in it is newer than the subscription. Every later
  message is live, so no clock decides that.
- TWAP slices by FOMO accounts. The protocol places a slice itself, so it carries no
  transaction and no builder, and FOMO places no TWAP orders: one is the account trading
  elsewhere. A slice is the side that crossed; a FOMO order resting on the book that a slice
  filled shares its hash of all zeros and is printed like any other.

An approval says who the account is, not where each of its orders came from. Most FOMO accounts
trade nowhere else, and a few also trade through other apps or their own code, sometimes in
volume. So each FOMO account's last three days of fills are read from Hyperliquid's public API,
the only place an account's fills are served, the moment the account is first seen, and an
account that placed a fifth or more of its own orders without paying a builder has its rows
printed with `?` beside the market. Its first rows wait for that read, up to `HOLD` seconds: an
account trading elsewhere shows it in its very first fills. The reads share the public API's
budget, so a run's first minutes, which meet hundreds of FOMO accounts at once, can outrun it. A
row whose account has not been read yet, or whose read failed, is printed with `?` too and
counted: an unread account is not a clean one. A failed read is tried again after `RETRY`
seconds. A liquidation is a FOMO account's position closed by
the protocol rather than an order it placed, and the trades feed does not tell the two apart; it
prints like any other fill.

A "not FOMO" answer is asked again after an hour, because the account may sign up meanwhile; a
market listed during the run is subscribed to when the list is next read, every ten minutes, in
the background. A read of the list that fails keeps the markets already subscribed and is counted.
With wallets given, only their sides are looked up and read at all.
The feed has no replay, so a run that loses its socket stops rather than resuming with a hole
in it, and Hyperliquid's daily builder file is what fills one:
maintenance/builder_fills.py reads it, and checks a recorded run against it.

Emits PERP, defined in shared/feed.py, one row per FOMO side: the cash the account gave and the
contract it got on a buy, the reverse on a sell, valued in the collateral the venue settles in.
`where` is the fill's time in milliseconds and `key` is the transaction hash and the trade id.

Reference: docs/08-perps.md.

    uv run scripts/07_listen_hyperliquid_trades.py [seconds] [wallet ...]     default 120
"""

import asyncio
import json
import time
from collections import deque

import aiohttp
import websockets
from shared import cli, env
from shared.feed import Trade
from shared.hyperliquid import (
    FRAME,
    NO_TRANSACTION,
    PERP_DEXS,
    PING,
    PING_FRAME,
    PUBLIC_INFO,
    SILENCE,
    SPOT_META,
    WEBSOCKET,
    approval,
    approves,
    collateral,
    listed,
    market_meta,
    placed_elsewhere,
    sides,
    subscription,
    venues,
)

INFO = env.optional("HYPERLIQUID_MAINNET_INFO")
LOOKUPS = 8  # approval lookups in flight on the node at once
RECHECK = 3600  # seconds a "not FOMO" answer stands before the account is asked again
REFRESH = 600  # seconds between reads of the market list
CONFIRM = 30  # seconds every market has to confirm its subscription in
HISTORY_DAYS = 3
PAGE = 2000  # fills the public API returns per read at most
LATEST = 10_000  # the most of an account's fills the public API serves, the latest ones
# The public API allows 1200 weight a minute per address. A read of fills costs 20 and one more
# per 20 fills returned. No 60 seconds of reads spend more than HISTORY_BUDGET, which leaves
# room under the limit for anything else this address asks of the public API.
HISTORY_BUDGET = 1100
PAGE_COST = 20 + PAGE // 20  # reserved before a read, the unused part given back after it
RETRY = 60  # seconds before a history read that failed is tried again
HOLD = 5  # seconds a new FOMO account's rows wait for its history before printing without it
MIXED = 0.2  # the share of its own orders an account placed elsewhere before its rows carry a ?
FAILURES = 20  # failed lookups in a row that mean the node is gone, not one odd account


def perp(trade, account, bought, unit, mixed):
    """One side of a fill as a Trade: cash for contract on a buy, the reverse on a sell."""
    contract = f"{trade['sz']} {trade['coin']}"
    cash = f"{float(trade['sz']) * float(trade['px']):.6f} {unit}"
    gave, got = (cash, contract) if bought else (contract, cash)
    note = f"{trade['coin']} ?" if mixed else trade["coin"]
    key = f"{trade['hash']}#{trade['tid']}"
    return Trade("PERP", gave, got, account, "fomo", note, f"ms {trade['time']}", key)


async def info(session, url, body):
    """One info request. Raises on any failure: the callers decide what a failure means."""
    async with session.post(url, json=body, timeout=aiohttp.ClientTimeout(total=30)) as response:
        response.raise_for_status()
        return await response.json()


async def markets(session):
    """{coin: collateral} for every market listed on every venue, read from the node."""
    names = collateral(await info(session, INFO, SPOT_META))
    found = {}
    for venue in venues(await info(session, INFO, PERP_DEXS)):
        found |= listed(await info(session, INFO, market_meta(venue)), names)
    return found


async def approved_builders(session, account, cache):
    """The builders `account` has approved, asked of the node and remembered in `cache`."""
    builders = [builder.lower() for builder in await info(session, INFO, approval(account))]
    cache[account] = (builders, time.time())
    return builders


async def history_page(session, account, since):
    """Up to PAGE of the account's fills from `since`, in milliseconds, oldest first, from the public API."""
    return await info(session, PUBLIC_INFO, {"type": "userFillsByTime", "user": account, "startTime": since})


async def listen(deadline, watched, emit, counts):
    """Decode this transport until `deadline`, calling `emit` with one Trade per FOMO side.

    `watched` is a set of lower-case 0x accounts, empty for every FOMO account.
    """
    env.require("HYPERLIQUID_MAINNET_INFO")
    cache, asking, broken = {}, {}, []
    # One read of history per FOMO account, started when it is first seen: True when its rows
    # carry a ?, None when it could not be read. `unread` is when each failed read failed.
    # `spent` is [time sent, weight] for each read in the last 60 seconds.
    verdicts, unread, spent = {}, {}, deque()
    gate = asyncio.Semaphore(LOOKUPS)
    failures = 0

    async with (
        aiohttp.ClientSession() as session,
        websockets.connect(WEBSOCKET, max_size=FRAME, ping_interval=None, close_timeout=1) as socket,
    ):

        async def lookup(account):
            """Ask the node, once at a time per account. None when it did not answer."""
            nonlocal failures
            async with gate:
                try:
                    builders = await approved_builders(session, account, cache)
                except Exception:
                    failures += 1
                    counts["approval lookups that failed"] += 1
                    if failures >= FAILURES:
                        broken.append(f"{FAILURES} approval lookups in a row failed on {cli.host(INFO)}")
                    return None
            failures = 0
            if approves(builders) and account not in verdicts:
                verdicts[account] = asyncio.ensure_future(judge(account))
            return approves(builders)

        async def is_fomo(account):
            """True, False, or None when the node could not say."""
            held = cache.get(account)
            if held and (approves(held[0]) or time.time() - held[1] < RECHECK):
                return approves(held[0])
            if account not in asking:
                asking[account] = asyncio.ensure_future(lookup(account))
            try:
                return await asking[account]
            finally:
                asking.pop(account, None)

        async def spend(weight):
            """Wait until the last 60 seconds of reads leave room for `weight`, and book it.

            Returns the booking, which the caller lowers to what the read cost once its answer
            says. It stays at the time the read was sent, so a late answer frees nothing in a
            minute it did not belong to.
            """
            while True:
                now = time.time()
                while spent and now - spent[0][0] > 60:
                    spent.popleft()
                if sum(booked for _, booked in spent) + weight <= HISTORY_BUDGET:
                    spent.append(booking := [now, weight])
                    return booking
                await asyncio.sleep(min(1, spent[0][0] + 60 - now))

        async def read_history(account):
            """The account's fills over the last HISTORY_DAYS, a page at a time. Raises on a failed read.

            Each read books what a full page would cost and lowers it to what the answer cost. A
            failed read keeps its booking: failures here are mostly the API pushing back.
            """
            since, fills, seen = int((time.time() - HISTORY_DAYS * 86400) * 1000), [], set()
            while len(fills) < LATEST:
                booking = await spend(PAGE_COST)
                page = await history_page(session, account, since)
                booking[1] = 20 + len(page) // 20
                new = [fill for fill in page if fill["tid"] not in seen]
                seen |= {fill["tid"] for fill in new}
                fills += new
                if len(page) < PAGE:
                    break
                if not new:
                    raise RuntimeError(f"{PAGE} fills in one millisecond, the history cannot be paged past them")
                # The next page starts at the last fill's millisecond, which may hold more of
                # them than this page did; the ones already read are skipped by trade id.
                since = page[-1]["time"]
            return fills

        async def judge(account):
            """Whether the account's rows carry a ?, from its recent fills. None when unread."""
            try:
                fills = await read_history(account)
            except Exception:
                counts["history reads that failed, tried again later"] += 1
                unread[account] = time.time()
                return None
            share = placed_elsewhere(fills)
            if share is not None and share >= MIXED:
                counts["FOMO accounts that also trade elsewhere, rows marked ?"] += 1
                return True
            return False

        async def verdict(account):
            """The account's ?, waiting up to HOLD seconds for its history. None if it is not in."""
            pending = verdicts[account]
            if not pending.done():
                await asyncio.wait({pending}, timeout=HOLD)
            if not pending.done():
                return None
            if pending.result() is None and time.time() - unread[account] > RETRY:
                verdicts[account] = asyncio.ensure_future(judge(account))
            return pending.result()

        async def handle(trade, units):
            pairs = [side for side in sides(trade) if not watched or side[0] in watched]
            answers = await asyncio.gather(*(is_fomo(account) for account, _, _ in pairs))
            for (account, bought, crossed), fomo in zip(pairs, answers, strict=True):
                if fomo is None:
                    counts["sides whose account could not be looked up"] += 1
                    continue
                if not fomo:
                    continue
                if crossed and trade["hash"] == NO_TRANSACTION:
                    counts["TWAP slices by FOMO accounts, placed elsewhere"] += 1
                    continue
                counts["FOMO sides"] += 1
                mixed = await verdict(account)
                if mixed is None:
                    counts["FOMO sides printed before their account's history was read, marked ?"] += 1
                emit(perp(trade, account, bought, units.get(trade["coin"], "?"), mixed is not False))

        def finished(task):
            # A decoding bug inside a task would otherwise vanish with the task, and the
            # feed would carry on looking complete.
            if not task.cancelled() and task.exception():
                broken.append(f"a trade could not be handled: {task.exception()!r}")

        async def subscribe(coins):
            for coin in coins:
                await socket.send(subscription("trades", coin=coin))
                subscribed[coin] = time.time() * 1000

        # When each market's subscription went out, in milliseconds, and the markets whose
        # first message, the replay, has not arrived yet.
        subscribed, replaying = {}, set()
        units = await markets(session)
        unconfirmed = set(units)
        replaying |= set(units)
        await subscribe(units)
        opened = heard = pinged = refreshed = time.time()
        tasks, refreshing = set(), None

        try:
            while time.time() < deadline:
                if broken:
                    raise RuntimeError(broken[0])
                if unconfirmed and time.time() - opened > CONFIRM:
                    first = ", ".join(sorted(unconfirmed)[:3])
                    raise RuntimeError(f"{len(unconfirmed)} markets never confirmed their subscription, {first}")
                if time.time() - pinged > PING:
                    await socket.send(PING_FRAME)
                    pinged = time.time()
                # The list is read in the background, so a slow node holds up neither the
                # pings nor the trades.
                if refreshing is None and time.time() - refreshed > REFRESH:
                    refreshing = asyncio.ensure_future(markets(session))
                    refreshed = time.time()
                if refreshing is not None and refreshing.done():
                    if refreshing.exception():
                        counts["reads of the market list that failed, the markets already subscribed kept"] += 1
                    else:
                        latest = refreshing.result()
                        added = set(latest) - set(units)
                        counts["markets listed during the run"] += len(added)
                        units |= latest
                        unconfirmed |= added
                        replaying |= added
                        opened = time.time()
                        await subscribe(added)
                    refreshing = None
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
                    unconfirmed.discard(message["data"]["subscription"].get("coin"))
                    continue
                if channel == "error":
                    raise RuntimeError(f"Hyperliquid refused a request: {message.get('data')}")
                if channel != "trades":
                    continue
                replay = bool(message["data"]) and message["data"][0]["coin"] in replaying
                if replay:
                    replaying.discard(message["data"][0]["coin"])
                for trade in message["data"]:
                    if replay and trade["time"] < subscribed[trade["coin"]]:
                        counts["trades replayed on subscribe, before the run"] += 1
                        continue
                    counts["trades on every market"] += 1
                    task = asyncio.ensure_future(handle(trade, units))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                    task.add_done_callback(finished)
            if tasks:
                _, late = await asyncio.wait(tasks, timeout=30)
                if late:
                    counts["trades still being looked up 30 s after the run ended, not printed"] += len(late)
            if broken:
                raise RuntimeError(broken[0])
        finally:
            owned = [*tasks, *verdicts.values(), *([refreshing] if refreshing else [])]
            for pending in owned:
                pending.cancel()
            await asyncio.gather(*owned, return_exceptions=True)


if __name__ == "__main__":
    cli.run("perps-ws", listen, f"approvals looked up on {cli.host(INFO or '')}, one per new account")
