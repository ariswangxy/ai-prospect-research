"""Contact discovery, step 3: find a work email through a waterfall of providers.

Providers run in order and the waterfall stops at the first suitable result:

  1. Company website  - an address published on the team page
  2. Profile page     - an address published on the person's own bio page
  then an optional verifier (none configured).

Hunter is not a step here: it runs only when an owner clicks, outside the run
(prospect/hunter.py), so paid lookups never happen for every contact or land in shared runs.

Rules: never construct or guess an address; a found address is "Published"
until a verifier says otherwise; "Verified" only ever comes from a verifier.
Every attempt is recorded (provider, cost, outcome) so usage and cost are
visible, and a per-run budget stops paid providers before it's exceeded.

To add a provider, implement EmailProvider (name, cost_per_lookup, enabled,
find) or EmailVerifier (name, cost_per_check, enabled, verify) and register it
in default_providers() / default_verifier().
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Optional, Protocol

from prospect import config

STATUSES = ("Verified", "Published", "Unverified", "Catch-all", "Unavailable")


@dataclass
class EmailFound:
    email: str
    source_url: Optional[str]
    status: str = "Published"  # what the provider can vouch for


class EmailProvider(Protocol):
    name: str
    cost_per_lookup: float

    def enabled(self) -> bool: ...
    def find(self, contact: dict) -> Optional[EmailFound]: ...


class EmailVerifier(Protocol):
    name: str
    cost_per_check: float

    def enabled(self) -> bool: ...
    def verify(self, email: str) -> str: ...  # one of STATUSES


class PublishedOnPage:
    """Free: an address the company published for this person on a given page type."""

    cost_per_lookup = 0.0

    def __init__(self, name, where):
        self.name, self.where = name, where

    def enabled(self):
        return True

    def find(self, contact):
        hit = next((e for e in contact.get("emails") or [] if e.get("where") == self.where), None)
        return EmailFound(hit["email"], hit["source_url"]) if hit else None


def default_providers():
    return [PublishedOnPage("Company website", "team page"), PublishedOnPage("Profile page", "profile page")]


def default_verifier():
    return None  # Phase 4: an email verification API, when configured


@dataclass
class Budget:
    limit_usd: float = field(default_factory=lambda: config.MAX_ENRICHMENT_COST_PER_RUN_USD)
    spent_usd: float = 0.0
    lookups: int = 0

    def allows(self, cost):
        return cost == 0 or self.spent_usd + cost <= self.limit_usd

    def charge(self, cost):
        self.spent_usd += cost
        self.lookups += 1 if cost else 0


def find_work_email(contact, providers=None, verifier=None, budget=None):
    """Run the waterfall for one contact. Returns the email fields to store on it."""
    providers = default_providers() if providers is None else providers
    budget = budget or Budget()
    attempts, found, used = [], None, None
    for provider in providers:
        if not provider.enabled():
            continue
        if not budget.allows(provider.cost_per_lookup):
            attempts.append({"provider": provider.name, "outcome": "skipped: budget reached", "cost_usd": 0.0})
            continue
        budget.charge(provider.cost_per_lookup)
        try:
            found = provider.find(contact)
        except Exception as exc:  # a provider outage must not sink the contact
            attempts.append({"provider": provider.name, "outcome": f"error: {type(exc).__name__}",
                             "cost_usd": provider.cost_per_lookup})
            continue
        attempts.append({"provider": provider.name, "outcome": "found" if found else "not found",
                         "cost_usd": provider.cost_per_lookup})
        if found:
            used = provider.name
            break

    status = found.status if found else "Unavailable"
    if found and verifier and verifier.enabled() and budget.allows(verifier.cost_per_check):
        budget.charge(verifier.cost_per_check)
        try:
            status = verifier.verify(found.email)
            attempts.append({"provider": verifier.name, "outcome": status, "cost_usd": verifier.cost_per_check})
        except Exception as exc:
            attempts.append({"provider": verifier.name, "outcome": f"error: {type(exc).__name__}",
                             "cost_usd": verifier.cost_per_check})
    if status not in STATUSES:
        status = "Unverified"

    return {
        "email": found.email if found else None,
        "email_status": status,
        "email_source_url": found.source_url if found else None,
        "email_provider": used,
        "email_attempts": attempts,
        "email_cost_usd": round(sum(a["cost_usd"] for a in attempts), 4),
        "email_checked_on": date.today().isoformat(),
    }
