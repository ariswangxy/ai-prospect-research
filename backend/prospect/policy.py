"""Business rules and cost control for one agent turn. No LLM here.

The agent decides what to do; this module decides what it may do. Every tool call is
checked here first, and a refusal goes back to the agent as the tool's result, so it
can explain or try something else. The rules don't depend on the model behaving.

Charging (visitor allowances, prospect/limits.py):
  - a turn costs one message;
  - the first paid tool in a turn (discover_companies, research_companies, find_contacts)
    costs one search instead: the message is given back, and the rest of that turn's
    paid tools are covered, so one end-to-end request is one search;
  - code holders aren't limited (allowance=None);
  - a visitor with no search left today (search_left() is False when the turn begins) gets
    no research at all that turn: no reading or saving the seller, no target, no paid tool,
    no web search and no grace steps. The agent answers from what is already known (the
    results table, the conversation), so a request it can't finish costs one short call.

Spending: every model call and tool reports its usage through record(). The agent's own
calls go to the daily ledger (kind "agent"); tool costs are already stored with the run
they belong to, so they only add to the turn's totals here. The daily cap
(access.spent_today, everything since midnight UTC) is checked before each paid tool.

Per turn: model calls, the agent's own web searches, website reads, discoveries and
companies researched are capped, and no paid tool starts after the turn's time limit or
once the turn has spent AGENT_MAX_TURN_USD. Until a paid tool has charged a search, the turn
may spend only AGENT_MAX_MESSAGE_TURN_USD (then a few steps that can only lead to a paid tool), so
free messages can't add up to the daily cap. Each paid tool reserves its worst case first
(room_usd) and shrinks to fit, so a single tool can't overshoot the ceiling either. Built-in web search is capped inside each model
call too (max_tool_calls), since one call can otherwise run many searches.
The agent's own web search is only for the seller: never for finding or judging prospects.
"""

import functools
import re
import threading
import time

from prospect import config
from prospect.access import OVER_BUDGET, record_spend, spent_today
from prospect.discovery import add_usage, same_org
from prospect.limits import MESSAGE, SEARCH, message as limit_message
from prospect.safety import domain_of, normalize_url
from prospect.state import find_segment, user_texts
from prospect.website import company_named, mentioned_domains, name_matches, said, site_root

PAID = {"discover_companies", "research_companies", "find_contacts"}
_ASKS_PERMISSION = re.compile(r"\b(would you like me to|do you want me to|shall i|should i (proceed|go ahead|continue)|"
                              r"want me to (proceed|go ahead|continue|start)|let me know if you('d| would) like me to)\b",
                              re.I)
FREE = {"read_website", "save_seller", "set_target", "query_results", "set_aside_evidence"}
# Once a free message's budget is used, the agent may still finish what paid work needs (save the
# seller, set the target) and start it, for at most GRACE_STEPS model calls; then it replies.
TO_PAID_WORK = {"save_seller", "set_target"}
GRACE_STEPS = 3
RETRY_SECONDS = 60  # a discovery retry (search, checks, research) needs about this long
# Free tools that only prepare research (the seller, the target): not offered to a visitor
# who has no search left, since the research they lead to can't start.
RESEARCH_PREP = {"read_website", "save_seller", "set_target"}
NO_SEARCH_NEXT = ("Don't start research this message: answer from the results table and the conversation, and "
                  "say new research is available again tomorrow, or with the sample.")


_MANY_SEGMENTS = re.compile(r"\b(all|both|every|each|multiple|several|other|remaining|rest of the|more)\b"
                            r"[^.?!]{0,30}\bsegments?\b|\bsegments?\b[^.?!]{0,15}\b(all|both|too|as well)\b", re.I)
_ORDINALS = ("first", "second", "third")


def asks_for_segment(message, segments, i):
    """The user's message asks for several segments, or for segment i (by name or 'the third')."""
    if _MANY_SEGMENTS.search(message or ""):
        return True
    text = (message or "").lower()
    if i < len(_ORDINALS) and re.search(rf"\b{_ORDINALS[i]}\b[^.?!]{{0,20}}\b(segment|one|kind|group)", text):
        return True
    if i < len(segments):
        words = [w for w in re.findall(r"[a-z0-9]+", segments[i]["target"]["segment"].lower()) if len(w) > 3]
        said = set(re.findall(r"[a-z0-9]+", text))
        return bool(words) and sum(w in said or w.rstrip("s") in said for w in words) >= max(1, 0.6 * len(words))
    return False


def _echoes(quote, texts):
    """The quote is the user's request, give or take a few words: at least 70% of its words
    (3+ letters) are in what they wrote."""
    words = [w for w in re.findall(r"[a-z0-9]+", (quote or "").lower()) if len(w) > 2]
    if not words:
        return False
    if said(quote, texts):
        return True
    written = set(re.findall(r"[a-z0-9]+", " ".join(texts).lower()))
    return sum(w in written for w in words) >= 0.7 * len(words)


class LimitReached(Exception):
    """The visitor has no messages left today. str(exc) is the message to show."""


def _locked(method):
    """Policy state changes one call at a time, so a check and its reservation are atomic even
    when tools run in parallel."""
    @functools.wraps(method)
    def run(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return run


class Policy:
    def __init__(self, store, session, allowance=None, clock=time.monotonic, spent=None, search_left=None):
        """allowance(kind) -> refund function, or None when none are left; None for
        code holders (unlimited). spent() -> today's spend in USD (default: from the store).
        search_left() -> whether the visitor has a search left today, without using one
        (None: assume so)."""
        self.store, self.session, self.allowance, self.clock = store, session, allowance, clock
        self.spent = spent or (lambda: spent_today(store))
        self.started = clock()
        self.usage = {}
        self.counts = {"steps": 0, "web_searches": 0, "reads": 0, "discoveries": 0, "researched": 0, "contacts": 0}
        self.charged = None  # MESSAGE or SEARCH once the turn is paid for
        self.targeted = False  # set_target was called this turn
        self.used = []         # tools allowed this turn, in order
        self.found = None      # companies the last discover_companies confirmed
        self.reviews = 0       # review() sends the agent back at most twice per turn
        self.setbacks = 0      # tool calls refused or failed this turn: a question may then be fair
        self.grace_steps = 0   # steps taken after the message budget ran out (see GRACE)
        self.segments_used = set()  # segments discovered or researched this turn (indexes)
        self.saved_at = None   # (reads, web searches) when save_seller last ran this turn
        self.search_left = search_left
        self.no_search = False  # set by begin(): this visitor can't start research this turn
        self.retry_refused = None  # why the last retry_discovery said no, for the user
        self.lock = threading.RLock()
        self.held = 0.0  # worst-case cost of research under way, not yet recorded (hold/release)
        self.searching = 0  # discovery searches under way (their cost isn't recorded until they end)
        self._refund = lambda: None

    # --- charging -------------------------------------------------------------
    def begin(self):
        """Take one message for this turn. Raises LimitReached when none are left."""
        if self.allowance is None:
            self.charged = MESSAGE
            return
        refund = self.allowance(MESSAGE)
        if refund is None:
            raise LimitReached(limit_message(MESSAGE))
        self.charged, self._refund = MESSAGE, refund
        self.no_search = self.search_left is not None and not self.search_left()

    def failed(self):
        """The turn broke before any paid work: give the message back."""
        if self.charged == MESSAGE:
            self._refund()
            self.charged = None

    def _charge_search(self):
        """The first paid tool of the turn: one search instead of the message."""
        if self.charged == SEARCH:
            return None
        if self.allowance is not None:
            refund = self.allowance(SEARCH)
            if refund is None:
                return limit_message(SEARCH)
            self._refund()  # the message is covered by the search
            self._refund = refund
        self.charged = SEARCH
        return None

    # --- limits -----------------------------------------------------------------
    def time_left(self):
        return config.AGENT_TURN_SECONDS - (self.clock() - self.started)

    def hard_time_left(self):
        """Seconds until the request itself is cut off (MAX_RUN_SECONDS), not the turn's tool limit."""
        return config.MAX_RUN_SECONDS - (self.clock() - self.started)

    def may_call_model(self):
        return self.counts["steps"] < config.AGENT_MAX_STEPS

    def spent_usd(self):
        return self.usage.get("cost_usd", 0)

    def budget(self):
        """This turn's ceiling: low until a paid tool has charged a search."""
        if self.charged == SEARCH:
            return config.AGENT_MAX_TURN_USD
        return min(config.AGENT_MAX_MESSAGE_TURN_USD, config.AGENT_MAX_TURN_USD)

    def over_turn_budget(self):
        return self.spent_usd() >= self.budget()

    def paid_only(self):
        """The message budget is used but the full one isn't: only a paid tool may follow."""
        return self.charged != SEARCH and self.over_turn_budget() and self.spent_usd() < config.AGENT_MAX_TURN_USD

    def must_reply(self):
        if self.spent_usd() >= config.AGENT_MAX_TURN_USD:
            return True
        # Grace steps lead to a paid tool: pointless when no search can pay for it.
        return self.paid_only() and (self.no_search or self.grace_steps >= GRACE_STEPS)

    def tool_names(self):
        """The function tools the agent is offered for its next call (None: all of them)."""
        if self.no_search:
            return FREE - RESEARCH_PREP
        if self.paid_only():
            return PAID | TO_PAID_WORK
        return None

    def room_usd(self):
        """What paid tools may still spend this turn, keeping enough for the reply and for the
        research under way (held)."""
        return max(0.0, config.AGENT_MAX_TURN_USD - self.spent_usd() - self.held - config.RESERVE_FOR_REPLY_USD)

    @_locked
    def hold(self, amount, companies):
        """Research is starting: count the companies now and keep their worst-case cost out of
        what anything else may spend, until release()."""
        self.held += amount
        self.counts["researched"] += companies

    @_locked
    def release(self, amount):
        """That research is done and its real cost recorded."""
        self.held = max(0.0, self.held - amount)

    def searches_left(self):
        """The agent's own web searches this turn: by count, and by what the budget still covers
        (each search is billed per call plus its search-content tokens)."""
        from prospect.pricing import estimate_cost
        per_search = config.WEB_SEARCH_PRICE_PER_CALL + estimate_cost(8000, 0, config.AGENT_MODEL)
        affordable = int(max(0.0, self.budget() - self.spent_usd()) // per_search)
        return max(0, min(config.AGENT_MAX_WEB_SEARCHES - self.counts["web_searches"], affordable))

    def may_search_web(self):
        """The agent's own web search is for learning about the seller. Once the seller is saved
        or a target is set, prospects come only from discover_companies and research_companies,
        so the agent can't find or judge companies outside the pipeline that checks them."""
        return (self.searches_left() > 0 and self.time_left() > 0 and not self.over_turn_budget()
                and not self.session.get("seller") and not self.targeted and not self.no_search)

    @_locked
    def check(self, tool, args):
        """None if the call may go ahead (and is paid for), else the reason it may not."""
        if tool not in PAID | FREE:
            return f"Unknown tool {tool}."
        if self.no_search and tool in PAID | RESEARCH_PREP:
            return f"{limit_message(SEARCH)} {NO_SEARCH_NEXT}"
        if self.time_left() <= 0:
            return "Out of time for this turn: report what's done so far."
        if tool in FREE - TO_PAID_WORK and self.paid_only():
            return ("This message's budget for reading and planning is used up: continue with discover_companies, "
                    "research_companies or find_contacts, or reply with what you have.")
        reason = getattr(self, f"_check_{tool}")(args)
        if reason is None and tool in PAID:
            if self.spent() >= config.MAX_DAILY_SPEND_USD:
                return OVER_BUDGET
            if self.spent_usd() >= config.AGENT_MAX_TURN_USD:
                return "This message's budget is used up: report what's done so far."
            if self.room_usd() < {"discover_companies": config.RESERVE_PER_DISCOVERY_CALL_USD
                                  + config.RESERVE_PER_RESEARCHED_USD,  # it researches what it finds
                                  "research_companies": config.RESERVE_PER_RESEARCHED_USD,
                                  "find_contacts": config.RESERVE_PER_CONTACT_COMPANY_USD}[tool]:
                return "Not enough of this message's budget is left for that: report what's done so far."
            reason = self._charge_search()
        if reason is None:
            self.targeted = self.targeted or tool == "set_target"
            if tool in ("discover_companies", "research_companies"):
                self.segments_used.add(self._segment_index(args))
            self.used.append(tool)
            if tool == "save_seller":
                self.saved_at = (self.counts["reads"], self.counts["web_searches"])
            key = {"read_website": "reads", "discover_companies": "discoveries", "find_contacts": "contacts"}.get(tool)
            if key:
                self.counts[key] += 1
        return reason

    def _check_read_website(self, args):
        if self.counts["reads"] >= config.AGENT_MAX_SITE_READS:
            return "Enough reading for this turn."
        domain = domain_of(normalize_url(args.get("url") or ""))
        if not domain:
            return "Not a website address."
        texts = user_texts(self.session)
        seller_site = domain_of(normalize_url((self.session.get("seller") or {}).get("website") or ""))
        allowed = {d for d in mentioned_domains(texts)} | ({seller_site} if seller_site else set())
        if any(same_org(domain, d) for d in allowed) or name_matches(domain, texts):
            return None
        return ("Only the seller's own website, or a website the user wrote, can be read: one whose name "
                "matches a company they named. Prospects are read by research_companies. "
                "Use web_search to learn about the company instead.")

    def _check_save_seller(self, args):
        texts = user_texts(self.session)
        site = domain_of(normalize_url(args.get("website") or ""))
        if company_named(args.get("company"), texts) or (site and (
                any(same_org(site, d) for d in mentioned_domains(texts)) or name_matches(site, texts))):
            if self.saved_at is not None and self.saved_at == (self.counts["reads"], self.counts["web_searches"]):
                return ("The seller is already saved this message, and nothing new was read since: don't save it "
                        "again. Continue with set_target, or reply.")
            return None
        return ("The seller must be a company the user named. Don't pick a seller for them: ask whom they "
                "sell for, or search without a seller.")

    def _check_set_target(self, args):
        named = (args.get("seller") or "").strip()
        known = (self.session.get("seller") or {}).get("company") or ""
        offered = (self.session.get("seller_offer") or {}).get("company") or ""
        known = known or (offered if offered and (company_named(named, [offered])
                                                  or company_named(offered, [named])) else "")
        if named and not (known and (company_named(named, [known]) or company_named(known, [named]))):
            return (f"{named} isn't saved yet. Call save_seller now with what the pages you read or the search "
                    f"results say {named} offers, citing them (read its website or search first if you haven't), "
                    "then call set_target again.")
        if not (args.get("segment") or "").strip():
            return "Name one kind of organisation to look for."
        if len([d for d in args.get("other_segments") or [] if isinstance(d, dict)]) > 2:
            return "At most 3 segments: the first and 2 others."
        if not args.get("criteria"):
            return "Give 3 to 5 criteria."
        return None

    def _check_query_results(self, args):
        return None if self.session.get("run_id") else "There are no results yet."

    def _check_set_aside_evidence(self, args):
        return self._check_query_results(args)

    def _unknown_segment(self, args):
        name = (args.get("segment") or "").strip()
        if name and find_segment(self.session, name) is None:
            names = [g["target"]["segment"] for g in self.session.get("segments") or []]
            return f"No segment is named {name!r}. The segments are: {'; '.join(names) or 'none yet'}."
        return None

    def _segment_index(self, args):
        name = (args.get("segment") or "").strip()
        found = find_segment(self.session, name) if name else None
        return found if found is not None else (self.session.get("segment") or 0)

    def _one_segment(self, args):
        """One segment is researched per message, unless the user asked for more than one or for
        this one: the others stay in the table, ready to search."""
        i = self._segment_index(args)
        if not self.segments_used or i in self.segments_used:
            return None
        segments = self.session.get("segments") or []
        if asks_for_segment((user_texts(self.session) or [""])[-1], segments, i):
            return None
        done = "; ".join(segments[j]["target"]["segment"] for j in sorted(self.segments_used) if j < len(segments))
        return (f"One customer segment is researched per message, and this one researched {done}. Reply with "
                "its results and offer the other segments: the user can ask for them (or for all of them).")

    def _check_discover_companies(self, args):
        if not self.session.get("icp") or not self.session.get("target"):
            return "Call set_target first: discovery needs a segment and criteria."
        if reason := self._unknown_segment(args) or self._one_segment(args):
            return reason
        if self.counts["discoveries"] >= config.AGENT_MAX_DISCOVERIES:
            return "No more discovery this turn: report what was found, and offer to search again."
        if self.counts["researched"] >= config.AGENT_MAX_RESEARCHED:
            return "Enough companies for this turn: report what was found."
        return None

    def _check_research_companies(self, args):
        if not self.session.get("icp"):
            return "Call set_target first: research needs criteria to score against."
        if reason := self._unknown_segment(args) or self._one_segment(args):
            return reason
        if self.counts["researched"] >= config.AGENT_MAX_RESEARCHED:
            return f"Up to {config.AGENT_MAX_RESEARCHED} companies are researched per message: report these first."
        return None

    def _check_find_contacts(self, args):
        if not _echoes(args.get("requested_by_user"), user_texts(self.session)[-3:]):
            return ("Contacts are found only when the user asks for them: requested_by_user must quote "
                    "their words. Offer it instead.")
        if not self.session.get("run_id"):
            return "Research companies first."
        if self.counts["contacts"]:
            return "Contacts were already searched this turn: report them."
        return None

    # --- the reply ------------------------------------------------------------------
    def review(self, reply, content=None):
        """A reason to send the agent back to work before its reply goes out, or None.
        Checks the shape of the turn (permission questions, a workflow that stopped between
        stages) and, through content(reply), claims the stored records don't support. At most
        twice per turn, so it can't loop."""
        if self.reviews >= 2 or not self.may_call_model() or self.time_left() <= 0 or self.over_turn_budget():
            return None
        reason = self._shape(reply) if not self.no_search else None  # without search, nothing to continue with
        if reason is None and content is not None:
            reason = content(reply)
        self.reviews += reason is not None
        return reason

    def _shape(self, reply):
        used = set(self.used)
        reason = None
        if _ASKS_PERMISSION.search(reply) and not self.setbacks:
            reason = "Don't ask for permission or confirmation: do what the user asked with the tools, then reply."
        elif used & {"read_website", "save_seller"} and not used & {"set_target", "query_results"} \
                and not reply.rstrip().endswith("?"):
            reason = ("You stopped after researching the seller. Continue: set_target, discover_companies, "
                      "research_companies, then reply with the results.")
        elif "set_target" in used and not used & {"discover_companies", "research_companies"}:
            reason = "Continue: discover_companies (or research_companies for websites the user gave), then reply."
        elif self.found == 0 and self.counts["discoveries"] < config.AGENT_MAX_DISCOVERIES:
            reason = ("discover_companies confirmed no websites. Try it once more with a different search_query "
                      "(other words for the same kind of organisation), then research what it finds.")
        return reason

    @_locked
    def retry_discovery(self):
        """Take the turn's next discovery for a retry inside discover_companies, atomically: only if
        the turn has one left, its budget covers a discovery and a researched company, there's time
        and the daily cap isn't reached. True if taken; otherwise retry_refused says why."""
        self.retry_refused = self._retry_refusal()
        if self.retry_refused:
            return False
        self.counts["discoveries"] += 1
        return True

    def _retry_refusal(self):
        """Why a second search can't run now, in words for the user, or None if it can."""
        if self.no_search:
            return "web search is off for this message"
        if self.counts["discoveries"] >= config.AGENT_MAX_DISCOVERIES:
            return f"this message already used its {config.AGENT_MAX_DISCOVERIES} searches"
        if self.spent() >= config.MAX_DAILY_SPEND_USD:
            return "today's spending cap is reached"
        if self.room_usd() < config.RESERVE_PER_DISCOVERY_CALL_USD + config.RESERVE_PER_RESEARCHED_USD:
            return "this message's spending limit doesn't cover another search"
        if self.time_left() < RETRY_SECONDS:
            return "not enough time was left in this message for another search"
        return None

    def research_room(self):
        return max(0, config.AGENT_MAX_RESEARCHED - self.counts["researched"])

    @_locked
    def take_follow_up(self, waiting=0):
        """Hold one follow-up's worst-case cost, atomically, if the turn can spare it: finding and
        researching companies come first, so what a search under way and the `waiting` companies
        (found, not yet researched) may cost stays out of reach. Also needs time and the daily cap.
        True if held: release it with the research (see release)."""
        keep = (config.RESERVE_PER_RESEARCHED_USD * min(waiting, self.research_room())
                + (config.RESERVE_PER_DISCOVERY_CALL_USD if self.searching else 0))
        if (self.room_usd() - keep < config.RESERVE_PER_FOLLOW_UP_USD
                or self.time_left() < config.FOLLOW_UP_SECONDS or self.spent() >= config.MAX_DAILY_SPEND_USD):
            return False
        self.held += config.RESERVE_PER_FOLLOW_UP_USD
        self.counts["follow_ups"] = self.counts.get("follow_ups", 0) + 1
        return True

    # --- accounting ---------------------------------------------------------------
    @_locked
    def model_call(self, usage):
        """One call of the agent's own model: counted, and added to today's spend."""
        self.counts["steps"] += 1
        self.counts["web_searches"] += usage.get("web_searches", 0)
        self.record(usage, ledger=True)

    @_locked
    def record(self, usage, ledger=False):
        """Add usage to this turn's totals (and the session's). ledger: spending that isn't
        stored with a run, so the daily cap must hear about it here."""
        if not usage:
            return
        add_usage(self.usage, usage)
        self.session["usage"] = add_usage(dict(self.session.get("usage") or {}), usage)
        if ledger:
            record_spend(self.store, "agent", usage)


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
NO_EMAIL = "[no published email]"


LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https?://[^\s)]+)\)|(?<![\w/(])(https?://[^\s)\]>\"']+)")


def ground_links(text, known_sites):
    """Keep links only to sites this conversation's tools saw (or the user wrote): a Markdown link
    to any other site becomes its label, a bare address its plain domain (the page doesn't make
    that clickable). A backstop against made-up URLs, like ground_emails for addresses."""
    roots = {site_root(d) for d in known_sites if d}

    def domain(url):
        try:
            return domain_of(url)
        except ValueError:  # malformed, e.g. 'https://([acme.com](…' : no site, so never a link
            return ""

    def known(url):
        root = site_root(domain(url))
        return bool(root) and root in roots

    def fix(m):
        label, url, bare = m.group(1), m.group(2), m.group(3)
        if bare:
            trail = re.search(r"[.,;:!?]+$", bare)  # sentence punctuation isn't part of the address
            core = bare[:trail.start()] if trail else bare
            plain = domain(core) or core.split("://", 1)[1]
            return (core if known(core) else plain) + (trail.group(0) if trail else "")
        return m.group(0) if known(url) else label
    return LINK.sub(fix, text or "")


def ground_emails(text, known):
    """Remove every email address the tools didn't return (or the user didn't write) from a
    reply. A backstop: the instructions already forbid guessing, this makes it certain."""
    known = {e.lower() for e in known}
    return EMAIL.sub(lambda m: m.group(0) if m.group(0).lower() in known else NO_EMAIL, text or "")
