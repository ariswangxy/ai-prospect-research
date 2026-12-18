"""Who may spend OpenAI credit.

The cached sample is free and never calls OpenAI. Anything that does (drafting
criteria, research, retries, contact discovery, the chat agent, greetings) is "live":

  1. OPENAI_API_KEY must be set on the server;
  2. anyone may use it within a free daily allowance (prospect/limits.py), unless the
     allowances are set to 0. Holders of LIVE_ACCESS_CODE (the X-Access-Code header),
     and requests from this machine when no code is set, aren't limited;
  3. today's estimated spend (UTC) must be under MAX_DAILY_SPEND_USD, for everyone.

Counts and spending live in the database. On Vercel the public allowance needs
DATABASE_URL: without it every instance would keep its own counts in /tmp and forget
them on restart, so a deployment with no database stays closed to the public.
If OpenAI refuses because of the project's own spend limit, openai_refusal() turns the
error into a plain message.
"""

import hmac
import logging
import os
import time

from prospect import config
from prospect.pricing import missing_prices

LOOPBACK = {"127.0.0.1", "::1"}

NO_KEY = "Live research isn't set up yet. Use the sample to explore."
NEEDS_CODE = "Live research needs an access code. Use the sample to explore."
OVER_BUDGET = "Today's free demo budget is used up. Try the sample, or come back tomorrow."
NO_PRICE = "Live research is paused while its AI model is being set up. Use the sample to explore."


SPEND_LIMIT = "The OpenAI spending limit for this project has been reached. Use the sample to explore."
_LIMIT_CODES = {"project_spend_limit_exceeded", "organization_spend_limit_exceeded", "insufficient_quota",
                "api_key_spend_limit_exceeded"}


def openai_refusal(exc):
    """A plain message if OpenAI refused because of a spend limit or quota, else None."""
    code = getattr(exc, "code", None)
    body = getattr(exc, "body", None)
    if not code and isinstance(body, dict):
        code = body.get("code") or (body.get("error") or {}).get("code")
    if code in _LIMIT_CODES or "spend_limit" in str(code or "") or "spend_limit_exceeded" in str(exc):
        return SPEND_LIMIT
    return None


def describe_error(exc):
    return openai_refusal(exc) or str(exc) or type(exc).__name__


def has_access(request):
    code = os.getenv("LIVE_ACCESS_CODE", "").strip()
    if code:
        given = request.headers.get("x-access-code", "").strip()
        return hmac.compare_digest(given.encode(), code.encode())
    # No code: only this machine, and never on Vercel, whose runtime hands requests to the
    # app locally. Every proxy hop must be local too, so a request that reached a local
    # reverse proxy from outside never counts as local.
    if os.getenv("VERCEL"):
        return False
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    return request.client is not None and request.client.host in LOOPBACK and all(h in LOOPBACK for h in hops)


def public_open():
    """Whether visitors without a code get the free allowance."""
    from prospect.limits import limits
    if os.getenv("VERCEL") and not config.DATABASE_URL:
        return False  # counts in per-instance /tmp files wouldn't hold
    return any(limits().values())


def spent_today(store, now=None):
    """Estimated cost of everything since midnight UTC: runs (research, contacts,
    follow-up questions) plus planning, the research agent's own calls, greetings and
    persona suggestions. A run or
    contact search still under way counts as at least RESERVE_PER_SEARCH_USD."""
    from prospect.discovery import cost_report
    now = now or time.time()
    midnight = now - now % 86400
    recent = config.MAX_RUN_SECONDS + 60  # older unfinished work was interrupted
    total = 0.0
    for run in store.runs_since(midnight):
        job = store.get_contact_job(run["id"])
        report = cost_report(run, store.get_meta(f"run:{run['id']}"), job, store.get_meta(f"chat:{run['id']}"))
        cost = report["total"].get("cost_usd", 0) - report["parts"].get("Planning", {}).get("cost_usd", 0)
        running = (run["state"] != "done" and now - run["created_at"] < recent) or (
            job and job["state"] == "running" and now - job.get("started_at", now) < recent)
        total += max(cost, config.RESERVE_PER_SEARCH_USD) if running else cost
    for kind in LEDGER:
        total += (store.get_meta(day_key(kind, now)) or {}).get("cost_usd", 0)
    return round(total, 4)


LEDGER = ("planning", "smalltalk", "persona", "agent")  # spending not tied to a run


def day_key(kind, now=None):
    """Spending not tied to a run, kept per UTC day."""
    return f"spend:{kind}:{time.strftime('%Y-%m-%d', time.gmtime(now))}"


def record_spend(store, kind, usage):
    from prospect.discovery import add_usage
    if usage and usage.get("cost_usd"):
        store.put_meta(day_key(kind), add_usage(store.get_meta(day_key(kind)) or {}, usage))


def live_status(request, store):
    """(allowed, reason shown to the user when not allowed)."""
    if not config.openai_enabled():
        return False, NO_KEY
    if missing := missing_prices():  # spending can't be capped without them
        logging.error("Live research is off: no price for %s (add it to MODEL_PRICES)", ", ".join(missing))
        return False, NO_PRICE
    if not has_access(request) and not public_open():
        return False, NEEDS_CODE
    if spent_today(store) >= config.MAX_DAILY_SPEND_USD:
        return False, OVER_BUDGET
    return True, None
