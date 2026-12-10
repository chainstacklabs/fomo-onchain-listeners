"""FOMO's trading volume over a window, split by the chain each trade ran on.

Every trade is counted once, on the leg that names its size in cash:

  Solana           SWAP  a trade that stayed on Solana, both sides named
  each EVM chain   PAY   cash left Solana and the token was delivered on that chain, which
                         the order id or intent id on both legs proves
                   SELL  a token swapped on that chain, proceeds handed to a route
  Hyperliquid      PERP  one side of a perps fill by a FOMO account, at its notional; a row
                         marked `?` is an account that also trades elsewhere, or one whose
                         history was not read in time, and is left out
  chain unknown    PAY   cash left Solana and the delivery was never seen, so which chain
                         ran the swap is unknown

The EVM chains are the rows of shared/evm.py's `CHAINS`, so a chain added there is counted
here without editing this script.

A crossing trade has a leg on each chain and is counted on neither twice: a buy is counted
where its cash left, a sell where its token was swapped, and the other leg of each is only
ever read to attribute it. The payout that settles a sell on Solana is not another source
of volume — it is the same sell, arriving a second later — so it is reported as a
settlement check underneath the table instead.

`chain unknown` is what the recordings cannot place: a payment whose delivery fell outside
the run, or landed on a chain the run was not listening to. A sell made on a chain the run
was not listening to is missing altogether rather than unknown: what marks a trade as
FOMO's sits on the chain the trade ran on, so its payout on Solana has nothing to match
against and `00` counts it with every other application's. Neither lands on the wrong chain.

Volume is in dollars, and a dollar figure needs a price. The only price used here is that a
stablecoin is worth a dollar. A sell through the intent route hands the native asset to the
route, so it is priced by its payout on Solana, which is USDC under the same id; one whose
payout the run did not see stays unpriced. Anything else — an amount the chain would not
decode — is counted unpriced rather than valued at a guess, and this script makes no request
to anything. Amounts are already scaled by the decimals each token reported, so
an 18-decimal stablecoin is read the same as a 6-decimal one.

Reads `scripts/runs/00_listen_fomo-*.jsonl` and nothing else: only that listener records
every chain, so only its files hold both legs of a trade. Recordings older than the `at`
field are skipped, because a row with no wall clock cannot be put in a window.

    uv run scripts/maintenance/volume.py [hours]      default 12
"""

import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

# This runs from scripts/maintenance/ but imports shared/ from scripts/, so the path goes
# on before shared/ is imported.
sys.path.insert(0, str(Path(__file__).parent.parent))

from shared.evm import CHAINS as EVM
from shared.evm import UNREAD_ORDER

RUNS = Path(__file__).parent.parent / "runs"

# A stablecoin is worth a dollar. Every other asset is counted and reported unpriced.
# USDH and USDE are collateral on Hyperliquid venues other teams run.
STABLES = {"USDC", "USDG", "USDT", "USDT0", "USDH", "USDE"}
UNPRICED = "amounts in no stablecoin — a native-asset trade, or a `?` the chain would not decode"

# The order the table reads in. The unknown row is last: it is the residue of the rest.
NAMES = {chain.code: chain.name for chain in EVM.values()}
CHAINS = ("Solana", *NAMES.values(), "Hyperliquid", "chain unknown")


def dollars(amount):
    """The dollar value of an `<amount> <symbol>` field, or None when it is not a stablecoin.

    `shared/feed.py` writes four things that are not figures — an empty string, `an unnamed
    token`, `nothing the wallet owns moved`, and a `?` for an amount the chain would not
    decode. None of them parses as a number, so all four fall out here as None.
    """
    parts = (amount or "").rsplit(" ", 1)
    if len(parts) != 2 or parts[1] not in STABLES:
        return None
    try:
        return float(parts[0])
    except ValueError:
        return None


def recorded(hours):
    """Every row of every `00` run inside the window, each trade once.

    Two runs can overlap, and a trade seen by both is one trade. `key` identifies a trade on
    its chain rather than in a run — a signature on Solana, a transaction and log index on
    an EVM chain — so `(chain, key)` is what a duplicate shares. A perps fill one run marked
    `?`, because it had not read the account yet, and another printed clean is kept clean.
    """
    since = datetime.now(UTC) - timedelta(hours=hours)
    rows, seen, files = [], {}, 0

    for path in sorted(RUNS.glob("00_listen_fomo-*.jsonl")):
        used = False
        for line in path.open():
            try:
                row = json.loads(line)
            except Exception:
                continue  # a run killed mid-write leaves one truncated line
            if not row.get("at"):
                continue  # recorded before the wall clock field existed
            if datetime.fromisoformat(row["at"]) < since:
                continue
            # Both accounts of one perps fill can be FOMO's, and each is its own row under
            # the fill's one key, so there the account is part of what a duplicate shares.
            fingerprint = (row.get("chain"), row.get("key"), row.get("who") if row.get("kind") == "PERP" else None)
            if fingerprint in seen:
                kept = rows[seen[fingerprint]]
                marked = [r.get("kind") == "PERP" and r.get("note", "").endswith("?") for r in (kept, row)]
                if marked == [True, False]:
                    # The clean copy's content, the kept copy's place in its run, so the
                    # run's span, which covered() reads, does not move.
                    rows[seen[fingerprint]] = {**row, **{k: kept[k] for k in ("run", "at", "t") if k in kept}}
                    used = True
                continue
            seen[fingerprint] = len(rows)
            rows.append(row)
            used = True
        files += used

    return rows, files


def covered(rows):
    """Seconds of the window a run was actually listening to.

    A window is not coverage. These files hold what somebody was listening to, which is
    minutes inside a window of hours, and a total read as if it covered the whole window is
    wrong by whatever the gap is. Runs are summed separately so the quiet between two of
    them is not counted as watched.
    """
    spans = {}
    for row in rows:
        at = datetime.fromisoformat(row["at"])
        first, last = spans.get(row.get("run"), (at, at))
        spans[row.get("run")] = (min(first, at), max(last, at))
    return sum((last - first).total_seconds() for first, last in spans.values())


def count(rows):
    """(volume per chain and line, what could not be priced, sells seen settling)."""

    def of_kind(chain, kind):
        return [row for row in rows if row.get("chain") == chain and row.get("kind") == kind]

    def joins(row):
        # Empty never crossed, and `?` is a lookup that failed: neither names an order.
        return row.get("order_id") not in ("", None, UNREAD_ORDER)

    def order_ids(kept):
        return {row["order_id"] for row in kept if joins(row)}

    def on_evm(kind):
        return [row for code in NAMES for row in of_kind(code, kind)]

    # Which EVM chain each delivered order landed on: the payment never says, the fill does.
    landed = {row["order_id"]: NAMES[row["chain"]] for row in on_evm("BUY") if joins(row)}
    sold = order_ids(on_evm("SELL"))  # sells FOMO's wallets made on any EVM chain
    paid_out = order_ids(of_kind("SOL", "FILL"))  # sells a solver was seen settling on Solana

    volume, missing, unlinked, unmatched = {}, Counter(), 0, 0

    def add(chain, line, value):
        row = volume.setdefault((chain, line), {"trades": 0, "usd": 0.0})
        row["trades"] += 1
        row["usd"] += value

    for row in of_kind("SOL", "SWAP"):
        value = dollars(row.get("gave")) or dollars(row.get("got"))
        if value is None:
            missing["swaps with no stablecoin side, so nothing here can price them"] += 1
            continue
        add("Solana", "trades that started and finished on Solana", value)

    # A buy with no order id never crossed: the wallet paid with cash already on that chain,
    # inside its own operation. The row names the token and not the cash spent. A buy whose
    # order id could not be read did cross, and its payment is priced under `chain unknown`.
    for row in on_evm("BUY"):
        if not row.get("order_id"):
            missing["buys paid with cash already on their EVM chain: the token is named, the cash is not"] += 1
        elif row["order_id"] == UNREAD_ORDER:
            unlinked += 1

    # A payment names its size and never its token. The buy on the other chain names the
    # token and never a price, so the amount is read here and the chain is read there.
    for row in of_kind("SOL", "PAY"):
        value = dollars(row.get("gave"))
        if value is None:
            missing[UNPRICED] += 1
        elif row.get("order_id") in landed:
            add(landed[row["order_id"]], "buys — paid for on Solana, token delivered here", value)
        else:
            add("chain unknown", "payments whose delivery was not matched: a buy, or cash leaving FOMO", value)

    # A sell is readable end to end on its EVM chain: the token left the wallet and the
    # proceeds went into a route in the same transaction. Relay's proceeds are the chain's
    # cash, which is the sell's size a second before the route takes its cut. The intent
    # route's are the native asset, which nothing here prices, so such a sell is priced by
    # its payout on Solana instead: USDC, carrying the same id, after the cut.
    received = {row["order_id"]: dollars(row.get("got")) for row in of_kind("SOL", "FILL")}
    for row in on_evm("SELL"):
        value = dollars(row.get("got"))
        if value is None and row.get("order_id") in sold:
            value = received.get(row["order_id"])
        if value is None:
            missing[UNPRICED] += 1
            continue
        add(NAMES[row["chain"]], "sells — token swapped here, cash paid back to Solana", value)

    # Cash deposited into Relay on an EVM chain is one of two things. Paid out on Solana as
    # cash, it is money moving to where FOMO keeps the balance: no trade, so no volume, and
    # counted beside the table. Delivered as a token on another EVM chain, it is a buy there.
    moved = 0
    for row in on_evm("PAY"):
        value = dollars(row.get("gave"))
        if row.get("order_id") in paid_out:
            moved += 1
        elif value is None:
            missing[UNPRICED] += 1
        elif row.get("order_id") in landed:
            add(landed[row["order_id"]], "buys — paid for on another EVM chain, token delivered here", value)
        else:
            # Most cash deposited on an EVM chain is moving to Solana, so one whose other leg
            # was not matched is counted, never folded into volume at a guess.
            unmatched += 1

    # A perp fill is a trade where it happened, both sides named; its notional is its size.
    # The cash side is whichever one names a stablecoin. A row marked `?` belongs to an
    # account that mostly trades elsewhere, so it is counted beside the table, not in it.
    for row in of_kind("HL", "PERP"):
        value = dollars(row.get("gave")) or dollars(row.get("got"))
        if row.get("note", "").endswith("?"):
            missing["perps fills marked ?: the account also trades elsewhere, or was not read in time"] += 1
        elif value is None:
            missing[UNPRICED] += 1
        else:
            add("Hyperliquid", "perps fills, each FOMO side at its notional", value)
    # Margin moving in and out of Hyperliquid is cash moving, not a trade.
    moved_hl = len(of_kind("HL", "IN")) + len(of_kind("HL", "OUT"))

    # What Relay and the solver keep, read off the two ends of the same sells rather than
    # quoted from anywhere: what went into the depository against what came out on Solana.
    deposited = {row["order_id"]: dollars(row.get("got")) for row in on_evm("SELL")}
    into, out = 0.0, 0.0
    for order in sold & paid_out:
        before, after = deposited.get(order), received.get(order)
        if before and after:
            into, out = into + before, out + after
    kept = (into - out) / into if into else None

    return volume, missing, len(sold & paid_out), len(sold), kept, moved, unlinked, unmatched, moved_hl


def by_chain(volume, chain):
    """The lines belonging to one chain, keyed by their label."""
    return {line: row for (where, line), row in volume.items() if where == chain}


def main():
    hours = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
    rows, files = recorded(hours)
    opened = (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%SZ")
    print(f"window   last {hours:g} h, from {opened} to now")
    print(f"source   {files} recorded run(s) of 00_listen_fomo, {len(rows)} rows")

    if not rows:
        print("\nNothing recorded in that window. Run `uv run scripts/00_listen_fomo.py 300` and try again.")
        return
    print(f"covered  {covered(rows) / 60:.1f} min of it was recorded — these totals are of that, not of the window")

    volume, missing, settled, sells, kept, moved, unlinked, unmatched, moved_hl = count(rows)
    total = sum(row["usd"] for row in volume.values())
    trades = sum(row["trades"] for row in volume.values())

    print(f"\n{'FOMO VOLUME BY CHAIN':<40}{'trades':>10}{'volume':>16}{'share':>8}")
    for chain in CHAINS:
        lines = by_chain(volume, chain)
        if not lines:
            continue
        here = sum(row["usd"] for row in lines.values())
        share = here / total * 100 if total else 0.0
        trades_here = sum(row["trades"] for row in lines.values())
        print(f"  {chain:<38}{trades_here:>10}{'$' + format(here, ',.0f'):>16}{share:6.0f}%")
    print(f"  {'TOTAL':<38}{trades:>10}{'$' + format(total, ',.0f'):>16}")

    # The same numbers again, in words, for a reader who has not seen the listeners. The
    # chain is named once and its lines hang under it.
    print("\nWhat each row is made of")
    for chain in CHAINS:
        lines = by_chain(volume, chain)
        name = chain
        for line, row in sorted(lines.items(), key=lambda item: -item[1]["usd"]):
            print(f"  {name:<18}{row['trades']:>6}  {line}")
            name = ""

    print("\nA trade that crosses chains is counted once, on the chain its swap ran on, so no")
    print("dollar above is counted twice. `chain unknown` is FOMO payments whose delivery was not")
    print("matched — a buy outside the run, on a chain switched off or on one no listener reads, or a")
    print("withdrawal — so that row is a ceiling and every chain above it a floor.")

    cut = f", Relay's for {kept * 100:.2f}% less than they deposited" if kept else ""
    print(f"\n{settled} of {sells} sells were also seen being paid out on Solana{cut}.")
    if moved:
        print(f"{moved} payments on EVM chains were cash moving to Solana, paid out there as cash: not volume.")
    if unmatched:
        print(f"{unmatched} payments on EVM chains had no other leg in the run: cash moving, or a buy. Not volume.")
    if moved_hl:
        print(f"{moved_hl} deposits into and withdrawals from Hyperliquid were margin moving: not volume.")
    if unlinked:
        print(f"{unlinked} buys on EVM chains had an unreadable order id, so no payment could be matched to them.")
    if missing:
        print("\nNot priced, and so not in the totals above:")
        for label, n in missing.most_common():
            print(f"  {n:>6}  {label}")
    print("\nHow each number is read off the chains: docs/06-dataset.md (Counting volume).")


if __name__ == "__main__":
    main()
