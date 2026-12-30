"""Is registry.json still true? Run this before you trust anything built on it.

Every address, event topic and token decimal in the repo comes from that one file, and
chains move: contracts get replaced, venues go quiet, a token turns out to have different
decimals than assumed. Nothing in the scripts or the docs notices on its own — a listener
keyed on a dead address simply goes silent and looks like a quiet market.

This re-reads the registry's contracts, venues, event topics and token decimals against
the live chain and prints PASS or FAIL per claim: the account, intent and aggregation
contracts still have code — Relay's and the intent route's both — the EOAs among them are
still EOAs, every venue factory and the V4 pool manager and both non-AMM venues are alive,
USDG really is 6 decimals, each registered event still fires, and the wallet fingerprint
still separates a FOMO wallet from a lookalike and still matches the one shared/evm.py hands
the listeners. Then every other EVM chain in shared/evm.py's table whose endpoint is set:
the right chain id, blocks as far apart as shared/evm.py says, the shared contracts present,
the intent route where `evmChains` says it is deployed and nowhere else, and its cash at the
symbol and scale `evmChains` records. The market survey
and offchain sections are descriptive and are not checked. Set SOLANA_MAINNET_HTTPS and the
Solana entries are checked too: the co-signer is still busy, every router FOMO uses
is still an executable program, and both routes' solvers are still paying out with memos. Set
HYPERLIQUID_MAINNET_INFO and so are Hyperliquid's: the referral code still belongs to FOMO's
referrer, the accounts it referred most still approve the builder at the recorded cap, an order
of theirs still names the builder at a fee inside that cap, the builder has been paid fees, and
Relay's solver and collector still move cash in and out. With or without either endpoint,
Relay publishes its solvers per chain, and the ones the payout and margin listeners read
must be exactly that list, on Solana and on Hyperliquid alike.

A failure means the registry is stale, not that the chain is broken. Fix the file, using
event_inventory.py to find what replaced the missing piece.

Needs KNOWN_FOMO_WALLET in .env as well as the endpoints, because the fingerprint claim is
only testable against a wallet known to carry it.

Reference: docs/07-addresses.md.

    uv run scripts/maintenance/verify_registry.py
"""

import json
import sys
import time
from pathlib import Path

import requests
from web3 import Web3

# This runs from scripts/maintenance/ but imports shared/ from scripts/, so the path goes
# on before shared/ is imported. registry.json is beside this file.
sys.path.insert(0, str(Path(__file__).parent.parent))

from shared import env
from shared.evm import CHAINS, DEPOSITORY, ENTRYPOINT, EXECUTORS, FOMO_CODE, FOMO_IMPLEMENTATION, ROUTERS
from shared.hyperliquid import (
    APPROVAL_CAP,
    EXPLORER,
    FEE_TENTHS_BP,
    FOMO_BUILDER,
    NO_TRANSACTION,
    PERP_DEXS,
    PUBLIC_INFO,
    REFERRAL_CODE,
    REFERRER,
    RELAY_COLLECTOR,
    RELAY_SOLVER,
    RELAY_SOLVERS,
    SPOT_META,
    approval,
    collateral,
    listed,
    market_meta,
    venues,
)
from shared.solana import MEMO_PROGRAMS, TX_VERSION
from shared.solana import RELAY_SOLVERS as SOLANA_SOLVERS

w3 = Web3(Web3.HTTPProvider(env.endpoint("ROBINHOOD_MAINNET_HTTPS")))
# Read up front, so a missing variable stops the run before it prints half a report.
KNOWN_FOMO = env.endpoint("KNOWN_FOMO_WALLET")
SOLANA = env.optional("SOLANA_MAINNET_HTTPS")
HYPERLIQUID = env.optional("HYPERLIQUID_MAINNET_INFO")
reg = json.loads((Path(__file__).parent / "registry.json").read_text())
# Relay publishes the solvers it pays out from, per chain, at a keyless endpoint. A solver the
# listeners do not read is a payout they never see, so the list is compared, not trusted.
RELAY_CHAINS = "https://api.relay.link/chains"
RELAY_SOLANA, RELAY_HYPERLIQUID = 792703809, 1337  # Relay's ids for the two chains


def relay_solvers(chain_id):
    """The solver addresses Relay lists for one chain, lowercased when they are 0x addresses."""
    chains = requests.get(RELAY_CHAINS, timeout=30).json()["chains"]
    solvers = next((c.get("solverAddresses") or [] for c in chains if c["id"] == chain_id), [])
    return {a.lower() if a.startswith("0x") else a for a in solvers}


ok = bad = 0


def check(label, condition, detail=""):
    global ok, bad
    if condition:
        ok += 1
        print(f"  PASS  {label}")
    else:
        bad += 1
        print(f"  FAIL  {label}  {detail}")


print(f"chain id {w3.eth.chain_id}, head {w3.eth.block_number}\n")

print("-- contracts have code --")
for group in ("accountLayer", "intentLayer", "aggregationLayer"):
    for name, e in reg[group].items():
        if not isinstance(e, dict) or "address" not in e:
            continue
        size = len(w3.eth.get_code(Web3.to_checksum_address(e["address"])))
        expect_eoa = "EOA" in e.get("what", "")
        check(
            f"{group}.{name} {'is EOA' if expect_eoa else 'has code'}",
            (size == 0) if expect_eoa else (size > 0),
            f"codesize={size}",
        )

print("\n-- venues --")
for f in reg["venues"]["factories"]:
    size = len(w3.eth.get_code(Web3.to_checksum_address(f["address"])))
    check(f"factory {f['address'][:12]}… has code", size > 0, f"codesize={size}")
# The V4 pool manager and the two non-AMM venues carry real FOMO flow and are named in
# the address book, so they belong in the check rather than only in the file.
manager = reg["venues"]["uniswapV4PoolManager"]["address"]
size = len(w3.eth.get_code(Web3.to_checksum_address(manager)))
check("uniswapV4PoolManager has code", size > 0, f"codesize={size}")
for address, entry in reg["venues"]["nonUniswapVenues"].items():
    if address.startswith("_"):
        continue
    size = len(w3.eth.get_code(Web3.to_checksum_address(address)))
    check(f"non-AMM venue {address[:12]}… has code", size > 0, f"codesize={size}")
    check(
        f"non-AMM venue {address[:12]}… codesize still {entry['codesize']}",
        size == entry["codesize"],
        f"chain says {size}",
    )

print("\n-- token decimals --")
abi = [
    {"name": "decimals", "type": "function", "inputs": [], "outputs": [{"type": "uint8"}], "stateMutability": "view"}
]
for sym in ("USDG", "WETH"):
    t = reg["tokens"][sym]
    live = w3.eth.contract(address=Web3.to_checksum_address(t["address"]), abi=abi).functions.decimals().call()
    check(f"{sym} decimals == {t['decimals']}", live == t["decimals"], f"chain says {live}")
for t in reg["tokens"]["lookalikes_DO_NOT_TRADE"]:
    live = w3.eth.contract(address=Web3.to_checksum_address(t["address"]), abi=abi).functions.decimals().call()
    check(f"lookalike {t['symbol']} decimals == {t['decimals']}", live == t["decimals"], f"chain says {live}")

print("\n-- every topic is the keccak of the signature recorded beside it --")
# A recorded topic and a recorded signature can disagree, and nothing else notices: the
# listeners match on the topic and never hash the ABI, so a wrong signature stays correct
# in every run and burns whoever derives their own filter from this file.
signatures = {t: m["abi"] for t, m in reg["events"].items() if isinstance(m, dict) and "abi" in m}
signatures |= {t: v.split(" - ")[0] for t, v in reg["venues"]["swapEventShapes"].items()}
for topic, abi in signatures.items():
    computed = w3.keccak(text=abi).hex()
    computed = computed if computed.startswith("0x") else "0x" + computed
    check(f"{abi[:52]}", computed == topic, f"hashes to {computed[:18]}…")

print("\n-- every registered event actually fires --")
contracts = {"entryPoint": reg["accountLayer"]["entryPoint"]} | {
    name: reg["intentLayer"][name]
    for name in ("relayDepository", "relayRouter", "relayExecutor", "relayRouterV1", "relayExecutorV1", "intentRoute")
}
# Some events fire every few blocks and some a few times an hour, so a fixed window reports
# the rare ones as gone. The search walks back one chunk at a time, small enough for a
# load-balanced endpoint to answer whole, and stops at the first occurrence.
CHUNK, CHUNKS = 3000, 100
head = w3.eth.block_number
for topic, meta in reg["events"].items():
    if topic.startswith("_"):
        continue
    at = meta["at"].split(",")[0].strip()
    if at not in contracts:
        # Two different reasons to skip, and calling both "any-address" hides one: an
        # event recorded against another chain is not checkable here at all, while a
        # Transfer has no single address to look it up at.
        why = f"on {meta['chain']}, not this chain" if meta.get("chain") else "any-address event"
        print(f"  SKIP  {(meta.get('abi') or meta.get('label', '?'))[:44]} ({why})")
        continue
    address = Web3.to_checksum_address(contracts[at]["address"])
    found = False
    for k in range(CHUNKS):
        window = {"fromBlock": head - (k + 1) * CHUNK + 1, "toBlock": head - k * CHUNK}
        if w3.eth.get_logs(window | {"address": address, "topics": [topic]}):
            found = True
            break
    name = meta.get("abi") or meta.get("label", "?")
    check(f"{at}: {name[:46]}", found, f"no occurrences in {CHUNK * CHUNKS} blocks")

print("\n-- FOMO wallet fingerprint discriminates --")
recorded = reg["accountLayer"]["fomoWalletFingerprint"]["test"].split("== ")[1]
fp = bytes.fromhex(recorded.removeprefix("0x"))
# The listeners test wallets against shared/evm.py, not against this file. If the
# two drift apart every listener silently stops recognising a FOMO wallet, so the drift
# is worth a check of its own.
check(f"shared/evm.py agrees with the recorded fingerprint {recorded[:14]}…", recorded == FOMO_CODE)
check("a known FOMO wallet matches the fingerprint", w3.eth.get_code(Web3.to_checksum_address(KNOWN_FOMO)) == fp)
duster = "0x3F48ad1d49643ED1FCec16cc44Bd6bE8Dbfe48eE"
check("duster wallet does NOT match", w3.eth.get_code(Web3.to_checksum_address(duster)) != fp)

print("\n-- every EVM chain FOMO trades on --")
# Robinhood Chain is checked in depth above; every chain in shared/evm.py's table gets the
# claims its listener relies on: the right chain behind the endpoint, the contracts at the
# addresses written once for all of them, and its cash at the scale the registry records.
erc20 = [
    {"name": name, "type": "function", "inputs": [], "outputs": [{"type": kind}], "stateMutability": "view"}
    for name, kind in (("symbol", "string"), ("decimals", "uint8"))
]
shared_contracts = {"EntryPoint v0.8": ENTRYPOINT, "Simple7702Account": "0x" + FOMO_IMPLEMENTATION}
shared_contracts |= {"Relay depository": DEPOSITORY}
shared_contracts |= {f"Relay router {r[:8]}…": r for r in ROUTERS} | {f"Relay executor {e[:8]}…": e for e in EXECUTORS}
for network, chain in CHAINS.items():
    recorded = reg["evmChains"].get(network)
    check(f"{network}: registry.json has a row for it", recorded is not None)
    if not recorded:
        continue
    check(
        f"{network}: shared/evm.py's cash agrees with the registry",
        sorted(chain.cash) == sorted(c["address"] for c in recorded["cash"]),
    )
    url = env.optional(f"{chain.variable}_MAINNET_HTTPS")
    if not url:
        print(f"  SKIP  {network}: set {chain.variable}_MAINNET_HTTPS to check it against the chain")
        continue
    here = Web3(Web3.HTTPProvider(url))
    check(f"{network}: endpoint is chain {chain.chain_id}", here.eth.chain_id == chain.chain_id == recorded["chainId"])
    # The block time turns minutes into blocks for 07's lookback and sets how long 02 waits on
    # a quiet socket. Chains change it: Base went from 2 s to 0.2 s on 2026-11-05. Read raw,
    # because web3 refuses to parse a BNB Smart Chain header's oversized extraData.
    # The newest block is read once, whole: a load-balanced endpoint asked for it again by
    # number can land on a backend that has not reached it yet.
    latest = here.provider.make_request("eth_getBlockByNumber", ["latest", False])["result"]
    earlier = here.provider.make_request("eth_getBlockByNumber", [hex(int(latest["number"], 16) - 1000), False])
    measured = (int(latest["timestamp"], 16) - int(earlier["result"]["timestamp"], 16)) / 1000
    # A factor of 1.5 either way: BNB Smart Chain ran a quarter slow for an hour on 2026-12-03,
    # which is weather, while a changed block time moves it by far more. A chain that makes
    # blocks on demand has only a shortest gap to hold it to: Elysium averaged 0.16 to 0.34 s
    # over different windows on 2026-12-30.
    slowest = float("inf") if chain.on_demand else chain.block_seconds * 1.5
    check(
        f"{network}: blocks are {chain.block_seconds} s apart{' at the closest' if chain.on_demand else ''}",
        chain.block_seconds / 1.5 <= measured <= slowest,
        f"chain says {measured:.3f} s",
    )
    for name, address in shared_contracts.items():
        size = len(here.eth.get_code(Web3.to_checksum_address(address)))
        check(f"{network}: {name} has code", size > 0, f"codesize={size}")
    # The intent route is deployed on some of these chains and not others, and a chain the
    # registry says has it is a chain whose listeners read its events.
    # A chain where it appears unrecorded is one whose intent-route trades nobody reads.
    size = len(here.eth.get_code(Web3.to_checksum_address(reg["intentLayer"]["intentRoute"]["address"])))
    if recorded.get("intentRoute"):
        check(f"{network}: intent route has code", size > 0, f"codesize={size}")
    else:
        check(f"{network}: intent route is still absent", size == 0, f"codesize={size}")
    for cash in recorded["cash"]:
        token = here.eth.contract(address=Web3.to_checksum_address(cash["address"]), abi=erc20)
        live = (token.functions.symbol().call(), token.functions.decimals().call())
        check(
            f"{network}: {cash['symbol']} has {cash['decimals']} decimals",
            live == (cash["symbol"], cash["decimals"]),
            f"chain says {live}",
        )

print("\n-- solana --")
if not SOLANA:
    print("  SKIP  set SOLANA_MAINNET_HTTPS to check the Solana entries")
else:

    def solana(method, params):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return requests.post(SOLANA, json=body, timeout=30).json().get("result")

    sol = reg["solana"]
    recent = solana("getSignaturesForAddress", [sol["coSigner"]["address"], {"limit": 100}]) or []
    check(
        "the co-signer is still signing FOMO transactions",
        len(recent) == 100,
        f"only {len(recent)} recent signatures",
    )
    for program, what in sol["routers"].items():
        info = solana("getAccountInfo", [program, {"encoding": "base64"}])
        live = (info or {}).get("value") or {}
        check(f"router {what} is an executable program", bool(live.get("executable")), f"{program[:12]}…")
    deposit = solana("getAccountInfo", [sol["relayDepositProgram"]["address"], {"encoding": "base64"}])
    check(
        "Relay's deposit program is executable",
        bool(((deposit or {}).get("value") or {}).get("executable")),
    )
    # Relay's solver, which pays out a sell made on an EVM chain. Its address is the part of this
    # entry that can go stale, because Relay's solvers rotate: what it must still be
    # doing is signing transfers that carry an order id in a memo.
    settlement = sol["settlement"]
    payouts = solana("getSignaturesForAddress", [settlement["solver"], {"limit": 20}]) or []
    memos = 0
    for signature in [s["signature"] for s in payouts[:8]]:
        tx = solana(
            "getTransaction", [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": TX_VERSION}]
        )
        if not tx:
            continue
        programs = {i.get("programId") for i in tx["transaction"]["message"]["instructions"]}
        memos += bool(programs & set(settlement["memoPrograms"]))
    check(
        "the settlement solver is still paying out with memos",
        memos >= 4,
        f"{memos} of the last 8 carried a memo — solvers rotate, re-verify the address",
    )
    # The intent route's solver, the same claim: still signing transfers whose memo goes
    # through the route's own memo program, which shared/solana.py has to know to read it.
    intent = sol["intent"]
    signed = [s["signature"] for s in solana("getSignaturesForAddress", [intent["solver"], {"limit": 40}]) or []]
    memos = 0
    for signature in signed[:12]:
        tx = solana(
            "getTransaction", [signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": TX_VERSION}]
        )
        if not tx:
            continue
        programs = {i.get("programId") for i in tx["transaction"]["message"]["instructions"]}
        memos += intent["memoProgram"] in programs
    check(
        "the intent solver is still moving USDC with memos",
        memos >= 4,
        f"{memos} of the last 12 carried one — re-verify the address",
    )
    check("shared/solana.py reads the intent memo program", intent["memoProgram"] in MEMO_PROGRAMS)

print("\n-- Hyperliquid --")
if not HYPERLIQUID:
    print("  SKIP  set HYPERLIQUID_MAINNET_INFO to check the Hyperliquid entries")
else:

    def hl(url, body):
        response = requests.post(url, json=body, timeout=30)
        response.raise_for_status()
        return response.json()

    entry = reg["hyperliquid"]
    check(
        "shared/hyperliquid.py carries the registry's builder, fee, referrer and Relay accounts",
        (
            entry["builder"]["address"],
            entry["builder"]["feeTenthsBp"],
            entry["builder"]["approvalCap"],
            entry["referrer"]["address"],
            entry["referrer"]["code"],
            entry["relaySolver"]["address"],
            entry["relayCollector"]["address"],
        )
        == (FOMO_BUILDER, FEE_TENTHS_BP, APPROVAL_CAP, REFERRER, REFERRAL_CODE, RELAY_SOLVER, RELAY_COLLECTOR),
    )
    # The referral list is the one public roster of FOMO's accounts, so it is where a known
    # FOMO account comes from: its first entries are the accounts it referred that trade most.
    referred = (hl(PUBLIC_INFO, {"type": "referral", "user": REFERRER}).get("referrerState") or {}).get("data") or {}
    code = referred.get("code")
    check(f"the referrer still owns code {REFERRAL_CODE}", code == REFERRAL_CODE, f"{code}")
    accounts = [state["user"] for state in referred.get("referralStates", [])[:5]]
    approving = [
        account for account in accounts if FOMO_BUILDER in [b.lower() for b in hl(HYPERLIQUID, approval(account))]
    ]
    check(
        "the accounts it referred most approve FOMO's builder, read on the info node",
        len(approving) >= 4,
        f"{len(approving)} of {len(accounts)} — the builder may have moved",
    )
    caps = {hl(HYPERLIQUID, {"type": "maxBuilderFee", "user": a, "builder": FOMO_BUILDER}) for a in approving}
    check(f"and approved a cap of {APPROVAL_CAP}", caps == {APPROVAL_CAP}, f"caps {sorted(caps)}")
    # The fee lives in the order itself, which only the explorer serves. A resting order's
    # fill carries the hash of the order that crossed it, somebody else's, so only a fill
    # the account crossed with leads back to its own order. FOMO sets the fee per account:
    # most pay the standard rate and its largest traders less, so the test is the cap. A FOMO
    # account can trade through other apps too, whose orders pay their own builders, so a few
    # orders of each account are read until one names FOMO's, and most accounts must have one.
    fees = []
    for account in approving:
        fills = hl(PUBLIC_INFO, {"type": "userFills", "user": account})
        own = [f["hash"] for f in fills if "builderFee" in f and f["crossed"] and f["hash"] != NO_TRANSACTION]
        for order_hash in list(dict.fromkeys(own))[:3]:
            order = hl(EXPLORER, {"type": "txDetails", "hash": order_hash})
            named = order.get("tx", {}).get("action", {}).get("builder") or {}
            if named.get("b", "").lower() == FOMO_BUILDER:
                fees.append(named["f"])
                break
    check(
        f"recent orders of most of them name the builder at a fee inside the cap of {APPROVAL_CAP}",
        len(fees) > len(approving) / 2 and all(0 <= fee <= APPROVAL_CAP for fee in fees),
        f"{len(fees)} of {len(approving)} accounts, fees {fees}",
    )
    paid = float(hl(PUBLIC_INFO, {"type": "referral", "user": FOMO_BUILDER}).get("builderRewards") or 0)
    check("the builder has been paid fees", paid > 0, f"builderRewards {paid}")
    since = int((time.time() - 3600) * 1000)
    solver = hl(PUBLIC_INFO, {"type": "userNonFundingLedgerUpdates", "user": RELAY_SOLVER, "startTime": since})
    deposits = sum(x["delta"].get("type") == "send" and x["delta"].get("user") == RELAY_SOLVER for x in solver)
    check("Relay's solver sent deposits in the last hour", deposits > 0, f"{deposits} — re-verify the address")
    collector = hl(PUBLIC_INFO, {"type": "userNonFundingLedgerUpdates", "user": RELAY_COLLECTOR, "startTime": since})
    taken = sum(x["delta"].get("destination") == RELAY_COLLECTOR for x in collector)
    passed = sum(x["delta"].get("destination") == RELAY_SOLVER for x in collector)
    check(
        "Relay's collector took withdrawals and passed them to the solver in the last hour",
        taken > 0 and passed > 0,
        f"{taken} in, {passed} on to the solver",
    )
    names = collateral(hl(HYPERLIQUID, SPOT_META))
    units = {}
    for venue in venues(hl(HYPERLIQUID, PERP_DEXS)):
        units |= listed(hl(HYPERLIQUID, market_meta(venue)), names)
    unnamed = sorted(coin for coin, unit in units.items() if unit == "?")
    check(f"every one of {len(units)} markets names its collateral", not unnamed, f"{unnamed[:5]}")

# Relay's solver lists need no node: Relay publishes them, and the rest is this repository
# agreeing with itself. So they run with or without the endpoints above.
print("\n-- Relay solvers --")
settlement = reg["solana"]["settlement"]
check(
    "shared/solana.py reads the registry's Relay solvers",
    (settlement["solver"], *settlement["standbySolvers"]) == SOLANA_SOLVERS,
)
relay_listed = relay_solvers(RELAY_SOLANA)
check(
    "Relay lists exactly the Solana solvers 05 and 06 read",
    relay_listed == set(SOLANA_SOLVERS),
    f"Relay adds {sorted(relay_listed - set(SOLANA_SOLVERS))}, drops {sorted(set(SOLANA_SOLVERS) - relay_listed)}",
)
check(
    "shared/hyperliquid.py follows the registry's Relay solvers",
    (reg["hyperliquid"]["relaySolver"]["address"], *reg["hyperliquid"]["relayStandbySolvers"]["addresses"])
    == RELAY_SOLVERS,
)
relay_listed = relay_solvers(RELAY_HYPERLIQUID)
check(
    "Relay lists exactly the Hyperliquid solvers 08 follows",
    relay_listed == set(RELAY_SOLVERS),
    f"Relay adds {sorted(relay_listed - set(RELAY_SOLVERS))}, drops {sorted(set(RELAY_SOLVERS) - relay_listed)}",
)

print(f"\n{ok} passed, {bad} failed")
raise SystemExit(1 if bad else 0)
