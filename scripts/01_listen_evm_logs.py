"""Listen to FOMO trades on one EVM chain by subscribing to logs directly.

Seven `eth_subscribe` filters run on one socket and every event is pushed the moment its
block is published; nothing is polled and no block is fetched. The filters are separate
subscriptions the node does not order against each other, so a deposit can arrive before
the transfer that makes it a sell. Fills and deposits are therefore held until the first
log of a later block arrives on any filter, which makes the classification exact.

Every chain in shared/evm.py's `CHAINS` runs the same contracts at the same addresses, so
one script reads any of them; the chain is the first argument, and what differs between
chains — the endpoint, the native asset, the cash — comes from its row there.

Emits BUY, SELL and PAY, defined in shared/feed.py. Here a buy is a token arriving from
Relay's executor into a wallet carrying FOMO's delegation, and a sell is the token moving
into the executor — recognised by that move rather than by a `Swap` log, because some
venues emit their own shapes and a sell through them produces no `Swap` at all. A pay is
money into the depository with no token leaving, in either the ERC-20 or the native shape.

A buy also carries the Relay order id that paid for it: the fill is a call to Relay's
router whose calldata ends with the 32-byte id from the deposit on the other chain, so
the whole cross-chain join comes off the chain itself.

FOMO's other route skips Relay, and the seventh filter is its contract's events. A sell there
is the wallet's own operation sending the native asset into the contract, and a buy is a
relayer's call delivering the token. Neither event names the token, so each is decoded out
of its transaction's receipt — one lookup per trade — and both carry the intent id, which
the Solana leg names in a memo. They are reported as BUY, SELL and PAY like Relay's.

Buys and sells are separated by what moved inside the depositor's own log-index span,
not by the transaction: one handleOps bundle carries several users, and one user can
have both a sell's proceeds and a separate buy payment in the same bundle.

FOMO is one tenant of Relay here. A wallet's EIP-7702 delegation names the implementation
it runs, which in practice names the application, so it is both the test that keeps other
applications out of this feed and the value reported as `Trade.app`. Where other applications
share that delegation they sponsor their operations through a paymaster, so a deposit or a send
from an operation naming one is theirs, counted and not reported. One buy escapes it: a
wallet that has never sent an operation on this chain has no delegation here yet, so a token
delivered to it reads as an EOA's. `listen()` takes `claimed`, a test on the order id, for a
caller that knows better — 00_listen_fomo.py passes the order ids FOMO's co-signer paid on
Solana, so such a delivery is still reported, under the application its wallet reads as.

A log the node withdraws in a reorganisation arrives again with `removed` set. It is counted
and never decoded, so a trade on an abandoned block is not reported a second time.

For the same flow grouped per block, see 02_listen_evm_blocks.py. `listen()` here is the one
implementation of this transport; 00_listen_fomo.py imports it.

Reference: docs/04-listening.md (EVM chains).

    uv run scripts/01_listen_evm_logs.py <chain> [seconds] [wallet ...]     default 120, FOMO only
"""

import asyncio
import json
import time
from collections import defaultdict
from functools import partial

import aiohttp
import websockets
from shared import cli, env
from shared.evm import (
    BURN,
    CHAINS,
    DECIMALS,
    DEPOSIT,
    DEPOSITORY,
    ENTRYPOINT,
    EXECUTOR_TOPICS,
    INTENT,
    INTENT_FILLED,
    INTENT_SENT,
    INTENT_TRADE_EVENTS,
    NATIVE_DEPOSIT,
    NATIVE_LOG,
    SYMBOL,
    TRANSFER,
    UNREAD_ORDER,
    USEROP,
    VENUES,
    address_in_topic,
    address_in_word,
    app_name,
    delivered_to,
    erc20_deposit,
    intent_buyer,
    intent_ids,
    intent_sent,
    moved_from,
    native_deposit,
    nft_transfer,
    order_from_calldata,
    quantity,
    read_token,
    span,
    sponsored,
    swaps_in,
    topic,
    trade_key,
    venues,
    where_of,
)
from shared.feed import UNNAMED, Trade
from web3 import Web3

LOOKUP_TIMEOUT = aiohttp.ClientTimeout(total=3)
# A busy log subscription sends frames past the 1 MiB default, which closes the
# connection with a 1009 instead of delivering the message.
MAX_FRAME_BYTES = 32 * 1024 * 1024
# 00 opens every chain's socket at once beside Solana's full blocks, and a handshake that
# would take a second alone can then wait past the client's default of ten.
OPEN_TIMEOUT = 30
OPERATION_WAITS = 6  # how many times a deposit waits for its own operation to arrive
OPERATION_WAIT = 0.5  # seconds per wait
RECEIPTS_KEPT = 2000  # intent-route receipts remembered before the cache is dropped; each is a whole receipt


# --------------------------------------------------------------------- asking the node
# One call each, over the HTTP endpoint rather than the socket, because the socket is
# busy delivering. Each takes `ask`, `rpc` bound to this run's session and endpoint, and
# the cache it should remember its answer in, so a second event for the same token,
# wallet or transaction costs nothing and so that none of them holds state of its own.


async def rpc(http, url, method, params):
    """One JSON-RPC call; a stalled request is retried once. None on an RPC error."""
    for attempt in range(2):
        try:
            async with http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) as r:
                return (await r.json()).get("result")
        except TimeoutError:
            if attempt:
                raise


async def token_meta(ask, cache, counts, address):
    """(symbol, decimals) for an ERC-20, or ("?", None) when the token will not say.

    A token that reverts on `symbol()` is remembered as "?"; a lookup that timed out is
    not, so the next event for that token tries again. Nothing is substituted for a
    scale that could not be read — `quantity` prints the raw integer instead.
    """
    key = Web3.to_checksum_address(address)
    if key not in cache:
        try:
            symbol, decimals = await asyncio.gather(
                ask("eth_call", [{"to": key, "data": SYMBOL}, "latest"]),
                ask("eth_call", [{"to": key, "data": DECIMALS}, "latest"]),
            )
        except Exception:
            counts["lookups failed"] += 1
            return "?", None
        read = read_token(symbol, decimals)
        if read is None:
            counts["lookups failed"] += 1
            cache[key] = ("?", None)
        else:
            cache[key] = read
    return cache[key]


async def app_of(ask, cache, counts, address, block):
    """Which application a wallet belongs to, read at the log's own block.

    Never at "latest": the endpoint is served by several backends whose heads differ, and
    one that is behind would answer with no code for a wallet delegated in that very
    block. Such a backend errors on a block it lacks, which is retried, rather than
    caching a wrong answer. An address with no code yet may be delegated in a later
    block, so that answer is never remembered.
    """
    key = Web3.to_checksum_address(address)
    if key not in cache:
        code = None
        for _ in range(3):
            try:
                code = await ask("eth_getCode", [key, block])
            except Exception:
                break
            if code is not None:
                break
            await asyncio.sleep(0.1)
        if code is None:
            counts["lookups failed"] += 1
            return "?"
        if code == "0x":
            return "eoa"
        cache[key] = app_name(code)
    return cache[key]


async def receipt_of(ask, cache, tx):
    """A transaction's logs, read once, or None when the node will not say.

    The log that prompted this was pushed by one backend, and the HTTP endpoint may be served
    by another that has not reached its block yet. That one answers null rather than
    erroring, so null is waited out like a deposit's operation is, never taken as an answer.
    """
    if tx not in cache:
        for _ in range(OPERATION_WAITS):
            try:
                receipt = await ask("eth_getTransactionReceipt", [tx])
            except Exception:
                return None
            if receipt is not None:
                cache[tx] = receipt["logs"]
                break
            await asyncio.sleep(OPERATION_WAIT)
        else:
            return None
    return cache[tx]


async def transaction_of(ask, cache, tx):
    """`eth_getTransactionByHash`, read once, or None when the node will not say."""
    if tx not in cache:
        try:
            info = await ask("eth_getTransactionByHash", [tx])
        except Exception:
            return None
        if info is None:
            return None
        cache[tx] = info
    return cache[tx]


async def order_of(ask, cache, tx):
    """The Relay order id the fill's router call carries, which is the cross-chain join."""
    if tx not in cache:
        try:
            info = await ask("eth_getTransactionByHash", [tx])
        except Exception:
            return UNREAD_ORDER
        cache[tx] = order_from_calldata(info)
    return cache[tx]


# ------------------------------------------------------------------- reading one log
# No network and no state: each answers from what it is given. The rest of the decoding
# is in shared/evm.py, which every EVM script reads logs through.


def wanted(watched, address):
    """Is this wallet in the filter? An empty filter watches every wallet."""
    return not watched or address.lower() in watched


def is_fomo(app):
    """FOMO's delegation is what keeps Relay's other tenants out of this feed.

    A fill delivers to somebody's wallet, and a wallet is an EOA with or without a
    delegation; the applications settling through these same contracts are not FOMO's.
    """
    return app == "fomo"


def sold_in_span(sold, user, start, end):
    """(token, raw amount) this user moved out inside their own operation, or None.

    What makes a deposit a sell rather than a payment is a token leaving the same wallet
    between the operation boundaries around it. A `handleOps` bundle carries several
    users, so scoping to the transaction would credit one person's sale to another's.
    """
    for index, seller, address, moved in sold:
        if start < index < end and seller.lower() == user.lower():
            return address, int(moved, 16)
    return None


async def listen(deadline, watched, emit, counts, chain="rh", claimed=None):
    """Decode this transport on `chain` until `deadline`, calling `emit` with one Trade per trade.

    `watched` is a set of lowercased addresses, empty for every wallet. `Trade.key` is
    the transaction hash and the log index together, which is what identifies one trade
    across transports: the hash alone is not enough, because one handleOps bundle
    carries several users' trades. `claimed`, when given, says whether an order id is
    FOMO's, which reports a fill to a wallet with no delegation on this chain yet.
    """
    here = CHAINS[chain]
    websocket, url = env.require(f"{here.variable}_MAINNET_WSS", f"{here.variable}_MAINNET_HTTPS")

    meta, codes, orders, receipts, transactions = {}, {}, {}, {}, {}
    # Per transaction, and each entry carries its log index: a deposit is scoped to
    # the operation it sits in, never to the whole bundle.
    sold_in_tx, venue_in_tx, ops_in_tx = defaultdict(list), defaultdict(list), defaultdict(list)
    # (transaction, log index) of every operation a paymaster paid for: another application's.
    paid_for = set()
    # (transaction, log index) of every operation, and whose it is.
    sender_of = {}
    async with aiohttp.ClientSession(timeout=LOOKUP_TIMEOUT) as http:
        # The lookups above, bound to this run's session and caches, and the four steps
        # that turn one log into one Trade. Everything past them is the transport: what
        # to subscribe to, and when a log has enough of its transaction to be decoded.
        ask = partial(rpc, http, url)

        async def symbol_of(address):
            return await token_meta(ask, meta, counts, address)

        async def owner_app(address, block):
            return await app_of(ask, codes, counts, address, block)

        async def buyer_of(log, tx):
            """The wallet a fill delivered to, or None when it is not FOMO's to report.

            A wallet with no delegation here is FOMO's when the caller claims the order —
            only a plain address, though: the same fill also moves tokens into routers and
            pools on the way, and a claimed order makes none of those a buyer.
            """
            buyer = address_in_topic(log, 2)
            if buyer == BURN or not wanted(watched, buyer):
                return None, ""
            app = await owner_app(buyer, log["blockNumber"])
            if is_fomo(app):
                return buyer, app
            if app == "eoa" and claimed:
                if claimed(await order_of(ask, orders, tx)):
                    return buyer, app
                # Another application's user, or a FOMO payment the Solana leg has not
                # decoded yet: either way not reported, so counted rather than lost.
                counts["fills to a plain address no FOMO payment claimed"] += 1
            return None, ""

        async def depositor_of(log):
            """The wallet a deposit came from, or None when it is not FOMO's to report."""
            user = address_in_word(log, 0)
            if not wanted(watched, user):
                return None, ""
            app = await owner_app(user, log["blockNumber"])
            return (user, app) if is_fomo(app) else (None, "")

        async def show_fill(log, tx):
            """A token arriving from Relay's executor into a FOMO wallet: a buy."""
            buyer, app = await buyer_of(log, tx)
            if not buyer:
                return
            symbol, decimals = await symbol_of(log["address"])
            counts["BUY"] += 1
            emit(
                Trade(
                    kind="BUY",
                    got=quantity(int(log["data"], 16), decimals, symbol),
                    who=buyer,
                    app=app,
                    note=venues(venue_in_tx.get(tx, [])),
                    where=where_of(log),
                    key=trade_key(log),
                    order_id=await order_of(ask, orders, tx),
                )
            )

        async def show_deposit(log, tx):
            """A deposit of an ERC-20: a sell's proceeds, or cash paying for a buy."""
            user, app = await depositor_of(log)
            if not user:
                return
            address, raw, order = erc20_deposit(log)
            symbol, decimals = await symbol_of(address)
            await settle(log, tx, user, app, quantity(raw, decimals, symbol), order)

        async def show_native_deposit(log, tx):
            """The same trade paid in the chain's native asset, where the deposit names no token."""
            user, app = await depositor_of(log)
            if not user:
                return
            raw, order = native_deposit(log)
            await settle(log, tx, user, app, quantity(raw, 18, here.native), order)

        async def settle(log, tx, user, app, paid, order):
            """A deposit is a sell when a token also left this wallet, a payment when not.

            The deposit names the order it pays for, so a buy on this chain is the other
            half of one of these seen from the paying side. Both the sold token and the
            venue are scoped to the depositor's own operation rather than to the bundle.
            """
            # An operation's own `UserOperationEvent` closes its span, so `end` is the
            # depositor's operation. That log comes over another subscription, which the node
            # does not order against this one, so it is waited for briefly; a deposit whose
            # operation never arrives cannot be scoped or attributed, and is counted instead.
            for _ in range(OPERATION_WAITS):
                start, end = span(ops_in_tx.get(tx, []), int(log["logIndex"], 16))
                if end != float("inf"):
                    break
                await asyncio.sleep(OPERATION_WAIT)
            else:
                counts["deposits whose operation never arrived"] += 1
                return
            if sender_of.get((tx, end), "").lower() != user.lower():
                counts["deposits outside the depositor's own operation"] += 1
                return
            # A paymaster on the depositor's operation makes this another application's.
            if (tx, end) in paid_for:
                counts["deposits sponsored by a paymaster, so not FOMO's"] += 1
                return
            went_out = sold_in_span(sold_in_tx.get(tx, []), user, start, end)
            if went_out is None:
                counts["PAY"] += 1
                emit(Trade("PAY", paid, UNNAMED, user, app, "", where_of(log), trade_key(log), order))
                return
            address, raw = went_out
            symbol, decimals = await symbol_of(address)
            counts["SELL"] += 1
            venue = venues(venue_in_tx.get(tx, []), start, end)
            emit(
                Trade(
                    "SELL",
                    quantity(raw, decimals, symbol),
                    paid,
                    user,
                    app,
                    venue,
                    where_of(log),
                    trade_key(log),
                    order,
                )
            )

        async def show_intent(log, tx):
            """A trade through the intent route, read out of its receipt."""
            logs = await receipt_of(ask, receipts, tx)
            if logs is None:
                counts["intent trades whose receipt could not be read"] += 1
                return
            order = intent_ids(logs).get(topic(log, 1), UNREAD_ORDER)
            if topic(log) == INTENT_FILLED:
                await show_intent_fill(log, tx, logs, order)
            else:
                await show_intent_sent(log, logs, order)

        async def show_intent_fill(log, tx, logs, order):
            """A relayer delivering a token bought on Solana: a buy.

            The same rule as a Relay fill: the wallet carries FOMO's delegation, or it is a
            plain address whose intent id the caller claims.
            """
            buyer = intent_buyer(await transaction_of(ask, transactions, tx))
            if buyer is None:
                counts["intent fills whose buyer could not be read"] += 1
                return
            if not wanted(watched, buyer):
                return
            app = await owner_app(buyer, log["blockNumber"])
            if not (is_fomo(app) or (app == "eoa" and claimed and claimed(order))):
                # A plain address is a wallet new to this chain or another application's user;
                # either way not reported, so counted apart from a known other application.
                plain = "a plain address no FOMO payment claimed" if app == "eoa" else "another application's wallet"
                counts[f"intent fills to {plain}"] += 1
                return
            got = "?"
            landed = delivered_to(logs, buyer)
            if landed:
                symbol, decimals = await symbol_of(landed[0])
                got = quantity(landed[1], decimals, symbol)
            else:
                counts["intent fills whose token could not be read"] += 1
            counts["BUY"] += 1
            emit(
                Trade(
                    kind="BUY",
                    got=got,
                    who=buyer,
                    app=app,
                    note=venues(swaps_in(logs)),
                    where=where_of(log),
                    key=trade_key(log),
                    order_id=order,
                )
            )

        async def show_intent_sent(log, logs, order):
            """The native asset leaving for Solana: a sell when a token left first, a payment when not."""
            user, raw = intent_sent(log)
            if not wanted(watched, user):
                return
            app = await owner_app(user, log["blockNumber"])
            operations = {int(op["logIndex"], 16): op for op in logs if topic(op) == USEROP}
            start, end = span(operations, int(log["logIndex"], 16))
            if not is_fomo(app) or end not in operations or sponsored(operations[end]):
                counts["intent sends that are not FOMO's"] += 1
                return
            paid = quantity(raw, 18, here.native)
            went_out = moved_from(logs, user, start, end, here.cash)
            if went_out is None:
                counts["PAY"] += 1
                emit(Trade("PAY", paid, UNNAMED, user, app, "", where_of(log), trade_key(log), order))
                return
            symbol, decimals = await symbol_of(went_out[0])
            counts["SELL"] += 1
            venue = venues(swaps_in(logs), start, end)
            sold = quantity(went_out[1], decimals, symbol)
            emit(Trade("SELL", sold, paid, user, app, venue, where_of(log), trade_key(log), order))

        filters = [
            ("userop", {"address": ENTRYPOINT, "topics": [USEROP]}),
            ("deposit", {"address": DEPOSITORY, "topics": [DEPOSIT]}),
            ("native", {"address": DEPOSITORY, "topics": [NATIVE_DEPOSIT]}),
            ("fill", {"topics": [TRANSFER, EXECUTOR_TOPICS]}),
            ("sold", {"topics": [TRANSFER, None, EXECUTOR_TOPICS]}),
            ("swap", {"topics": [list(VENUES)]}),
            ("intent", {"address": INTENT}),
        ]

        async with websockets.connect(
            websocket, max_size=MAX_FRAME_BYTES, open_timeout=OPEN_TIMEOUT, close_timeout=1
        ) as socket:
            pending, subscriptions = {}, {}
            for i, (name, criteria) in enumerate(filters, start=1):
                await socket.send(
                    json.dumps({"jsonrpc": "2.0", "id": i, "method": "eth_subscribe", "params": ["logs", criteria]})
                )
                pending[i] = name

            # The socket gets its own task so it is always drained; anything that costs an
            # RPC call runs as a bounded task rather than stalling the queue behind it.
            queue = asyncio.Queue()
            limit = asyncio.Semaphore(25)
            work = set()

            def later(decode, *args):
                async def bounded():
                    async with limit:
                        await decode(*args)

                task = asyncio.create_task(bounded())
                work.add(task)
                task.add_done_callback(work.discard)

            failure = None

            async def reader():
                nonlocal failure
                try:
                    async for raw in socket:
                        message = json.loads(raw)
                        if "id" in message and message["id"] in pending:
                            which = pending.pop(message["id"])
                            # A null result is a refusal too. Keying the filter under
                            # None would install it, match no delivery against it, and
                            # drop that filter's logs for the rest of the run.
                            if not message.get("result"):
                                raise RuntimeError(f"the node refused the {which} subscription: {message.get('error')}")
                            subscriptions[message["result"]] = which
                        elif message.get("method") == "eth_subscription":
                            queue.put_nowait(message["params"])
                    else:
                        # A socket closed politely ends this loop by returning rather than by
                        # raising, so without this the run drains an empty queue to the
                        # deadline and finishes with a summary that reads like a quiet chain.
                        failure = ConnectionError("the node closed the subscription")
                except asyncio.CancelledError:
                    pass
                except Exception as err:
                    # Both endings are fatal for the same reason: a subscription that stopped
                    # delivering has to be told apart from a chain with nothing to say.
                    failure = err

            # Fills and deposits wait here until a later block shows up on any filter, or
            # for half a second on a quiet chain, so the rest of their transaction is known.
            held, newest = [], 0
            hold_seconds = 0.5

            def release(everything=False):
                nonlocal held
                now = time.time()
                keep = []
                for block, decode, log, tx, arrived in held:
                    if everything or block < newest or now - arrived > hold_seconds:
                        later(decode, log, tx)
                    else:
                        keep.append((block, decode, log, tx, arrived))
                held = keep

            pump = asyncio.create_task(reader())
            try:
                while time.time() < deadline:
                    if failure is not None:
                        raise failure
                    try:
                        params = await asyncio.wait_for(queue.get(), timeout=0.2)
                    except TimeoutError:
                        release()
                        continue
                    kind = subscriptions.get(params["subscription"])
                    log = params["result"]
                    if log.get("removed"):
                        counts["logs withdrawn by a reorganisation"] += 1
                        continue
                    tx = log["transactionHash"]
                    newest = max(newest, int(log["blockNumber"], 16))

                    if kind == "userop":
                        counts["user operations"] += 1
                        # The boundary between two users' logs in one bundle. Recorded, not
                        # just counted, because a deposit is classified by what moved inside
                        # the depositor's own span.
                        ops_in_tx[tx].append(int(log["logIndex"], 16))
                        sender_of[(tx, int(log["logIndex"], 16))] = "0x" + log["topics"][2][-40:]
                        if sponsored(log):
                            paid_for.add((tx, int(log["logIndex"], 16)))
                    elif kind == "swap":
                        venue_in_tx[tx].append((int(log["logIndex"], 16), VENUES[log["topics"][0]]))
                    elif log["address"].lower() == NATIVE_LOG:
                        # The native asset's own log of a transfer the fill and sold filters
                        # match by topic alone: not a token, and on Arc cash, often a repeat.
                        counts["native transfers the chain logs, not read"] += 1
                    elif kind in ("sold", "fill") and nft_transfer(log):
                        counts["NFT transfers, not read"] += 1
                    elif kind == "sold":
                        if log["address"].lower() not in here.cash:
                            sold_in_tx[tx].append(
                                (int(log["logIndex"], 16), "0x" + log["topics"][1][-40:], log["address"], log["data"])
                            )
                    elif kind == "fill":
                        held.append((int(log["blockNumber"], 16), show_fill, log, tx, time.time()))
                    elif kind == "deposit":
                        held.append((int(log["blockNumber"], 16), show_deposit, log, tx, time.time()))
                    elif kind == "native":
                        held.append((int(log["blockNumber"], 16), show_native_deposit, log, tx, time.time()))
                    elif kind == "intent":
                        # The id event opens every trade and the payment event sits beside a fill;
                        # both are read back out of the receipt. Anything else is the route moving
                        # its own money.
                        if topic(log) in (INTENT_FILLED, INTENT_SENT):
                            later(show_intent, log, tx)
                        elif topic(log) not in INTENT_TRADE_EVENTS:
                            counts["intent-route events that are not trades"] += 1
                    release()

                    if len(sold_in_tx) > 20000:
                        sold_in_tx.clear()
                        venue_in_tx.clear()
                        ops_in_tx.clear()
                        paid_for.clear()
                        sender_of.clear()
                        orders.clear()
                    # Bounded on their own: an intent-route trade adds a receipt here without
                    # adding to the Relay caches above, and on a chain where nearly every trade
                    # takes that route those would never reach their bound.
                    if len(receipts) > RECEIPTS_KEPT:
                        receipts.clear()
                        transactions.clear()

                release(everything=True)
            finally:
                pump.cancel()
                # Whatever is still held or mid-lookup at the deadline is counted, not
                # drained. A large number here means the decoder could not keep up with
                # the feed. A transport failure arrives here too, so the socket and the
                # HTTP session are never closed underneath a task still using them.
                left = queue.qsize() + len(held) + len(work)
                if left:
                    counts["still in flight at the deadline"] += left
                for task in list(work):
                    task.cancel()
                await asyncio.gather(pump, *work, return_exceptions=True)


if __name__ == "__main__":
    chain = cli.evm_chain()
    cli.run(f"{chain}-logs", partial(listen, chain=chain))
