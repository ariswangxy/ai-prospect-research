"""Free daily allowances for public visitors.

A visitor is an IP address (an IPv6 /64, so one home network can't hop between its
addresses), stored only as a keyed hash that changes every day: the database never
holds an address, and one day's counts can't be linked to the next. Vercel sets the
client address headers itself, so visitors can't forge them there.

Allowances are counted in the database so every server instance sees the same totals.
Code holders (prospect.access.has_access) aren't limited. The daily spending cap in
prospect.access applies to everyone and is what stops someone rotating addresses.
"""

import hashlib
import hmac
import ipaddress
import os
import time

from prospect import config

SEARCH, MESSAGE, SMALLTALK = "search", "message", "smalltalk"

LIMIT_REACHED = {
    SEARCH: "You've used today's {n} free searches. Try the sample, or come back tomorrow.",
    MESSAGE: "You've used today's {n} free messages. Filtering and exporting still work, or come back tomorrow.",
    SMALLTALK: "",
}


def limits():
    return {SEARCH: config.PUBLIC_DAILY_SEARCHES, MESSAGE: config.PUBLIC_DAILY_MESSAGES,
            SMALLTALK: config.PUBLIC_DAILY_SMALLTALK}


def today():
    return time.strftime("%Y-%m-%d", time.gmtime())


def client_ip(request):
    if os.getenv("VERCEL"):  # set by Vercel's edge, which overwrites any value the client sent
        ip = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
    else:
        ip = request.client.host if request.client else ""
    ip = ip.strip()
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip or "unknown"
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False).network_address)
    return str(address)


def visitor_id(request):
    secret = (os.getenv("VISITOR_SALT") or "prospect:" + os.getenv("OPENAI_API_KEY", "")).encode()
    return hmac.new(secret, f"{today()}|{client_ip(request)}".encode(), hashlib.sha256).hexdigest()[:24]


def take(store, request, kind):
    """Use one of the visitor's `kind` allowance. Returns a refund function, or None if
    none are left."""
    day, visitor = today(), visitor_id(request)
    if not store.take_allowance(day, visitor, kind, limits()[kind]):
        return None
    return lambda: store.refund_allowance(day, visitor, kind)


def has_left(store, request, kind):
    """Whether the visitor has any of `kind` left today, without using one."""
    used = store.allowances_used(today(), visitor_id(request)).get(kind, 0)
    return used < limits()[kind]


def remaining(store, request):
    used = store.allowances_used(today(), visitor_id(request))
    return {kind: {"limit": limit, "used": min(used.get(kind, 0), limit)}
            for kind, limit in limits().items() if kind != SMALLTALK}


def message(kind):
    return LIMIT_REACHED[kind].format(n=limits()[kind])
