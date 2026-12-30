"""Listen to the solvers' payouts on Solana: the far half of a sell made on another chain.

A sell executed on an EVM chain hands its proceeds to one of FOMO's two routes there, and
that route pays the seller in USDC here. The payout is signed by a solver rather than by
FOMO's co-signer, so no listener keyed on the co-signer ever receives it. The only handle on
it is the solver's own address: the payout calls no program of its route, emits no event, and
is a plain spl-token transfer with an id in a memo beside it. Relay's solver writes its
32-byte order id; the intent route's solver writes the intent id its contract emitted on the
EVM chain. One `blockSubscribe` takes one account, so each solver gets its own subscription
on the same socket.

Not every payout on this stream is a token transfer. FOMO's own are USDC, but many of Relay's
are native SOL, sent as a system transfer with the same order-id memo, so reading token balances
alone drops those without a trace. Lamport gains are read whenever no token was delivered, which
is the only way those payouts are seen at all — they belong to other applications, and losing
them uncounted makes this stream look quieter than it is. Some payouts also swap on the way: the
solver buys the token owed and delivers it in one transaction, where the pools gain tokens too.
So the recipient is whoever the last token transfer paid, not whoever gained most.

This is therefore not a FOMO feed and does not pretend to be one. Relay's solver serves every
application and every origin chain Relay settles from. Nothing in a payout says which
application it belongs to: the second memo it carries is a nonce whose first characters
spell the unix time, not a tag. Attribution needs the deposit behind the order id, which
lives on the other chain, so 00_listen_fomo.py is where a payout becomes a named FOMO sell
— it holds each sell it sees on an EVM chain and matches this id against it.

Emits FILL, defined in shared/feed.py: money leaving a solver, with the recipient and the
id that says which sell it settles. `Trade.app` is left empty because this chain
cannot answer it.

Solver addresses rotate the way the EVM chains' bundlers do. When one is replaced the
stream goes quiet rather than wrong, so a run that reports no payouts at all is a reason to
re-check the addresses rather than to conclude that nobody sold. Relay names three solvers here
and all three are read, beside the intent route's one; all are in
maintenance/registry.json under `solana.settlement` and `solana.intent`, and
maintenance/verify_registry.py checks them, Relay's against the list Relay publishes.

Runs on an ordinary WebSocket endpoint, with no add-on. For the same solvers read one
commitment earlier, see 06_listen_relay_payouts_grpc.py; both apply the same rules to the
same flow, and maintenance/compare_listeners.py measures what the difference is worth.

Reference: docs/04-listening.md (Solana, Joining the two legs), docs/05-crossing.md (Solvers, The intent route).

    uv run scripts/05_listen_relay_payouts_blocks.py [seconds] [wallet ...]     default 120
"""

import asyncio
import json
import time

import websockets
from shared import cli, env
from shared.feed import Trade
from shared.solana import (
    MAX_FRAME_BYTES,
    MEMO_PROGRAMS,
    SOLVERS,
    block_subscription,
    credited,
    mint_name,
    payout_id,
)

WEBSOCKET = env.optional("SOLANA_MAINNET_WSS")


def order_of(instructions):
    """The id a payout carries, out of the memo that holds one: Relay's or an intent's."""
    for instruction in instructions:
        note = instruction.get("parsed")
        if instruction.get("programId") in MEMO_PROGRAMS and isinstance(note, str) and payout_id(note):
            return payout_id(note)
    return ""


async def listen(deadline, watched, emit, counts):
    """Decode this transport until `deadline`, calling `emit` with one Trade per payout.

    `watched` is a set of base58 recipient addresses, empty for every recipient. There is
    no application filter here and there cannot be one: what identifies a payout as FOMO's
    is the sell or payment on an EVM chain that its id names. `Trade.key` is the signature
    and `Trade.order_id` the Relay order id or the intent id, which is what joins it to that
    leg.
    """
    env.require("SOLANA_MAINNET_WSS")

    async with websockets.connect(WEBSOCKET, max_size=MAX_FRAME_BYTES, close_timeout=1) as socket:
        unconfirmed = dict(enumerate(SOLVERS, start=1))
        for request, solver in unconfirmed.items():
            await socket.send(block_subscription(solver, request))

        while time.time() < deadline:
            try:
                raw = await asyncio.wait_for(socket.recv(), timeout=max(0.1, deadline - time.time()))
            except TimeoutError:
                break
            message = json.loads(raw)
            if message.get("id") in unconfirmed:
                solver = unconfirmed.pop(message["id"])
                if message.get("result") is None:
                    # Raised rather than printed: under `00` a printed line scrolls past
                    # under the header, and the run then reports a solver with nothing to say.
                    raise RuntimeError(f"the node refused blockSubscribe on {solver}: {message.get('error')}")
                continue
            value = message.get("params", {}).get("result", {}).get("value")
            if value is None:
                continue
            block = value.get("block")
            if not block:
                # Sent empty, with the reason beside it, as in 04: every payout in it is lost.
                counts[f"blocks the node sent without their transactions: {value.get('err')}"] += 1
                continue
            counts["blocks"] += 1
            for entry in block.get("transactions", []):
                meta = entry.get("meta") or {}
                transaction = entry.get("transaction") or {}
                accounts = (transaction.get("message") or {}).get("accountKeys") or []
                if meta.get("err") or not accounts:
                    continue
                keys = [k["pubkey"] for k in accounts]
                signers = [k["pubkey"] for k in accounts if k.get("signer")]
                # Mentioning a solver without being signed by it is somebody paying it.
                solver = next((s for s in SOLVERS if s in signers), None)
                if not solver:
                    continue
                instructions = transaction["message"].get("instructions") or []
                order = order_of(instructions)
                if not order:
                    # The solver's own plumbing rather than somebody's payout.
                    counts["solver transactions that are not payouts"] += 1
                    continue
                recipient, amount, mint = credited(instructions, meta, keys, solver)
                if not recipient:
                    # An order id but nothing credited: counted, never dropped quietly.
                    counts["payouts whose recipient could not be read"] += 1
                    continue
                if watched and recipient not in watched:
                    continue
                # Read before the tally, and out of the transaction already bound above:
                # subscripting a payload that arrived without it would end the run on one
                # transaction, and the sell leg would be gone until somebody noticed.
                signatures = transaction.get("signatures") or []
                if not signatures:
                    counts["payouts with no signature to name them by"] += 1
                    continue
                # Counted as payouts rather than as FILL rows: 00_listen_fomo.py prints
                # only the ones it can name, so a FILL tally there would overstate them.
                counts["payouts"] += 1
                signature = signatures[0]
                got = f"{amount:.9f} SOL" if mint == "SOL" else f"{amount:.6f} {mint_name(mint)}"
                emit(Trade("FILL", "", got, recipient, "", "", f"slot {value.get('slot')}", signature, order))

        if unconfirmed:
            # A subscription the node never answered delivered nothing all run, which would
            # otherwise read as a solver with nobody to pay.
            raise RuntimeError(f"no reply to blockSubscribe on {', '.join(unconfirmed.values())}")


if __name__ == "__main__":
    cli.run(
        "payouts-blocks",
        listen,
        "every application the solvers settle on Solana, not FOMO's alone",
    )
