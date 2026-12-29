"""Credit caps for paid data providers (docs/PROVIDERS.md, "Shared infrastructure"), after the tracker's
usage.py and Hunter's monthly cap.

How a cap holds:
  1. Before a call, reserve() adds its worst case to the provider's month with one conditional UPDATE
     (`used + reserved + amount <= cap`), and checks the company's own monthly cap; if either would be
     crossed the call is not made (LimitReached). Both databases apply the condition atomically, so two
     calls at once can't both cross the cap.
  2. After the call, settle() records what the provider says it charged (its own header or usage field)
     and releases the reservation. A call that failed after it may have been counted settles at its
     worst case.

Every call is a row in provider_calls: provider, endpoint, company, purpose, credits reserved and
charged, outcome, seconds. No payloads and no keys. Nothing here buys or recharges anything.
"""

import os
import time

from prospect import config


class LimitReached(Exception):
    """A credit cap would be crossed: the call was not made."""

    def __init__(self, provider, message):
        super().__init__(message)
        self.provider = provider


def caps(provider):
    """(monthly cap, per-company monthly cap) in the provider's credits."""
    if provider == "theirstack":
        return config.THEIRSTACK_MONTHLY_CREDITS, config.THEIRSTACK_CREDITS_PER_COMPANY
    if provider == "tavily":
        return config.TAVILY_MONTHLY_CREDITS, config.TAVILY_CREDITS_PER_COMPANY
    return 0.0, 0.0


def period(now=None):
    return time.strftime("%Y-%m", time.gmtime(time.time() if now is None else now))


def usable(store):
    """Caps need one shared database: on Vercel, only Postgres (per-instance SQLite files would forget)."""
    return store is not None and (not os.getenv("VERCEL") or store.dialect == "postgres")


def company_spent(store, provider, company_id, month):
    with store._db() as db:
        row = db.execute("SELECT COALESCE(SUM(CASE WHEN outcome = 'pending' THEN reserved ELSE charged END), 0) AS n "
                         "FROM provider_calls WHERE provider = ? AND company_id = ? AND period = ?",
                         (provider, company_id, month)).fetchone()
    return float(row["n"] or 0)


def reserve(store, provider, amount, company_id="", endpoint="", purpose="", now=None):
    """Reserve `amount` credits for one call, or raise LimitReached. Returns the call's id."""
    now = time.time() if now is None else now
    month, (cap, per_company) = period(now), caps(provider)
    if amount > 0 and company_id and company_spent(store, provider, company_id, month) + amount > per_company:
        raise LimitReached(provider, f"{provider}: this company's monthly cap ({per_company:g} credits) is reached")
    with store._db() as db:
        db.execute("INSERT INTO provider_usage (provider, period, cap, reserved, used, updated_at) "
                   "VALUES (?, ?, ?, 0, 0, ?) ON CONFLICT (provider, period) DO NOTHING", (provider, month, cap, now))
        changed = db.execute("UPDATE provider_usage SET reserved = reserved + ?, cap = ?, updated_at = ? "
                             "WHERE provider = ? AND period = ? AND used + reserved + ? <= ?",
                             (amount, cap, now, provider, month, amount, cap)).rowcount
        if not changed:
            raise LimitReached(provider, f"{provider}: this month's cap ({cap:g} credits) is reached")
        row = db.execute("INSERT INTO provider_calls (provider, endpoint, company_id, purpose, period, reserved, "
                         "charged, outcome, seconds, at) VALUES (?, ?, ?, ?, ?, ?, 0, 'pending', 0, ?) RETURNING id",
                         (provider, endpoint, company_id, purpose[:200], month, amount, now)).fetchone()
    return row["id"]


def settle(store, call_id, charged, outcome="ok", seconds=0.0):
    """Record what the call actually cost and release its reservation."""
    with store._db() as db:
        row = db.execute("SELECT provider, period, reserved FROM provider_calls WHERE id = ?", (call_id,)).fetchone()
        if not row:
            return
        db.execute("UPDATE provider_usage SET used = used + ?, "
                   "reserved = CASE WHEN reserved > ? THEN reserved - ? ELSE 0 END WHERE provider = ? AND period = ?",
                   (charged, row["reserved"], row["reserved"], row["provider"], row["period"]))
        db.execute("UPDATE provider_calls SET charged = ?, outcome = ?, seconds = ? WHERE id = ?",
                   (charged, outcome, round(seconds, 3), call_id))


def left(store, provider, now=None):
    cap, _ = caps(provider)
    with store._db() as db:
        row = db.execute("SELECT used, reserved FROM provider_usage WHERE provider = ? AND period = ?",
                         (provider, period(now))).fetchone()
    return max(cap - ((row["used"] + row["reserved"]) if row else 0), 0)


def calls(store, provider=None, company_id=None):
    match = {k: v for k, v in (("provider", provider), ("company_id", company_id)) if v}
    return store.rows("provider_calls", order="id", **match)


def summary(store, now=None):
    out = {}
    for provider in ("theirstack", "tavily"):
        cap, per_company = caps(provider)
        with store._db() as db:
            row = db.execute("SELECT used, reserved FROM provider_usage WHERE provider = ? AND period = ?",
                             (provider, period(now))).fetchone()
        out[provider] = {"period": period(now), "cap": cap, "per_company": per_company,
                         "used": float(row["used"]) if row else 0.0, "reserved": float(row["reserved"]) if row else 0.0}
    return out
