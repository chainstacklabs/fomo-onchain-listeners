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
import sys
import traceback

from dotenv import load_dotenv

load_dotenv()


def redact(text):
    """`text` with every endpoint in the environment cut down to its scheme and host."""
    endpoints = [value for value in os.environ.values() if value.startswith(("http://", "https://", "ws://", "wss://"))]
    for value in sorted(endpoints, key=len, reverse=True):
        scheme, rest = value.split("://", 1)
        text = text.replace(value, f"{scheme}://{rest.split('/')[0]}/…")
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
