# scripts/

## Script conventions

Every file in `scripts/` follows the same shape — match it:

- `NN_short_name.py` at the top level, numbered by what you reach for first: the combined
  listener, then the per-transport ones, then the tools that explain one trade or one wallet.
  Renumber when that order changes, and fix the usage line in the docstring along with the
  references in `README.md` and `docs/`. Scripts under `maintenance/` carry no number.
- Module docstring: one line on what it answers, then the usage line.
- `load_dotenv()`, then one client built straight from an env var. No config layer.
- Arguments are `sys.argv` positionals with inline defaults. No argparse.
- Output is `print`. No logging, no return values anyone parses. A listener also records every
  trade in full to `runs/<script>-<time>.jsonl` through `shared/feed.py`; nothing else writes a
  file. `runs/` is gitignored down to its `.gitkeep`.
- Every endpoint a script needs is read through `shared/env.py` and checked before use, so a
  missing one exits with the variable's name rather than a `KeyError`. Nothing is substituted.
- **A listener that loses its subscription stops.** It does not poll to cover the gap and does not
  drain an empty queue until the deadline, either of which ends in a summary that reads like a
  quiet chain rather than a socket that died. The exception propagates; `00` reports which
  transport stopped and carries on with the rest.
- **Nothing is substituted for a value that could not be read, either.** A token whose `decimals()`
  did not answer is printed unscaled and marked `?`, never divided by a guessed 18: a wrong number
  that looks right is worse than an obviously missing one, and the failure is counted.

Subdirectories, so that the numbered files at the top level of `scripts/` are the whole of what
somebody watching FOMO has to read:

- `shared/` — modules the scripts import rather than run:
  - `env.py` — `endpoint("NAME")` returns it or exits naming it; `optional("NAME")` for the
    callers that decide for themselves, which is how a listener reading its endpoint at module
    level stays safe to import.
  - `cli.py` — `run(name, listen)` is how a listener is started from the command line: it parses
    the duration and the wallets, requires the endpoints, prints the line the run opens with, and
    prints the tally on the way out even when the transport raised. `wallet_shaped()` is here too,
    because `00` validates the same arguments.

  A constant or a pure function used by two scripts belongs here, and that includes the decoding
  rules — everything that reads one EVM log has one home in `shared/evm.py`. Fetching does not:
  `01` asks for one thing at a time as events arrive and `02` batches a whole sweep, so their `rpc`
  and their lookups stay separate on purpose.
- `maintenance/` — scripts that check this repository, or measure the market around it, rather
  than read FOMO's own flow. Unnumbered, run the same way as the rest, and none of them is
  needed to run a listener:
  - `compare_listeners.py` — the FOMO-keyed transports at once on one event loop, all of them or
    the ones named, reporting coverage and lag against the others on the same chain. Imports them
    through `transports.py` rather than copying them. The payout pair stays out: it groups by
    chain, and the two Solana subjects would each be charged for rows the other was never
    subscribed to.

  Each one puts `scripts/` on `sys.path` before importing `shared/`. Ruff allows a bare
  `sys.path.insert(...)` ahead of the imports, so none of them needs a `noqa: E402` — compute
  anything before that line and E402 starts firing again. `registry.json` and
  `wallets.local.json` both live here, beside the only scripts that open them; `runs/` stays in
  `scripts/`, because every listener writes it.
- `runs/` — what the listeners record, one JSONL file per run. Gitignored down to its `.gitkeep`.
- `geyser/` — the vendored Yellowstone protobuf stubs `03` and `06` need. Generated, not edited.

## What the listeners share

`00_listen_fomo.py` imports all eight listeners rather than copying them — `01` through `08` — and
`maintenance/compare_listeners.py` imports the ones that carry FOMO's own trades and have a second
pipe to be compared with, which leaves out `07`. Those are the only imports of one script by
another.

That makes `01` through `08` the single home of each transport's decoding, so a rule changes in one
file and is tested in one file. Each of them exposes:

```python
async def listen(deadline, watched, emit, counts)
```

`01` and `02` also take `chain`, a key of `CHAINS`, and `claimed`, a test on an order id;
`shared/transports.py`'s `listener(name)` binds the chain, so every caller starts every transport
with the same four arguments.

- `deadline` is an absolute `time.time()` value.
- `watched` is a set of wallet addresses, empty for all of them.
- `emit(trade)` is called once per trade with a `Trade`, a NamedTuple, so a new field costs nothing
  at the call sites. `feed.start()` returns the printer `cli.run()` passes; `00` wraps it to name
  the chain and to hang a join on the row below, and `compare_listeners` passes one of its own that
  records arrival times instead of printing.
- `Trade.key` identifies one trade across transports: the signature on Solana, and **transaction
  hash plus log index** on an EVM chain, because one `handleOps` bundle carries several users and
  the hash alone merges their trades.
- `Trade.order_id` is the Relay order id when the trade has one. It is the same value on both
  of a trade's chains, so holding Solana payments by it and matching the last word of each EVM
  fill joins the two legs with no third party. `00_listen_fomo.py` does that live, and passes the
  ids it holds to the EVM listeners as `claimed`, so a delivery to a plain address — a wallet
  that has never operated on that chain — is still reported.
- `Trade.app` is the application behind the wallet, read from its EIP-7702 implementation. FOMO is
  one of several tenants of Relay, so that value is the filter as well as the label: a listener
  emits the wallets carrying FOMO's delegation and nobody else's. On BNB Smart Chain, Base,
  Ethereum, Monad and Ink other applications share the delegation, and a deposit from an operation a
  paymaster paid for is theirs: it is counted, never emitted.
- `kind` is `BUY`, `SELL`, `PAY`, `SWAP`, `FILL`, `PERP`, `IN`, `OUT`, or `OTHER`. `OTHER` means
  this transport received the trade but cannot classify it, which is not the same as disagreeing
  about it; `maintenance/compare_listeners.py` counts it as seen and leaves it out of the disagreement
  tally. **A listener must never silently drop a transaction it received.** Doing so makes the
  feed look complete when it is not, and makes the transport look lossy when the endpoint is fine.

`shared/feed.py` is imported by every listener. It owns the header, the column key, the row, the
colour, the burst separators and the JSONL sidecar, and it decodes nothing — a listener hands it a
`Trade` and it formats and records that. Widths are fixed once per run from the terminal size, so a
row always wraps at the same place if it wraps at all. `feed.amount()` and `feed.short()` are
public because `00` builds a join line out of the same pieces. Change a column there and all eight
listeners change together.

Because they are imported, `01` through `08` keep their entry point behind
`if __name__ == "__main__":`, and so does `compare_listeners`. Scripts `09` through `11` and the
rest of `maintenance/` are never imported and run at module level.

## How a listener is laid out

`01` and `02` read the same flow and are laid out the same way, so either can be read top to
bottom and any one step lifted out of it:

- module level, no network and no state — the pure steps.
- module level, one call each — the lookups. Each takes the cache it should remember its answer in
  rather than closing over one, so none of them holds state and any of them can be called on its
  own.
- inside `listen()` — the transport, and nothing else: what to subscribe to, and when a log has
  enough of its transaction to be decoded. `01` holds fills and deposits until a later block
  arrives; `02` sweeps a block range per head. Both wire the steps above into named functions
  that turn one log into one `Trade` — `02` names its sweep's phases too, so `handle()` reads as
  the round trips and decoding passes it is.

A step that needs no network and no run state goes to `shared/evm.py` instead, where the other
EVM scripts can reach it.

`05` and `06` read a subject FOMO does not sign: the payout solvers, Relay's and the intent
route's, whose transfers no filter on FOMO can see. Their rows cannot be attributed to FOMO on their
own — `00` names a payout only when its id matches a sell it already saw. They reach those solvers
over the same two pipes `03` and `04` reach the co-signer over; what differs is the wire, and `06`'s
docstring names the four facts a Geyser update states differently.

`07` and `08` read Hyperliquid, which streams only from its own public WebSocket, so the one
endpoint they take from `.env` is an info node for the lookups, and the stream they subscribe to is
recorded as `Transport.stream` for the line a listener opens with. Each has one pipe. `07` hears
every trade on every market and keeps the sides of accounts that approved FOMO's builder; `08`
hears Relay's accounts there and keeps the transfers to and from those same accounts. What
neither may print — a market's replay of its recent trades, a TWAP slice, Relay's own transfers —
is counted. Both raise on 45 seconds without a message, since the feed has no replay to recover
from. `shared/hyperliquid.py` holds their constants and pure rules.

## Before calling a script done

- `uvx ruff check scripts/` and `uvx ruff format scripts/`, both clean. `.github/workflows/lint.yml`
  runs the same two on every pull request and every push to `main`, against the pinned ruff in
  that file — bump both together, since a formatter release can reflow code nobody touched.
- No unused imports, no dead code, no leftover helper nobody calls, and no `noqa` that has stopped
  suppressing anything. Blind `except` is allowed on purpose, because an odd token or a flaky RPC
  call must degrade to a printed "?" rather than kill a listener mid-run.
- Run it against a live endpoint and read the output, rather than trusting that it parses. For a
  listener, check that the `runs/*.jsonl` row count matches the summary tally, and that piping it
  through `cat` leaves no escape codes behind.
- `uv run scripts/maintenance/verify_registry.py` after touching `maintenance/registry.json`.
- `uv run scripts/maintenance/compare_listeners.py 60` after touching any listener: it decodes
  through the same `listen()` the standalone scripts use, so a disagreement it reports is a real
  one.
