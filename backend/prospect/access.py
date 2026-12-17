"""Who may spend OpenAI credit.

The cached demo is public and never calls OpenAI. Anything that does (drafting
criteria, research, retries, contact discovery, the chat agent) is "live" and needs:

  1. OPENAI_API_KEY set on the server;
  2. access: the X-Access-Code header matching LIVE_ACCESS_CODE, or, when no code is
     configured, a request from this machine (local development only, so a deployment
     without a code is closed by default);
  3. today's spend (UTC) under MAX_DAILY_SPEND_USD, a backstop if the code leaks.

The daily total is read from the database. On hosts with temporary storage (Render's
free tier) it starts again from zero after every restart, redeploy or spin-down, so the
durable cap is OpenAI's own hard spend limit on the project or key. When OpenAI refuses
for that reason, openai_refusal() turns the error into a plain message.
"""

import hmac
import os
import time

from prospect import config

LOOPBACK = {"127.0.0.1", "::1"}

NO_KEY = "Live research isn't set up yet. Use the sample to explore."
NEEDS_CODE = "Live research needs an access code. Use the sample to explore."
OVER_BUDGET = "Today's live research budget is used up. Try again tomorrow, or use the sample."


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


def spent_today(store):
    """Estimated cost of every run started since midnight UTC."""
    from prospect.discovery import cost_report
    midnight = time.time() - time.time() % 86400
    total = 0.0
    for run in store.runs_since(midnight):
        total += cost_report(run, store.get_meta(f"run:{run['id']}"), store.get_contact_job(run["id"]),
                             store.get_meta(f"chat:{run['id']}"))["total"].get("cost_usd", 0)
    total += (store.get_meta(day_key("smalltalk")) or {}).get("cost_usd", 0)
    return round(total, 4)


def day_key(kind):
    """Spending not tied to a run, kept per UTC day."""
    return f"spend:{kind}:{time.strftime('%Y-%m-%d', time.gmtime())}"


def live_status(request, store):
    """(allowed, reason shown to the user when not allowed)."""
    if not config.openai_enabled():
        return False, NO_KEY
    if not has_access(request):
        return False, NEEDS_CODE
    if spent_today(store) >= config.MAX_DAILY_SPEND_USD:
        return False, OVER_BUDGET
    return True, None
