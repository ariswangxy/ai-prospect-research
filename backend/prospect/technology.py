"""Technology observed on a company's own pages: code, no model.

A page keeps the URLs of its scripts, frames, forms and links, and the URLs inside its inline
scripts (`Page.assets`, prospect/scraper.py). They are matched against a reference catalogue of
tool signatures by category (prospect/data/technology_signatures.json). Each match is a company
fact, shaped like a Phase 1a observation (docs/ARCHITECTURE.md): category, attribute, value, its
source page, the asset that matched, when it was observed and checked, verification
"observed_on_site" and a refresh policy.

What a match means (D-015): the company loads that tool on its site. That is supporting evidence of
adoption or of the activity the tool serves, never proof that the company does a workflow itself,
that it has purchasing authority, or that it intends to buy anything. Facts are seller-independent:
every category is detected; a seller's segment says which categories bear on its workflow.
"""

import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

CATALOGUE = Path(__file__).parent / "data" / "technology_signatures.json"
REFRESH_POLICY = "monthly"


@lru_cache(maxsize=1)
def catalogue():
    """{category: {"label": str, "tools": {name: compiled pattern}}}."""
    data = json.loads(CATALOGUE.read_text())["categories"]
    return {key: {"label": value["label"],
                  "tools": {name: re.compile(pattern, re.I) for name, pattern in value["tools"].items()}}
            for key, value in data.items()}


@lru_cache(maxsize=1)
def text_names():
    """How tool names are read in prose (job postings): (ordinary-word names, names never matched in text)."""
    data = json.loads(CATALOGUE.read_text())
    return frozenset(data.get("ordinary_word_names") or []), frozenset(data.get("not_named_in_text") or [])


def categories():
    """The category keys and labels, for the agent's choice of a workflow's technologies."""
    return {key: value["label"] for key, value in catalogue().items()}


def categories_full():
    """{category key: {"label", "tools": {name: pattern}}} from the catalogue."""
    return catalogue()


def known(category_keys):
    """The given keys that are catalogue categories, in order, without repeats."""
    cats = catalogue()
    return list(dict.fromkeys(k for k in (category_keys or []) if isinstance(k, str) and k in cats))


def observe(pages, now=None):
    """Technology observations from pages with assets: one per tool, the first page and asset that
    showed it. Pages without assets (read before assets were kept) give nothing, never "absent"."""
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    found = {}
    for page in pages:
        assets = getattr(page, "assets", None) if not isinstance(page, dict) else page.get("assets")
        url = getattr(page, "url", None) if not isinstance(page, dict) else page.get("url")
        for asset in assets or []:
            for key, cat in catalogue().items():
                for name, pattern in cat["tools"].items():
                    if (key, name) not in found and pattern.search(asset):
                        found[(key, name)] = {
                            "category": "technology", "attribute": key, "value": name,
                            "level": "observed", "source_url": url, "evidence": asset[:300],
                            "observed_at": stamp, "last_checked_at": stamp,
                            "verification": "observed_on_site", "refresh_policy": REFRESH_POLICY}
    return list(found.values())


def checked(pages):
    """True when at least one page was read with its assets kept, so "nothing observed" means the
    pages showed none; False means technology wasn't checked (insufficient coverage)."""
    return any((p.get("assets") if isinstance(p, dict) else getattr(p, "assets", None)) is not None
               for p in pages)


def relevant(observations, category_keys):
    """The observations in the given categories (a segment's workflow technologies)."""
    keys = set(category_keys or [])
    return [o for o in observations or [] if o.get("attribute") in keys]
