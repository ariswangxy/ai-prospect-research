"""Server-side conversation state for the research agent: one JSON document per session.

The browser sends only {session_id, message}. Everything the agent knows lives here, so
a follow-up ("try hospitals instead", "add acme.com") builds on what earlier turns
learned, and nobody can forge earlier turns:

    messages     [{role: "user"|"assistant", text, at}]  the conversation, newest last
    seller       {company, website, summary, facts: [{text, source_url, verified}]} | None
                 what the user sells for; facts come from pages read or search results
    target       {segment, offering, need, location, exclude, why} | None  who to look for
    icp          ICP dict | None                           the weighted criteria in use
    run_id       the results table being filled (one run per target and criteria)
    segments     [{target, icp, run_id, buyer_roles}]: the distinct customer segments set_target
                 proposed, each with its own criteria and results table. target, icp, run_id and
                 buyer_roles above are always those of segments[segment], the one in use
    segment      index of the segment in use
    runs         every run of this session, oldest first
    sources      web search result URLs seen in this session (facts may cite them)
    pages_read   pages the agent read with read_website (quotes on them are checkable)
    owner_links  same-name sites the pages read link or redirect to, "acme.ai<acme.com": acme.ai
                 belongs to whoever owns acme.com (which sites count as the seller's own)
    assumptions  what the agent assumed instead of asking
    buyer_roles  job titles the agent recommends contacting at the target (no extra cost:
                 chosen with the target)
    next         the next step offered: one question, the action a "yes" means, up to three
                 quick-reply chips (prospect/conversation.py). Assistant messages keep the question
                 they asked as `ask`
    usage        totals for the whole session: calls, tokens, searches, cost
"""

import re
import time
import uuid

MAX_MESSAGES = 40
MAX_SOURCES = 200


def new_session(session_id=None):
    return {"id": session_id or uuid.uuid4().hex[:16], "created_at": time.time(), "messages": [],
            "seller": None, "target": None, "icp": None, "run_id": None, "runs": [],
            "sources": [], "pages_read": [], "owner_links": [], "assumptions": [], "buyer_roles": [], "segments": [],
            "segment": 0, "usage": {}}


def load(store, session_id):
    """The session, or a new one: under the given id if it's well formed but not saved
    yet (a greeting doesn't save one), else under a new id."""
    valid = bool(session_id) and re.fullmatch(r"[a-f0-9]{8,32}", session_id) is not None
    found = store.get_session(session_id) if valid else None
    return found or new_session(session_id if valid else None)


SEGMENT_KEYS = ("target", "icp", "run_id", "buyer_roles")


def sync_segment(session):
    """Write the segment in use back into its place in segments (the top-level fields are
    where tools and endpoints change it: a new results table, edited criteria)."""
    segments, i = session.get("segments") or [], session.get("segment") or 0
    if 0 <= i < len(segments):
        segments[i].update({k: session.get(k) for k in SEGMENT_KEYS})


def use_segment(session, i):
    """Make segments[i] the one in use: its target, criteria, results table and roles."""
    sync_segment(session)
    session["segment"] = i
    session.update({k: session["segments"][i].get(k) for k in SEGMENT_KEYS})


def find_segment(session, name):
    """The index of the segment named so (case and spacing ignored), or None."""
    norm = lambda t: " ".join((t or "").lower().split())  # noqa: E731
    return next((i for i, s in enumerate(session.get("segments") or [])
                 if norm(s["target"]["segment"]) == norm(name)), None)


def save(store, session):
    sync_segment(session)
    session["messages"] = session["messages"][-MAX_MESSAGES:]
    session["sources"] = session["sources"][-MAX_SOURCES:]
    session["pages_read"] = session["pages_read"][-MAX_SOURCES:]
    session["owner_links"] = session.get("owner_links", [])[-MAX_SOURCES:]
    store.put_session(session)


def add_message(session, role, text):
    session["messages"].append({"role": role, "text": text, "at": time.time()})


def remember(session, key, urls):
    for url in urls:
        if url and url not in session[key]:
            session[key].append(url)


def user_texts(session):
    return [m["text"] for m in session["messages"] if m["role"] == "user"]


def public_view(session):
    """What the browser may see: everything but internal bookkeeping."""
    view = {k: session[k] for k in ("id", "messages", "seller", "target", "icp", "run_id", "runs",
                                    "assumptions", "usage")}
    sync_segment(session)
    segments = [{**s["target"], "run_id": s.get("run_id")} for s in session.get("segments") or []]
    from prospect.conversation import public
    return {**view, "buyer_roles": session.get("buyer_roles") or [], "segments": segments,
            "segment": session.get("segment") or 0, "next": public(session.get("next"))}
