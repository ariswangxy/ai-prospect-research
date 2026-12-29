"""Central settings. Change values here instead of hunting through the code."""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(BACKEND_DIR.parent / ".env")

# --- Limits ---------------------------------------------------------------
MAX_COMPANIES_PER_RUN = 20
PARALLEL_COMPANIES = 4  # companies whose contacts are found at once
# Companies researched at once. Each is its own website (one request at a time per site, with its
# delay and robots.txt), so a turn's 10 run together; bounded so a bigger batch can't open more.
PARALLEL_RESEARCH = max(1, min(16, int(os.getenv("PARALLEL_RESEARCH", "10"))))
# Candidate homepages: a wave of checks waits this long for slow sites, then goes on with those that
# answered; the rest are decided when they answer (or not needed, if enough checked out meanwhile).
CONFIRM_WAVE_SECONDS = float(os.getenv("CONFIRM_WAVE_SECONDS", "6"))
# robots.txt answers are reused for this long by every fetch from that site (verification, research,
# follow-ups), as is the time of its last request, so its delay holds across them.
ROBOTS_CACHE_SECONDS = 15 * 60

# --- Scraping -------------------------------------------------------------
USER_AGENT = "AIProspectResearchBot/1.0 (+portfolio project; respects robots.txt)"
REQUEST_TIMEOUT = 10          # seconds to wait for a page before giving up
DELAY_BETWEEN_REQUESTS = 1.0  # seconds between requests to the same site
MAX_PAGES = 4                 # homepage + 3 pages chosen for the criteria (evidence.py)
MAX_CHARS_PER_PAGE = 6000     # keeps the AI prompt (and cost) small

# Words that tell us what kind of page an internal link points to.
# Earlier keywords are stronger signals.
PAGE_KEYWORDS = {
    "about": ["about", "who-we-are", "our-story", "our-firm", "company", "mission"],
    "services": ["services", "what-we-do", "solutions", "planning", "wealth-management", "offerings", "products"],
    "team": ["team", "our-people", "leadership", "advisors", "staff", "people", "meet"],
}

# --- Company discovery (web search) ---------------------------------------
MAX_DISCOVERED_COMPANIES = int(os.getenv("MAX_DISCOVERED_COMPANIES", "10"))  # per search; research stays capped per turn
# OpenAI web search: $10 per 1,000 calls; its 8,000 search-content tokens per call are
# billed as input tokens and already counted in the response's token usage.
WEB_SEARCH_PRICE_PER_CALL = float(os.getenv("WEB_SEARCH_PRICE_PER_CALL", "0.01"))
# One model call with web search can run many searches (each billed). Cap them per call.
DISCOVERY_MAX_SEARCHES = int(os.getenv("DISCOVERY_MAX_SEARCHES", "3"))   # finding companies
STRATEGIST_MAX_SEARCHES = int(os.getenv("STRATEGIST_MAX_SEARCHES", "2"))  # learning about the seller
PEOPLE_MAX_SEARCHES = int(os.getenv("PEOPLE_MAX_SEARCHES", "2"))          # one company's decision-makers

# --- Request time limit ------------------------------------------------------
# Research runs inside the streaming request, so it must finish within the host's
# function limit (Vercel Hobby: 300 s). Work still unfinished after this is reported
# as interrupted (for example when the browser tab was closed).
MAX_RUN_SECONDS = int(os.getenv("MAX_RUN_SECONDS", "295"))

# --- Spending guard ----------------------------------------------------------
# Live research stops for the day (UTC) once estimated spend reaches this.
MAX_DAILY_SPEND_USD = float(os.getenv("MAX_DAILY_SPEND_USD", "2.00"))
# A search still running counts as at least this much, so searches started together
# can't all slip under the cap before any of them has recorded its cost.
RESERVE_PER_SEARCH_USD = float(os.getenv("RESERVE_PER_SEARCH_USD", "0.10"))

# --- Free daily allowance per visitor (public demo) --------------------------
# Visitors without the access code get these per UTC day, counted by IP address
# (stored only as a keyed hash). Set searches and messages to 0 to close live research
# to everyone but code holders. The access code, if set, bypasses these limits.
PUBLIC_DAILY_SEARCHES = int(os.getenv("PUBLIC_DAILY_SEARCHES", "3"))    # new searches, contact searches, retries
PUBLIC_DAILY_MESSAGES = int(os.getenv("PUBLIC_DAILY_MESSAGES", "10"))   # messages answered by the AI
PUBLIC_DAILY_SMALLTALK = int(os.getenv("PUBLIC_DAILY_SMALLTALK", "20")) # AI replies to greetings; then built-in

# --- Contact discovery -----------------------------------------------------
CONTACTS_PER_COMPANY = 3          # contacts returned per company by default
MAX_TEAM_PAGES = 3                # team pages read per company
MAX_TEAM_PAGE_ATTEMPTS = 6        # candidate URLs tried per company (404s count)
MAX_PROFILE_PAGES_PER_COMPANY = 6 # individual bio pages read per company
PROFILE_WORKERS = 3               # bio pages of one company fetched at once (the site's pacing still applies)
MAX_TEAM_PAGINATION = 4           # further pages followed per team page (?page=2, /page/2, rel=next)
MAX_SITEMAP_FILES = 4             # sitemap files read per company, when its links show no team page
MAX_SITEMAP_BYTES = 3_000_000     # a sitemap is read up to this size
CONTACT_COMPANY_SECONDS = float(os.getenv("CONTACT_COMPANY_SECONDS", "40"))  # per company: then use what was read
MAX_AI_CONTACT_CALLS_PER_RUN = int(os.getenv("MAX_AI_CONTACT_CALLS_PER_RUN", "40"))
MAX_ENRICHMENT_COST_PER_RUN_USD = float(os.getenv("MAX_ENRICHMENT_COST_PER_RUN_USD", "5.00"))

# --- Caching --------------------------------------------------------------
# Postgres in production (Vercel functions share no disk): Neon's Vercel integration sets
# DATABASE_URL. Without it, SQLite: the file below locally, or /tmp on Vercel (temporary,
# per instance, so live research and history don't work reliably there without a database).
DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or None
_DEFAULT_DB = Path("/tmp/prospect_research.db") if os.getenv("VERCEL") else BACKEND_DIR / "data" / "prospect_research.db"
DB_PATH = Path(os.getenv("DB_PATH", _DEFAULT_DB))
CACHE_TTL_DAYS = 7  # re-scrape / re-research a domain after this many days

# --- AI -------------------------------------------------------------------
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

# Prices: USD per 1M tokens (input, cached input, output), Standard tier, from
# https://developers.openai.com/api/docs/pricing (checked 2026-12-17). Every model the app uses
# needs one: the spending caps add up these estimates, so while AGENT_MODEL or OPENAI_MODEL has
# no price, live research is off (prospect/pricing.py). Reasoning tokens are part of the output
# tokens and priced as output. Responses report the model they used; each call is priced by it.
MODEL_PRICES = {
    "gpt-5.4-mini": (0.75, 0.075, 4.50),  # checked 2026-12-27
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-4.1": (2.00, 2.00, 8.00),  # cached rate not checked: counted as full input, never less
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
}
# Requests with more input tokens than the threshold are priced higher for the whole request:
# (threshold, input and cached-input multiplier, output multiplier).
LONG_CONTEXT = {"gpt-6.2-sol": (272_000, 2.0, 1.5)}
# Price changes without a release: PRICE_PER_1M_INPUT_TOKENS / _CACHED_INPUT_TOKENS /
# _OUTPUT_TOKENS reprice OPENAI_MODEL, and MODEL_PRICES_JSON adds or reprices any model,
# e.g. {"gpt-6.2-sol": [2.0, 0.1, 10.0]}.
if os.getenv("PRICE_PER_1M_INPUT_TOKENS") and os.getenv("PRICE_PER_1M_OUTPUT_TOKENS"):
    _in = float(os.environ["PRICE_PER_1M_INPUT_TOKENS"])
    MODEL_PRICES[OPENAI_MODEL] = (_in, float(os.getenv("PRICE_PER_1M_CACHED_INPUT_TOKENS") or _in),
                                  float(os.environ["PRICE_PER_1M_OUTPUT_TOKENS"]))
MODEL_PRICES.update({name: tuple(float(x) for x in prices)
                     for name, prices in json.loads(os.getenv("MODEL_PRICES_JSON") or "{}").items()})

# --- Research agent (prospect/research_agent.py) -----------------------------
# The model that plans and calls tools (orchestration, seller research, choosing segments and
# criteria, the reply). Tools keep using OPENAI_MODEL for extraction and enrichment. Default
# gpt-5.4-mini (D-014: iteration E found more buyers per prospect for about $0.02 more a turn);
# AGENT_MODEL switches it without a code change (any model with a price, see MODEL_PRICES_JSON).
DEFAULT_AGENT_MODEL = "gpt-5.4-mini"
AGENT_MODEL = os.getenv("AGENT_MODEL") or DEFAULT_AGENT_MODEL
# Reasoning effort for a reasoning agent model (gpt-5 and later): "low" keeps billed reasoning
# tokens down for what is mostly tool orchestration; "" sends none (the model's own default).
# Verified seller profiles are reused across sessions for this many days (0: never).
SELLER_CACHE_DAYS = float(os.getenv("SELLER_CACHE_DAYS", "7"))
AGENT_REASONING_EFFORT = os.getenv("AGENT_REASONING_EFFORT", "low").strip().lower()
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "12"))           # model calls per turn
AGENT_MAX_WEB_SEARCHES = int(os.getenv("AGENT_MAX_WEB_SEARCHES", "3"))  # the agent's own searches per turn
AGENT_MAX_DISCOVERIES = int(os.getenv("AGENT_MAX_DISCOVERIES", "2"))    # discover_companies calls per turn
AGENT_MAX_RESEARCHED = int(os.getenv("AGENT_MAX_RESEARCHED", "10"))      # companies researched per turn
AGENT_MAX_CONTACT_COMPANIES = int(os.getenv("AGENT_MAX_CONTACT_COMPANIES", "6"))  # companies one contact search covers
# (the agent's find_contacts and the Find contacts button alike, best fit first)
AGENT_MAX_SITE_READS = int(os.getenv("AGENT_MAX_SITE_READS", "5"))      # read_website calls per turn
# Spending ceiling for one turn (USD): past it, no paid tool starts and the agent must reply.
AGENT_MAX_TURN_USD = float(os.getenv("AGENT_MAX_TURN_USD", "0.20"))
# A turn charged only a free message (no paid tool yet) may spend this much on reading,
# searching about the seller and thinking. Past it, the agent gets a few steps that can only
# lead to a paid tool (which charges a search and lifts the ceiling to AGENT_MAX_TURN_USD), then replies.
AGENT_MAX_MESSAGE_TURN_USD = float(os.getenv("AGENT_MAX_MESSAGE_TURN_USD", "0.05"))
# Worst-case cost reserved before a paid tool starts, so one tool can't overshoot the turn's
# ceiling: the tool shrinks to what's left (fewer companies) or is refused.
RESERVE_PER_DISCOVERY_CALL_USD = float(os.getenv("RESERVE_PER_DISCOVERY_CALL_USD", "0.045"))  # 3 searches + tokens
RESERVE_PER_RESEARCHED_USD = float(os.getenv("RESERVE_PER_RESEARCHED_USD", "0.006"))         # one company
RESERVE_PER_CONTACT_COMPANY_USD = float(os.getenv("RESERVE_PER_CONTACT_COMPANY_USD", "0.03"))  # pages, web, ranking
RESERVE_FOR_REPLY_USD = 0.01  # the agent's last call, which writes the reply
# Follow-up research: a "Needs review" company gets up to FOLLOW_UP_PAGES more pages, chosen for
# its unknown criteria, and one small extraction call on those criteria and pages only. Only when
# the turn's budget still covers it after the companies it may yet research (and a search under
# way), and there's time; otherwise the company stays "Needs review".
FOLLOW_UP_PAGES = int(os.getenv("FOLLOW_UP_PAGES", "2"))
# Company facts (Phase 1a, prospect/intelligence.py): up to FACT_PAGES company-level pages (about,
# careers and its job board, locations, events, resources, news) read by rules, no model, while the
# research call runs; reused by any seller until the website's check is older than its policy (7 days).
COMPANY_FACTS = os.getenv("COMPANY_FACTS", "1") != "0"
# First-party job boards (prospect/sources/job_boards.py): the company's own board on an applicant
# tracking system with a public postings API, linked from its pages or a guessed board its postings
# confirm. Free, polite.
JOB_BOARDS = os.getenv("JOB_BOARDS", "1") != "0"
# D-024 (approved for evaluation, not adopted): statements in first-party postings about the company's
# existing practice or adopted technology can be direct criterion evidence. Off until adopted.
JOB_TEXT_EVIDENCE = os.getenv("JOB_TEXT_EVIDENCE", "0") == "1"
FACT_PAGES = int(os.getenv("FACT_PAGES", "5"))
# First-party newsrooms and news feeds (prospect/sources/newsroom.py, Phase 2.2): read after fit for High,
# Medium and Needs review companies only, free and polite, at most NEWSROOM_REQUESTS requests and
# NEWSROOM_SECONDS per company; reused for 7 days.
NEWSROOM = os.getenv("NEWSROOM", "1") != "0"
NEWSROOM_REQUESTS = int(os.getenv("NEWSROOM_REQUESTS", "6"))
NEWSROOM_SECONDS = float(os.getenv("NEWSROOM_SECONDS", "10"))  # no request starts after it (each <= 10 s)
# Paid data providers (prospect/sources/theirstack.py, prospect/sources/tavily.py; docs/PROVIDERS.md).
# Each runs only when its key is set, only for criteria the free sources left open
# (prospect/retrieval.py), and only within its credit caps (prospect/sources/budget.py), which hold in
# the database: per provider per UTC month and per company per month. PAID_LOOKUPS:
#   off        never;
#   on_demand  only when the owner asks ("Research deeper" on a company), the default;
#   auto       also during research, for the owner's runs (an approved evaluation, or local use).
PAID_LOOKUPS = os.getenv("PAID_LOOKUPS", "on_demand").strip().lower()
THEIRSTACK_MONTHLY_CREDITS = float(os.getenv("THEIRSTACK_MONTHLY_CREDITS", "50"))
THEIRSTACK_CREDITS_PER_COMPANY = float(os.getenv("THEIRSTACK_CREDITS_PER_COMPANY", "6"))
TAVILY_MONTHLY_CREDITS = float(os.getenv("TAVILY_MONTHLY_CREDITS", "50"))
TAVILY_CREDITS_PER_COMPANY = float(os.getenv("TAVILY_CREDITS_PER_COMPANY", "3"))
DEEPER_PAGES = int(os.getenv("DEEPER_PAGES", "3"))  # pages a search may add for the model to read
FACT_SECONDS = float(os.getenv("FACT_SECONDS", "25"))  # the most research waits for them after its call
RESERVE_PER_FOLLOW_UP_USD = float(os.getenv("RESERVE_PER_FOLLOW_UP_USD", "0.003"))  # 2 pages, unknown criteria
FOLLOW_UP_SECONDS = 30  # time a follow-up needs, at least, before the turn's limit
# A turn runs inside one streaming request: stop calling tools in time to answer.
AGENT_TURN_SECONDS = int(os.getenv("AGENT_TURN_SECONDS", str(max(60, MAX_RUN_SECONDS - 25))))
# The reply's model call isn't started with less than this left before MAX_RUN_SECONDS (the host
# would cut the request off mid-call): the reply is then written from the stored results instead.
REPLY_MIN_SECONDS = 15


def openai_enabled():
    return bool(os.getenv("OPENAI_API_KEY"))
