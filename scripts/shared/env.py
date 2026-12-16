"""Where an endpoint comes from, what happens when it is not there, and what may be printed of it.

Every script reads its endpoints from `.env` and none of them substitute anything for a
missing one: a script started without its endpoint exits naming the variable to set. That
rule is written once, here. `.env.example` carries the names.

An endpoint's path is its key, and the HTTP clients put the whole URL into the errors they
raise: a node that answers 401 because its key expired would print that key in the traceback.
So no endpoint is ever printed past its host. Importing this module installs that rule for
every uncaught exception, and `redact()` applies it to an error a caller prints itself.
"""

import os
import re
import sys
import traceback

from dotenv import load_dotenv

load_dotenv()


SCHEMES = ("http://", "https://", "ws://", "wss://")


def host(url):
    """The host of an endpoint, and its port, which is all of it worth printing.

    The path is a key, and so can be a query; a username and password can sit in front of
    the host. A gRPC target with no scheme at all is a host and port already.
    """
    return re.split(r"[/?#]", url.split("://")[-1], maxsplit=1)[0].rpartition("@")[2]


HIDDEN_NAMES = ("TOKEN", "KEY", "SECRET", "PASSWORD")


def _cuts():
    """(endpoint, what to print instead) for every endpoint in the environment, then every
    piece of one a client prints on its own, then every token: longest first within each.

    A client that fails before it has a reply does not print the URL it was given: requests
    reports the host in one field and the path, which is the key, in another. So the key is
    cut wherever it appears, and so are a username and password written into the URL.
    """
    endpoints, pieces = {}, set()
    for name, value in os.environ.items():
        if value.startswith(SCHEMES):
            scheme, rest = value.split("://", 1)
            netloc, *after = re.split(r"([/?#])", rest, maxsplit=1)
            userinfo = netloc.rpartition("@")[0]
            endpoints[value] = f"{scheme}://{host(value)}/…"
            pieces |= {userinfo, *userinfo.split(":")}
            pieces |= {part for part in re.split(r"[/?&=#]", "".join(after)) if len(part) >= 16}
        elif any(word in name.upper() for word in HIDDEN_NAMES):
            pieces.add(value)
    pieces = sorted((piece for piece in pieces if len(piece) >= 8), key=len, reverse=True)
    whole = sorted(endpoints.items(), key=lambda pair: len(pair[0]), reverse=True)
    return [*whole, *((piece, "…") for piece in pieces)]


def redact(text):
    """`text` with every endpoint in the environment cut down to its scheme and host, and its
    key, credentials and tokens cut wherever else they appear."""
    for found, shown in _cuts():
        text = text.replace(found, shown)
    return text


def _report(kind, error, trace):
    sys.stderr.write(redact("".join(traceback.format_exception(kind, error, trace))))


sys.excepthook = _report


def require(*names):
    """The values, or exit naming every variable that is missing.

    The name is the message: a script that stops without saying which variable to set
    sends you looking through its imports for the answer. Every one that is missing is
    named at once, so filling them in is one trip to `.env` rather than one per run.
    """
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        sys.exit(f"set {' and '.join(missing)} in .env")
    return [os.environ[name] for name in names]


def endpoint(name):
    """One endpoint, or exit naming it."""
    return require(name)[0]


def optional(name):
    """The endpoint, or None. For the callers that decide for themselves."""
    return os.environ.get(name)
