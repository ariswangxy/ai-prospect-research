"""Central settings. Change values here instead of hunting through the code."""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(BACKEND_DIR.parent / ".env")

# --- Limits ---------------------------------------------------------------
MAX_COMPANIES_PER_RUN = 20
PARALLEL_COMPANIES = 4

# --- Scraping -------------------------------------------------------------
USER_AGENT = "AIProspectResearchBot/1.0 (+portfolio project; respects robots.txt)"
REQUEST_TIMEOUT = 10          # seconds to wait for a page before giving up
DELAY_BETWEEN_REQUESTS = 1.0  # seconds between requests to the same site
MAX_PAGES = 4                 # homepage + about + services + team
MAX_CHARS_PER_PAGE = 6000     # keeps the AI prompt (and cost) small

# Words that tell us what kind of page an internal link points to.
# Earlier keywords are stronger signals.
PAGE_KEYWORDS = {
    "about": ["about", "who-we-are", "our-story", "our-firm", "company", "mission"],
    "services": ["services", "what-we-do", "solutions", "planning", "wealth-management", "offerings", "products"],
    "team": ["team", "our-people", "leadership", "advisors", "staff", "people", "meet"],
}

# --- Caching --------------------------------------------------------------
DB_PATH = Path(os.getenv("DB_PATH", BACKEND_DIR / "data" / "prospect_research.db"))
CACHE_TTL_DAYS = 7  # re-scrape / re-research a domain after this many days

# --- AI -------------------------------------------------------------------
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

# USD per 1M tokens, used only for internal cost tracking. Check current
# pricing for your model and update these if they change.
PRICE_PER_1M_INPUT_TOKENS = float(os.getenv("PRICE_PER_1M_INPUT_TOKENS", "0.40"))
PRICE_PER_1M_OUTPUT_TOKENS = float(os.getenv("PRICE_PER_1M_OUTPUT_TOKENS", "1.60"))


def openai_enabled():
    return bool(os.getenv("OPENAI_API_KEY"))
