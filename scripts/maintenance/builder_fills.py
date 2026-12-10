"""What did FOMO's perps do on a day, by Hyperliquid's own count, and did a recording miss any of it?

Hyperliquid publishes one file per builder per UTC day: every fill that paid the builder a fee,
with the account, the market, the side, the price, the size and the fee. It is the protocol's
record of what went through FOMO, not a sample, and it is published a day or more after the day
closes. This reads it for FOMO's builder.

Given days, it totals each one: fills, notional per collateral, FOMO's fees, accounts, how much
was resting orders rather than crossing ones, the busiest markets, and how much of the day
belonged to its single largest account.

Given `check` and a recording from 07 or 00, it holds the recording's PERP rows against the
files for the days the run covered, and reports both directions: rows the file confirms paid
FOMO's builder, rows it does not, and fills in the file inside the run's window that the run
never printed. A run started with wallets is checked with the same wallets, so the fills it was
never asked for are not counted as missed. A row the file does not confirm is a FOMO account's
trade placed elsewhere, or a liquidation; one the run never printed is a hole in the recording.
The file gives times to the second and no trade id, so a row is matched on account, market,
side, size and second.

The files are lz4 frames, decoded here in plain Python rather than through another dependency.

Reference: docs/08-perps.md (Checking a run).

    uv run scripts/maintenance/builder_fills.py [YYYYMMDD ...]           default the latest day published
    uv run scripts/maintenance/builder_fills.py check scripts/runs/<run>.jsonl [wallet ...]
"""

import csv
import io
import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))

from shared.hyperliquid import BUILDER_FILLS, FOMO_BUILDER

FRAME = 0x184D2204
# Seconds a listener spends reading the market list and subscribing before it hears a trade.
STARTUP = 30


def block(source, out):
    """Decode one lz4 block onto the end of `out`: literals, then a copy from what came before."""
    i = 0
    while i < len(source):
        token = source[i]
        i += 1
        length = token >> 4
        if length == 15:
            while True:
                more = source[i]
                i += 1
                length += more
                if more != 255:
                    break
        out += source[i : i + length]
        i += length
        if i >= len(source):
            return
        offset = source[i] | source[i + 1] << 8
        i += 2
        length = token & 15
        if length == 15:
            while True:
                more = source[i]
                i += 1
                length += more
                if more != 255:
                    break
        start = len(out) - offset
        for k in range(length + 4):  # a copy may overlap what it is writing
            out.append(out[start + k])


def unframe(data):
    """The bytes inside an lz4 frame, block by block, checksums skipped."""
    out, i = bytearray(), 0
    while i < len(data):
        if int.from_bytes(data[i : i + 4], "little") != FRAME:
            raise ValueError("not an lz4 frame")
        flags = data[i + 4]
        i += 7 + (8 if flags & 8 else 0) + (4 if flags & 1 else 0)
        while size := int.from_bytes(data[i : i + 4], "little"):
            i += 4
            stored, size = size & 0x80000000, size & 0x7FFFFFFF
            if stored:
                out += data[i : i + size]
            else:
                block(data[i : i + size], out)
            i += size + (4 if flags & 16 else 0)
        i += 4 + (4 if flags & 4 else 0)
    return bytes(out)


def fills(day):
    """Every fill FOMO's builder was paid for on `day`, or None while it is not published."""
    response = requests.get(f"{BUILDER_FILLS}/{FOMO_BUILDER}/{day}.csv.lz4", timeout=120)
    if response.status_code in (403, 404):
        return None
    response.raise_for_status()
    return list(csv.DictReader(io.StringIO(unframe(response.content).decode())))


def notional(fill):
    return float(fill["px"]) * float(fill["sz"])


def latest():
    """The most recent day whose file is out, looking back four days."""
    for back in range(1, 5):
        day = f"{datetime.now(UTC) - timedelta(days=back):%Y%m%d}"
        if (found := fills(day)) is not None:
            return day, found
    sys.exit("no builder file published in the last four days")


def total(day, rows):
    """Print one day."""
    if not rows:
        print(f"{day}  0 fills")
        return
    volume = sum(map(notional, rows))
    accounts = Counter()
    markets = Counter()
    for fill in rows:
        accounts[fill["user"]] += notional(fill)
        markets[fill["coin"]] += notional(fill)
    resting = sum(notional(f) for f in rows if f["crossed"] == "false")
    fees = sum(float(f["builder_fee"]) for f in rows)
    top, most = accounts.most_common(1)[0]
    print(f"{day}  {len(rows):,} fills, {volume:,.0f} notional, {fees:,.0f} in fees, {len(accounts):,} accounts")
    print(f"          {resting / volume:.1%} of it resting orders, the largest account {most / volume:.1%} ({top})")
    print("          " + ", ".join(f"{coin} {value / volume:.0%}" for coin, value in markets.most_common(5)))


def side_of(row):
    """(coin, side, size) out of a PERP row: the contract is what was given on a sell."""
    contract = row["gave"] if row["gave"].split(" ", 1)[1] == row["note"].removesuffix(" ?") else row["got"]
    size, coin = contract.split(" ", 1)
    return coin, "Ask" if contract == row["gave"] else "Bid", float(size)


def check(path, wallets):
    """Hold one recording against the files for the days it covers, for `wallets` or every account."""
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    rows = [r for r in rows if r.get("chain") == "HL" and r["kind"] == "PERP"]
    if not rows:
        sys.exit(f"no PERP rows in {path}")
    # The run began when its feed did. Where it stopped hearing is not recorded, and a row can
    # print after that, so the window ends at the last fill a row names: a quiet tail after it
    # goes unchecked rather than reported as missed.
    began = datetime.fromisoformat(rows[0]["at"]).timestamp() - rows[0]["t"]
    ended = max(int(row["where"].removeprefix("ms ")) for row in rows) / 1000
    first, last = (datetime.fromtimestamp(t, UTC).date() for t in (began, ended))
    days = [f"{first + timedelta(days=n):%Y%m%d}" for n in range((last - first).days + 1)]
    published = {}
    for day in days:
        if (found := fills(day)) is None:
            sys.exit(f"the builder file for {day} is not published yet; it comes a day or more after the day ends")
        published[day] = found

    def key(account, coin, side, size, second):
        return account.lower(), coin, side, round(size, 8), second

    # Every fill in the files can confirm a row. Only the ones inside the window can be missed.
    # It starts STARTUP s late, because a listener reads the market list and subscribes before
    # it hears anything, and ends 5 s early, since a fill that late may not have printed yet.
    paid, window = Counter(), []
    for found in published.values():
        for fill in found:
            if wallets and fill["user"].lower() not in wallets:
                continue
            second = int(datetime.fromisoformat(fill["time"].replace("Z", "+00:00")).timestamp())
            k = key(fill["user"], fill["coin"], fill["side"], float(fill["sz"]), second)
            paid[k] += 1
            if began + STARTUP <= second <= ended - 5:
                window.append((k, fill))

    confirmed = Counter()
    for row in rows:
        second = int(row["where"].removeprefix("ms ")) // 1000
        coin, side, size = side_of(row)
        hits = [key(row["who"], coin, side, size, s) for s in (second, second - 1, second + 1)]
        match = next((k for k in hits if paid[k]), None)
        label = "confirmed" if match else "not in the file"
        confirmed[f"{label}{', marked ?' if row['note'].endswith('?') else ''}"] += 1
        if match:
            paid[match] -= 1
    # What is left in `paid` is fills the file holds and no row claimed.
    missed = []
    for k, fill in window:
        if paid[k] > 0:
            paid[k] -= 1
            missed.append(fill)

    checked = int(ended - began - STARTUP - 5)
    span = f"window {checked} s" if checked > 0 else "window empty: the run is shorter than its allowances"
    print(f"{path}\n{len(rows)} PERP rows against {', '.join(days)}, {span}")
    for label, n in confirmed.most_common():
        print(f"  {n:>6}  {label}")
    volume = sum(notional(f) for _, f in window)
    lost = sum(map(notional, missed))
    print(f"  {len(missed):>6}  fills in the file inside the window that the run never printed")
    print(f"          {lost:,.0f} of {volume:,.0f} notional, {lost / volume if volume else 0:.2%}")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if arguments[:1] == ["check"]:
        if len(arguments) < 2:
            sys.exit("check takes one recording, and the wallets the run was started with if any")
        check(arguments[1], {wallet.lower() for wallet in arguments[2:]})
    elif arguments:
        for day in arguments:
            if (found := fills(day)) is None:
                print(f"{day}  not published")
                continue
            total(day, found)
    else:
        total(*latest())
