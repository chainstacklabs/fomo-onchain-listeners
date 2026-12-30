"""What FOMO's Solana side is made of, and how a transaction is classified.

Program ids, mints, and the one rule that turns a wallet's balance changes into a kind of
trade. `03` and `04` both receive a whole transaction, so they classify from the same
evidence and there is nothing honest to gain from two copies of the rule. How each of them
gets that transaction stays in its own file.

`maintenance/registry.json` is the verified record of these values and
`maintenance/verify_registry.py` checks it against the live chain.

Reference: docs/04-listening.md (Solana), docs/01-how-it-works.md (Solana holds the cash).
"""

import json
import re

from shared.feed import NOTHING_MOVED, UNNAMED

# A Solana block full of transactions goes well past the 1 MiB default frame, which
# closes the connection with a 1009 instead of delivering the block.
MAX_FRAME_BYTES = 32 * 1024 * 1024

# The newest transaction format a request accepts. A node refuses any transaction newer
# than the cap rather than returning it, so a cap of 0 loses every version-1 transaction,
# which is the format FOMO's swaps are sent in. Every Solana request here carries this.
TX_VERSION = 1

# Solana has no marker on an account that says FOMO. The co-signer on the transaction
# is the only one there is, so everything here is found through it.
CO_SIGNER = "AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51"
RELAY_DEPOSIT = "99vQwtBwYtrqqD9YSXbdum3KBdxPAVxYTaQ3cfnJSrN2"
DEPOSIT_DISCRIMINATOR = bytes.fromhex("0b9c60da27a3b413")
# The same deposit paid in native SOL: the same layout, and no mint among its accounts.
# FOMO pays in USDC and never sends this one; only maintenance/relay_share.py reads it.
NATIVE_DEPOSIT_DISCRIMINATOR = bytes.fromhex("0d9e0ddf5fd51c06")

# The other direction. A sell executed on an EVM chain pays out here, and a solver
# signs that transfer rather than FOMO, so the co-signer is not in it and no listener
# keyed on the co-signer receives it; `05` and `06` key on the solvers. The order id
# travels in a memo. Relay names three payout solvers here. The first took the payouts over from
# the second between 2026-12-17 and 2026-12-19, and the second still makes a few a day; the
# third has made none. All three are read, because a payout from a solver nobody reads is a sell
# that looks as if it never settled, and maintenance/verify_registry.py fails when Relay's list
# moves.
RELAY_SOLVERS = (
    "4KdsvcEJ2JakGhbZtMFyFZdWbt9unisT5LeCm8FmSJY3",
    "F7p3dFrjRTbtRp8FRF6qHLomXbKRBzpvBLjtQcfcgmNe",
    "DNLbQ4t95LLPevvLdcFzN8RHNN83ntQJLt26E8VTnE7p",
)
# The two SPL memo programs, and a third the intent route writes its ids through. A memo
# sent through a program missing here is never read, and its payment reads as an OUT.
MEMO_PROGRAMS = {
    "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
    "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo",
    "Memo4c2pN8afCj432Lb7RMVKi9PbQnnW7ewFFaV3oAH",
}

# The two token programs. A payout's recipient is read off the last transfer through either.
TOKEN_PROGRAMS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}

# FOMO's second route across chains, and since October 2026 the one most of its cross-chain
# trades take. No program is called on this side: a buy is a plain USDC transfer to this
# solver, co-signed by FOMO, with `{"intentId":"<id>"}` in a memo; a sell's proceeds come back
# from the same solver with the bare id in a memo. The id is the same string the route's
# contract emits on the EVM chain, so it joins the two legs the way a Relay order id does.
INTENT_SOLVER = "oMcssxWxgooErb8bsRA4QN34VHhvfeEbdDjrwF6WH45"
INTENT_ID_SHAPE = re.compile(r"[0-9a-f]{7}-[0-9a-f]{7}-[0-9a-f]{3}")
# Every solver signs its own payouts; `05` and `06` read all of them.
SOLVERS = (*RELAY_SOLVERS, INTENT_SOLVER)


def payment_id(note):
    """The intent id a buy payment's memo carries, or "" for any other memo."""
    try:
        value = json.loads(note).get("intentId", "")
    except Exception:
        return ""
    return value if isinstance(value, str) and INTENT_ID_SHAPE.fullmatch(value) else ""


def payout_id(note):
    """The id a solver's payout memo carries: Relay's 32-byte order id, or an intent id.

    Shape is the test. A Relay payout's other memo is a nonce that begins with the unix
    time, and neither shape matches it.
    """
    if note.startswith("0x") and len(note) == 66:
        return note.lower()
    return note if INTENT_ID_SHAPE.fullmatch(note) else ""


ROUTERS = {
    "DF1ow4tspfHX9JwWJsAb9epbkA8hmpSEAtxXy1V27QBH": "DFlow",
    "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4": "Jupiter",
    "proVF4pMXVaYqmy4NjniPh4pqKNfMmsihgd4wdkCX3u": "proVF4…",
}
# Programs every transaction touches, which say nothing about where a swap ran.
PLUMBING = {"ComputeBudget111111111111111111111111111111", "11111111111111111111111111111111"}
PLUMBING |= {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"}
# FOMO's own program, deployed 2026-12-02: the co-signer calls it with `prepare_vault` beside the
# swap, so it sits in the transaction without running any of it.
PLUMBING |= {"6JM5ERw7bT2mAirTthqBxox82NVtT9KVVWt3M6qJtPEM"}

WSOL = "So11111111111111111111111111111111111111112"
SOL_DUST = 0.005  # rent of a token account is 0.002 SOL
KNOWN = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "2u1tszSeqZ3qBWF3uNGPFc8TzMk2tdiwknnRMWGWjGWH": "USDG",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    WSOL: "wSOL",
}


def mint_name(address):
    """A ticker when the mint is a known one, the mint itself when it is not.

    Cutting an unknown mint to a prefix here would put the short form in the sidecar too,
    and six base58 characters name no token: two mints sharing a prefix become one row and
    neither can be priced. The terminal shortens what it cannot fit; the record keeps the
    mint whole.
    """
    return "SOL" if address == "SOL" else KNOWN.get(address, address)


def classify(moved, programs, paid):
    """(kind, gave, got, note) from what the wallet's own accounts gained and lost.

    A wrapped-SOL account being closed refunds its rent, so a SOL movement smaller
    than that is dropped whenever anything else moved. `paid` wins over everything: a
    Relay deposit or an intent payment is a payment even though the wallet also gave
    an asset.
    """
    if len(moved) > 1:
        moved = [m for m in moved if m[1] not in ("SOL", WSOL) or abs(m[0]) >= SOL_DUST]
    # Largest first, by size rather than by sign, so `gave[0]` and `got[0]` are each the
    # biggest movement of their direction: the leg of the trade rather than the change
    # left over beside it. Sorting by sign puts the smallest credit first instead, and a
    # SOL change above the dust floor is then reported as the token that was bought.
    moved.sort(key=lambda m: -abs(m[0]))
    gave = [m for m in moved if m[0] < 0]
    got = [m for m in moved if m[0] > 0]
    if paid:
        return "PAY", (f"{-gave[0][0]:.6f} {mint_name(gave[0][1])}" if gave else "?"), UNNAMED, ""
    if gave and got:
        router = "+".join(ROUTERS.get(p, p[:6] + "…") for p in sorted(programs - PLUMBING)) or "?"
        return "SWAP", f"{-gave[0][0]:.6f} {mint_name(gave[0][1])}", f"{got[0][0]:.6f} {mint_name(got[0][1])}", router
    if got:
        return "IN", "", f"{got[0][0]:.6f} {mint_name(got[0][1])}", ""
    if gave:
        return "OUT", f"{-gave[0][0]:.6f} {mint_name(gave[0][1])}", "", ""
    # Nothing the wallet owns changed: it signed, but the movement was somebody else's.
    # Reported rather than dropped, so the feed cannot look complete while omitting it.
    return "OTHER", "", NOTHING_MOVED, ""


def delivered(instructions, meta):
    """The token account the transaction's last token transfer paid into, or None.

    A solver that does not hold the token owed buys it inside the payout, and every pool the
    swap runs through gains a token too. Amounts of different tokens do not compare, so the
    largest gain can be a pool's; the delivery is the transfer that comes last. A top-level
    instruction's own calls sit under its index in `innerInstructions`.
    """
    calls = {inner["index"]: inner["instructions"] for inner in meta.get("innerInstructions") or []}
    account = None
    for index, instruction in enumerate(instructions):
        for call in (instruction, *calls.get(index, [])):
            parsed = call.get("parsed")
            if call.get("programId") not in TOKEN_PROGRAMS or not isinstance(parsed, dict):
                continue
            if str(parsed.get("type")).startswith("transfer"):
                account = (parsed.get("info") or {}).get("destination")
    return account


def credited(instructions, meta, keys, solver):
    """(recipient, amount, mint) of what the payout delivered.

    The owner of the token account the last token transfer paid into. When that is nobody's
    or the solver's own, the payout is native SOL: a system transfer carrying the order id in
    a memo, straight from the solver's balance or out of wrapped SOL it has just unwrapped, so
    reading only tokens drops it without noticing. Any lamport gain counts there, however
    small: nothing but the recipient gains, and payouts of a few hundred lamports are real ones.

    Read out of a parsed transaction, for `05` and `09`; `06` applies the same rule to
    protobuf, where a transfer is raw bytes.
    """
    account = delivered(instructions, meta)

    def held(side):
        totals = {}
        for balance in meta.get(side) or []:
            key = (balance.get("owner"), balance["mint"])
            totals[key] = totals.get(key, 0) + float(balance["uiTokenAmount"]["uiAmountString"] or 0)
            if balance["accountIndex"] < len(keys) and keys[balance["accountIndex"]] == account:
                paid.add(key)
        return totals

    paid = set()
    before, after = held("preTokenBalances"), held("postTokenBalances")
    for owner, mint in paid:
        amount = after.get((owner, mint), 0) - before.get((owner, mint), 0)
        if owner and owner != solver and amount > 0:
            return owner, amount, mint
    # Read the same way as the token balances above: a payload the node serves oddly
    # yields no recipient, and the listener carries on. Subscripting here instead would
    # end the run on one transaction, and the sell leg would be gone until it was noticed.
    lamports = [
        ((post - pre) / 1e9, keys[i])
        for i, (pre, post) in enumerate(
            zip(meta.get("preBalances") or [], meta.get("postBalances") or [], strict=False)
        )
        if i < len(keys) and keys[i] != solver and post > pre
    ]
    if not lamports:
        return "", 0.0, ""
    amount, owner = max(lamports)
    return owner, amount, "SOL"


def block_subscription(account, request=1):
    """The `blockSubscribe` request for whole transactions mentioning `account`.

    `04` and `05` differ in which account they watch and in what they do with what comes
    back, and in nothing else about the subscription itself. The request is a value, so
    it lives here; opening the socket and reading from it stays in each listener, where
    what to do with a block is decided. The filter takes one account, so `05` sends one
    request per solver on the same socket, and `request` tells their replies apart.
    """
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": request,
            "method": "blockSubscribe",
            "params": [
                {"mentionsAccountOrProgram": account},
                {
                    "commitment": "confirmed",
                    "encoding": "jsonParsed",
                    "showRewards": False,
                    "transactionDetails": "full",
                    "maxSupportedTransactionVersion": TX_VERSION,
                },
            ],
        }
    )
