"""Conversation-first next steps. No LLM here.

After every turn the app offers one next step: a short question and up to three quick-reply
chips, worked out from what the session and its results table already hold (fits, contacts,
emails, segments). The question's action is kept in the session (`next.pending`), so a reply
such as "yes", "all of them", "only high fit" or "export" is carried out without asking the
model what it meant, and costs only what the action itself costs.

    refresh(session, store)                   the next step for the current state, kept in session["next"]
    resolve(text, session, store, chip=None)  what a message asks for, when this module can tell (a Step),
                                              else None: the agent decides, as before

A chip and the toolbar run the same actions (api.py): a contact search is the Find contacts
button's search, a segment switch is the segment menu's, a weight change is the criteria
editor's rescore, an export is the Export button's file. Nothing here spends money: a Step says
what to do and what it costs, and api.py charges and runs it.

Steps (Step.kind):
    reply     free: a short answer (declined, nothing to do, already done)
    ui        free: filter the table, show people or companies, export, open the criteria editor,
              look up missing emails (owner only, in the browser)
    segment   free: switch to another segment's table
    rescore   free: new weights or a changed requirement for the same criteria
    confirm   free: a paid change waits for a yes (changed criteria research the companies again)
    contacts  paid, one search: find contacts at the chosen companies
    research  paid, one search: research the same companies against changed criteria
    agent     paid as an agent turn: finding companies needs the model to write the search

session["next"]:
    key       which state it was worked out for (results, contacts, segment, criteria)
    question  the one question asked, or None
    pending   the chip id a "yes" means, or None
    chips     [{id, label, message, paid}] (at most 3)
    declined  chip ids the user said no to, for this key (not offered again until the state changes)
    draft     a confirm step's changed criteria (ICP dict), until answered
"""

import copy
import dataclasses
import hashlib
import json
import re

from prospect import config
from prospect.recovery import interrupted
from prospect.research import FINISHED, run_view

MAX_CHIPS = 3
FIT_WORD = {"High": "high-fit", "Medium": "medium-fit"}


@dataclasses.dataclass
class Step:
    kind: str
    id: str
    reply: str = ""
    ui: dict | None = None
    message: str | None = None     # agent: the request the turn carries out ("Search outpatient clinics")
    domains: list | None = None    # contacts
    persona: str | None = None     # contacts
    icp: dict | None = None        # rescore, research, confirm
    segment: int | None = None     # segment


# ---------------------------------------------------------------------------
# Reading the state
# ---------------------------------------------------------------------------

def _view(session, store):
    run = store.get_run(session["run_id"]) if session.get("run_id") else None
    return run_view(run, store) if run else None


def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _short(text, limit=30):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def state_key(session, view):
    """What the next step depends on. Messages are left out: a question answered in words
    doesn't change what comes next, and a "no" holds until the results change."""
    companies = (view or {}).get("companies") or []
    job = (view or {}).get("contacts_job") or {}
    parts = [session.get("run_id"), session.get("segment"),
             [g.get("run_id") for g in session.get("segments") or []],
             sorted((c["domain"], c["status"], c.get("fit"), bool(c.get("refining"))) for c in companies),
             len((view or {}).get("contacts") or []), sum(bool(c.get("email")) for c in (view or {}).get("contacts") or []),
             job.get("started_at"), job.get("state"),
             [(c["id"], c["weight"], c.get("required")) for c in (session.get("icp") or {}).get("criteria") or []],
             interrupted(session)]
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def _agent_asked(session):
    """The agent's own last reply asked something: its question is the one to answer."""
    last = next((m for m in reversed(session.get("messages") or []) if m["role"] in ("user", "assistant")), None)
    return (bool(last) and last["role"] == "assistant" and not last.get("by")  # the app's own replies never ask
            and last["text"].rstrip().endswith("?"))


def _done(view):
    return [c for c in (view or {}).get("companies") or [] if c["status"] == "done" and not c.get("refining")]


def _by_fit(view, fit):
    return [c for c in _done(view) if c.get("fit") == fit]


def _qualified(view):
    """The companies worth contacting: High, else Medium."""
    return _by_fit(view, "High") or _by_fit(view, "Medium")


def _covered(view):
    job = (view or {}).get("contacts_job") or {}
    return set(job.get("companies") or {})


def _roles(session):
    return [r for r in session.get("buyer_roles") or [] if r]


def _whom(session):
    roles = _roles(session)
    if 1 <= len(roles) <= 2:
        return "the " + " or ".join(roles)
    return "decision-makers"


def _segments(session):
    """(index, segment) of the other segments: searched ones first."""
    cur = session.get("segment") or 0
    others = [(i, g) for i, g in enumerate(session.get("segments") or []) if i != cur and g.get("target")]
    return sorted(others, key=lambda x: not x[1].get("run_id"))


# ---------------------------------------------------------------------------
# Chips
# ---------------------------------------------------------------------------

def chip(id, label, message, paid=False):
    return {"id": id, "label": label, "message": message, "paid": paid}


def _contacts_chip(session, view, scope):
    fit = {"high": "High", "medium": "Medium"}.get(scope)
    n = len(_by_fit(view, fit)) if fit else len(_more_domains(view)) if scope == "more" else len(_done(view))
    where = {"high": f"the {_plural(n, 'high-fit company', 'high-fit companies')}",
             "medium": f"the {_plural(n, 'medium-fit company', 'medium-fit companies')}",
             "more": f"{_plural(n, 'more company', 'more companies')}",
             "all": f"all {_plural(n, 'company', 'companies')}"}[scope]
    label = "Find contacts at more" if scope == "more" else "Find decision-makers"
    return chip(f"contacts:{scope}", label, f"Find decision-makers at {where}", paid=True)


def _segment_chip(i, g):
    name = g["target"]["segment"]
    if g.get("run_id"):
        return chip(f"segment:{i}", f"Show {_short(name, 24)}", f"Show {name}")
    return chip(f"search:{i}", f"Search {_short(name, 22)}", f"Search {name}", paid=True)


def _more_chip(session):
    segment = (session.get("target") or {}).get("segment") or "companies like these"
    return chip("more", "Find more companies", f"Find more {segment}", paid=True)


EDIT_CHIP = chip("edit", "Edit criteria", "Edit the criteria")
EXPORT_COMPANIES = chip("export:companies", "Export companies", "Export the companies as CSV")
EXPORT_CONTACTS = chip("export:contacts", "Export contacts", "Export the contacts as CSV")
CONTINUE_CHIP = chip("continue", "Continue", "Continue")


def _more_domains(view):
    """Companies worth contacting that no contact search covered yet: High and Medium."""
    covered = _covered(view)
    return [c["domain"] for c in _done(view) if c.get("fit") in ("High", "Medium") and c["domain"] not in covered]


def suggest(session, view, declined=()):
    """The next step: {question, pending, chips}. Nothing while work is under way, when the agent
    asked its own question, or before there is a target to work on."""
    empty = {"question": None, "pending": None, "chips": []}
    if interrupted(session):
        return {**empty, "chips": [CONTINUE_CHIP]}
    if _agent_asked(session) or not session.get("target"):
        return empty
    companies = (view or {}).get("companies") or []
    job = (view or {}).get("contacts_job") or {}
    if any(c["status"] not in FINISHED or c.get("refining") for c in companies) or job.get("state") == "running":
        return empty

    question, pending, chips = None, None, []
    others = _segments(session)
    unsearched = [(i, g) for i, g in others if not g.get("run_id")]
    segment = session["target"]["segment"]
    done = _done(view)
    high, medium = _by_fit(view, "High"), _by_fit(view, "Medium")
    contacts = (view or {}).get("contacts") or []

    if not companies:  # a segment chosen, its table empty
        question, pending = f"Search {segment}?", f"search:{session.get('segment') or 0}"
        chips = [chip(pending, f"Search {_short(segment, 22)}", f"Search {segment}", paid=True)]
        chips += [_segment_chip(i, g) for i, g in others]
    elif not job:  # after company research
        if not done:
            question = "None of these websites could be read. Search again with other wording?"
            pending, chips = "more", [_more_chip(session)]
            chips += [_segment_chip(i, g) for i, g in unsearched[:1]] + [EDIT_CHIP]
        elif high or medium:
            fit = "High" if high else "Medium"
            n = len(high or medium)
            question = (f"Find {_whom(session)} at the "
                        f"{_plural(n, FIT_WORD[fit] + ' company', FIT_WORD[fit] + ' companies')}?")
            pending = "contacts:high" if high else "contacts:medium"
            chips = [_contacts_chip(session, view, "high" if high else "medium")]
            if high and len(high) < len(done):
                chips.append(chip("filter:High", "Only high fit", "Show only high-fit companies"))
            if len(done) < 3 or not unsearched:
                chips.append(_more_chip(session))
            chips += [_segment_chip(i, g) for i, g in others]
        else:  # researched, but nothing qualifies
            if unsearched:
                i, g = unsearched[0]
                question = f"None of these is a high or medium fit yet. Try {g['target']['segment']}?"
                pending = f"search:{i}"
                chips = [_segment_chip(i, g), EDIT_CHIP, _more_chip(session)]
            else:
                question = "None of these is a high or medium fit yet. Search again with other wording?"
                pending = "more"
                chips = [_more_chip(session), EDIT_CHIP] + [_segment_chip(i, g) for i, g in others]
    else:  # after a contact search
        more = _more_domains(view)
        with_email = [c for c in contacts if c.get("email")]
        if more:
            question = f"Find contacts at the {_plural(len(more), 'other qualified company', 'other qualified companies')}?"
            pending = "contacts:more"
            chips = [_contacts_chip(session, view, "more")]
            if contacts:
                chips.append(EXPORT_CONTACTS)
        elif contacts:
            question = (f"Export the {_plural(len(with_email), 'contact')} with work emails?" if with_email
                        else f"Export the {_plural(len(contacts), 'contact')}?")
            pending = "export:contacts"
            chips = [EXPORT_CONTACTS]
        else:
            question = "No one matching was found on these websites. Look for other roles, or find more companies?"
            chips = [_more_chip(session)]
        chips += [_segment_chip(i, g) for i, g in unsearched[:1]] or [_more_chip(session)]
        if not contacts:
            chips.append(EXPORT_COMPANIES)

    if pending in declined:
        question, pending = None, None
    seen, kept = set(), []
    for c in chips:
        if c["id"] not in seen and c["id"] not in declined:
            seen.add(c["id"])
            kept.append(c)
    return {"question": question, "pending": pending, "chips": kept[:MAX_CHIPS]}


def refresh(session, store, keep_confirm=False):
    """Work out the next step for the session's current state and keep it in session["next"].
    A "no" holds while the state is the same. keep_confirm: a confirmation waiting for its answer
    stays (a reload); after any other message it is dropped."""
    view = _view(session, store)
    key = state_key(session, view)
    prev = session.get("next") or {}
    same = prev.get("key") == key
    if keep_confirm and same and prev.get("draft"):
        return prev
    declined = list(prev.get("declined") or []) if same else []
    session["next"] = {**suggest(session, view, declined), "key": key, "declined": declined}
    return session["next"]


def decline(session):
    """The user said no to the pending step: don't offer it again until the state changes."""
    nxt = session.get("next") or {}
    if nxt.get("pending"):
        nxt["declined"] = list(dict.fromkeys([*(nxt.get("declined") or []), nxt["pending"]]))
    nxt.update(pending=None, question=None, draft=None)
    session["next"] = nxt


def public(nxt):
    """What the browser may see of the next step."""
    nxt = nxt or {}
    return {"question": nxt.get("question"), "pending": nxt.get("pending"), "chips": nxt.get("chips") or []}


# ---------------------------------------------------------------------------
# Understanding a reply
# ---------------------------------------------------------------------------

def _clean(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%&'-]", " ", (text or "").lower())).strip()


AFFIRM = re.compile(
    r"(yes|yeah|yep|yup|ya|y|sure|ok|okay|k|alright|all right|absolutely|definitely|of course|go|go ahead|"
    r"do it|do that|please do|please|yes please|sure thing|sounds good|let'?s do it|let'?s go|go for it|"
    r"proceed|continue|carry on|go on|keep going|that one|yes do it|why not)"
    r"( (please|thanks|thank you|then|now|do it|go ahead|sure|that|for them|for those))*")
NEGATE = re.compile(r"(no|nope|nah|not now|not yet|no thanks|no thank you|skip|skip it|later|maybe later|"
                    r"don'?t|do not|stop|cancel|never mind|nevermind|not really|keep (them|it|the criteria))"
                    r"( (thanks|thank you|for now|please))*")
ALL = re.compile(r"(yes )?((for |at )?(all|every|each)( of)?( them| those| these| the companies| companies| ones| one)?|"
                 r"everyone|everything|the lot)( please)?")
_FITS = {"high": "High", "medium": "Medium", "low": "Low", "needs review": "Needs review", "review": "Needs review"}
FIT_ONLY = re.compile(r"\b(only|just|filter|show|keep|narrow|see|view|list)\b|\b(only|ones|fits?)$")
EXPORT = re.compile(r"\b(export|download|csv|spreadsheet|excel)\b")
CONTACT_WORDS = re.compile(r"\b(contacts?|people|persons?|decision[- ]?makers?|leads?|emails?|names?)\b")
GENERIC_CONTACTS = re.compile(
    r"^(please )?(find|get|look for|search for|show me|who are|identify)( the| me)? "
    r"(decision[- ]?makers?|contacts?|people|buyers?|leads)"
    r"( (at|for|in) (the |all |all the |these |those |them|their )?"
    r"(high[- ]?fit|medium[- ]?fit|qualified|top|best|selected|ticked|remaining|other|more)?"
    r" ?(ones|companies|prospects|firms|organi[sz]ations|them)?)?( too| as well)?( please)?$")
HUNTER = re.compile(r"\b(hunter|enrich(ment)?|missing (work )?emails?|look ?up (the |their )?(missing )?(work )?emails?|"
                    r"(find|get|verify) (the |their |missing |more )*(work )?emails?)\b")
VIEW = re.compile(r"^(show|open|view|go to|switch to|back to|see)( me)?( the)? "
                  r"(people|contacts|persons|companies|prospects|results|table)( tab| table| list)?$")
SHOW_ALL = re.compile(r"^(show|list|see)( me)? (all|everything|all companies|all of them|all the companies)$|"
                      r"^(clear|remove|reset)( the)? (filters?)$")
MORE = re.compile(r"^(please )?((find|get|search for|show|look for|give me) )?(some )?(more|additional|other|new)"
                  r"( (companies|prospects|results|firms|organi[sz]ations|leads|ones|like these|like them))?( please)?$")
EDIT = re.compile(r"\b(edit|change|adjust|tweak|update|open)( the)? (criteria|scoring|weights)\b|"
                  r"^(add|new) (a )?criteri(on|a)\b|\badd (a )?criteri(on|a)\b")
SWITCH = re.compile(r"\b(switch|go|move|change|back)( back)? to\b|^(show|open|view|use)\b")
SEARCH = re.compile(r"\b(search|find|research|look for|discover|try)\b")
QUESTION = re.compile(r"\?\s*$|^(why|what|how|which|who|whom|whose|when|where|is|are|was|were|does|do|did|"
                      r"can|could|should|would|will|has|have|tell me|explain)\b")
YES_BUT = re.compile(r"^(yes|yeah|yep|sure|ok|okay|go ahead|please)\b(,)? (but )?(only |just )?(for |at )?(the )?")
_ORDINAL = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "other": None, "next": None}


def _segment_named(text, session):
    """The segment the text names: by its words, or 'the second segment'. None if none or unclear."""
    t = _clean(text)
    segments = session.get("segments") or []
    m = re.search(r"\b(first|1st|second|2nd|third|3rd|other|next)\b (segment|one|group|kind)", t)
    if m:
        i = _ORDINAL[m.group(1)]
        if i is None:
            others = [j for j, _ in _segments(session)]
            return others[0] if others else None
        return i if i < len(segments) else None
    words = re.findall(r"[a-z0-9]+", t)
    scores = []
    for i, g in enumerate(segments):
        name = [w for w in re.findall(r"[a-z0-9]+", g["target"]["segment"].lower()) if len(w) > 3]
        if name:
            scores.append((sum(_same_word(w, words) for w in name) / len(name), i, g))
    scores.sort(key=lambda x: -x[0])
    if not scores or scores[0][0] < 0.5 or (len(scores) > 1 and scores[1][0] == scores[0][0]):
        return None
    _, i, g = scores[0]
    # Only a segment command: any other word ("in Texas", "with 50 staff") is a new request for the agent.
    name = set(re.findall(r"[a-z0-9]+", g["target"]["segment"].lower()))
    if any(w not in COMMAND_WORDS and not _same_word(w, name) for w in words):
        return None
    return i


COMMAND_WORDS = {"search", "find", "research", "look", "for", "the", "a", "an", "try", "switch", "to", "go", "back",
                 "show", "open", "view", "use", "see", "segment", "me", "please", "instead", "now", "then", "let's",
                 "lets", "move", "change", "on", "at", "of", "and", "for", "segment's", "table", "tab", "results"}


def _same_word(w, words):
    return any(w == x or w.rstrip("s") == x.rstrip("s") for x in words)


def _fits(t):
    found = [v for k, v in _FITS.items() if re.search(rf"\b{k}[- ]?(fit|fits|priority|match|ones)?\b", t)]
    return list(dict.fromkeys(found))


def _criterion(text, icp):
    """The one criterion the text names, by its label's words."""
    t = set(re.findall(r"[a-z0-9]+", text.lower()))
    hits = []
    for c in (icp or {}).get("criteria") or []:
        words = [w for w in re.findall(r"[a-z0-9]+", c["label"].lower()) if len(w) > 2 and w not in ("and", "the", "for")]
        if words and sum(w in t or w.rstrip("s") in t for w in words) >= max(1, round(0.6 * len(words))):
            hits.append(c)
    return hits[0] if len(hits) == 1 else None


def rebalance(icp, cid, weight):
    """The criteria with one weight set and the others scaled to keep the total at 100."""
    icp = copy.deepcopy(icp)
    weight = max(0, min(100, int(weight)))
    rest = [c for c in icp["criteria"] if c["id"] != cid]
    left, before = 100 - weight, sum(c["weight"] for c in rest)
    for c in icp["criteria"]:
        if c["id"] == cid:
            c["weight"] = weight
    if rest:
        for c in rest:
            c["weight"] = round(c["weight"] * left / before) if before else left // len(rest)
        drift = left - sum(c["weight"] for c in rest)
        max(rest, key=lambda c: c["weight"])["weight"] += drift
    return icp


WEIGHT = re.compile(r"\b(set|make|change|give|put|weight|weigh|increase|raise|lower|decrease|reduce|bump)\b"
                    r".*?\b(\d{1,3})\s*%?|\bto (\d{1,3})\s*%?$")
REQUIRED = re.compile(r"\b(make|set|mark)\b.*\b(required|a requirement|mandatory|a must|optional|a signal|not required)\b")
REMOVE = re.compile(r"^(please )?(remove|drop|delete|ignore|exclude|get rid of)( the)? (.+?)( criterion| criteria)?$")


def _criteria_step(text, session, view):
    """A change to the criteria said in words: a weight, required or not, or removing one."""
    icp = session.get("icp")
    if not icp or not view or not _done(view):
        return None
    t = _clean(text)
    if m := REMOVE.match(t):
        c = _criterion(m.group(4), icp)
        if not c:
            return None
        if len(icp["criteria"]) < 2:
            return Step("reply", "criteria", "That's the only criterion: edit it instead.", ui={"type": "edit_criteria"})
        draft = copy.deepcopy(icp)
        draft["criteria"] = [x for x in draft["criteria"] if x["id"] != c["id"]]
        total = sum(x["weight"] for x in draft["criteria"]) or 1
        for x in draft["criteria"]:
            x["weight"] = round(x["weight"] * 100 / total)
        draft["criteria"][0]["weight"] += 100 - sum(x["weight"] for x in draft["criteria"])
        n = len(view["companies"])
        return Step("confirm", "criteria:confirm", icp=draft,
                    reply=f"Removing {c['label']} means researching the {_plural(n, 'company', 'companies')} again "
                          "(1 search; cached pages are reused).")
    if m := REQUIRED.search(t):
        c = _criterion(t, icp)
        if not c:
            return None
        on = m.group(2) in ("required", "a requirement", "mandatory", "a must")
        if bool(c.get("required")) == on:
            return Step("reply", "criteria", f"{c['label']} is already {'required' if on else 'a signal'}.")
        draft = copy.deepcopy(icp)
        next(x for x in draft["criteria"] if x["id"] == c["id"])["required"] = on
        return Step("rescore", "criteria", icp=draft,
                    reply=f"{c['label']} is now {'required' if on else 'a signal, not required'}. Rescored, no new research.")
    if m := WEIGHT.search(t):
        n = int(m.group(2) or m.group(3))
        c = _criterion(t, icp)
        if not c or n > 100:
            return None
        if c["weight"] == n:
            return Step("reply", "criteria", f"{c['label']} already weighs {n}.")
        draft = rebalance(icp, c["id"], n)
        return Step("rescore", "criteria", icp=draft,
                    reply=f"{c['label']} now weighs {n}; the others were scaled to total 100. Rescored, no new research.")
    return None


def resolve(text, session, store, chip_id=None, selected=()):
    """What this message asks for, when it is one of the app's own actions or a short answer to the
    pending question. None: hand it to the agent (or small talk) as before."""
    view = _view(session, store)
    nxt = session.get("next") or {}
    current = nxt if nxt.get("key") == state_key(session, view) else suggest(session, view)
    pending = current.get("pending")
    if chip_id:
        offered = {c["id"] for c in current.get("chips") or []} | {"criteria:confirm", "criteria:keep"}
        if chip_id in offered or chip_id.split(":")[0] in ("filter", "export", "view", "edit", "segment", "search"):
            step = step_for(chip_id, session, view, nxt, selected)
            if step:
                return step
        # A chip from an older state: read its words like anything typed.
    t = _clean(text)
    if not t:
        return None

    if nxt.get("draft") and nxt.get("pending") == "criteria:confirm":
        if AFFIRM.fullmatch(t):
            return step_for("criteria:confirm", session, view, nxt, selected)
        if NEGATE.fullmatch(t):
            return Step("reply", "criteria:keep", "OK, the criteria stay as they are.")

    if pending and AFFIRM.fullmatch(t):
        return step_for(pending, session, view, nxt, selected)
    if (pending or current.get("question")) and NEGATE.fullmatch(t):
        return Step("reply", "decline", "OK.")
    if current.get("question") and AFFIRM.fullmatch(t):  # a question with several answers: which one?
        return Step("reply", "ambiguous", "Which would you like? Pick one below, or say it in your own words.")
    if ALL.fullmatch(t):
        if pending and pending.startswith("contacts:"):
            return step_for("contacts:all", session, view, nxt, selected)
        if view and view["companies"]:
            return step_for("filter:all", session, view, nxt, selected)
        return None

    if EXPORT.search(t):
        if CONTACT_WORDS.search(t):
            kind = "verified" if "verified" in t else "all" if re.search(r"\ball\b", t) else "email"
            return step_for(f"export:contacts:{kind}", session, view, nxt, selected)
        # "export" alone: the contacts once there are some (the step after finding them), else the companies.
        if re.search(r"\b(compan|prospects|results|table|firms|organi)", t) or not (view or {}).get("contacts"):
            fits = _fits(t)
            return step_for("export:companies" + (":" + ",".join(fits) if fits else ""), session, view, nxt, selected)
        return step_for("export:contacts", session, view, nxt, selected)

    if HUNTER.search(t) and not GENERIC_CONTACTS.match(t):
        return step_for("hunter", session, view, nxt, selected)

    if GENERIC_CONTACTS.match(t) and view and _done(view):
        if re.search(r"\b(all|every)\b", t):
            scope = "all"
        elif re.search(r"\b(selected|ticked)\b", t) and selected:
            scope = "selected"
        elif re.search(r"\b(remaining|other|more)\b", t):
            scope = "more"
        elif re.search(r"\bmedium\b", t):
            scope = "medium"
        elif re.search(r"\bhigh\b", t):
            scope = "high"
        else:
            scope = "selected" if selected else ("high" if _by_fit(view, "High") else "medium")
        return step_for(f"contacts:{scope}", session, view, nxt, selected)

    asking = bool(QUESTION.search(text.strip().lower()))  # a question about the results: the agent answers it
    fits = _fits(t)
    if fits and pending and pending.startswith("contacts:") and YES_BUT.match(t):
        # "Yes, only the high-fit ones": the offered contact search, for those companies.
        scope = "high" if fits == ["High"] else "medium" if fits == ["Medium"] else "qualified" \
            if set(fits) == {"High", "Medium"} else None
        if scope:
            return step_for(f"contacts:{scope}", session, view, nxt, selected)
    if fits and view and view["companies"] and not asking and (FIT_ONLY.search(t) or len(t.split()) <= 3) \
            and not re.search(r"\b(find|search|look for|get)\b", t):
        # On its own, "only high fit" narrows the table: free and undone with one click. It never starts
        # a paid search, even when one was offered.
        return step_for("filter:" + ",".join(fits), session, view, nxt, selected)
    if SHOW_ALL.match(t) and view and view["companies"]:
        return step_for("filter:all", session, view, nxt, selected)

    if m := VIEW.match(t):
        return step_for("view:" + ("people" if m.group(4) in ("people", "contacts", "persons") else "companies"),
                        session, view, nxt, selected)

    if EDIT.search(t):
        return step_for("edit", session, view, nxt, selected)
    if step := _criteria_step(text, session, view):
        return step

    if MORE.fullmatch(t) and session.get("target"):
        return step_for("more", session, view, nxt, selected)

    if len(session.get("segments") or []) > 1 and len(t.split()) <= 8 and not asking:
        i = _segment_named(t, session)
        if i is not None:
            if SEARCH.search(t):
                return step_for(f"search:{i}", session, view, nxt, selected)
            if SWITCH.search(t) or t.startswith("the ") or len(t.split()) <= 4:
                return step_for(f"segment:{i}", session, view, nxt, selected)
    return None


# ---------------------------------------------------------------------------
# From an action id to what to do
# ---------------------------------------------------------------------------

def _contact_domains(scope, view, selected):
    done = _done(view)
    if scope == "high":
        return [c["domain"] for c in done if c.get("fit") == "High"]
    if scope == "medium":
        return [c["domain"] for c in done if c.get("fit") == "Medium"]
    if scope == "qualified":
        return [c["domain"] for c in done if c.get("fit") in ("High", "Medium")]
    if scope == "more":
        return _more_domains(view)
    if scope == "selected":
        return [c["domain"] for c in done if c["domain"] in set(selected)]
    return [c["domain"] for c in done]


def persona_for(session, view):
    from prospect.personas import default_persona
    return ", ".join(_roles(session)) or default_persona((view or {}).get("prompt") or "")


def step_for(action, session, view, nxt=None, selected=()):
    """The Step an action id stands for, checked against the current state. Always a Step: when the
    action can't run now, a short reply that says why."""
    kind, _, arg = action.partition(":")
    companies = (view or {}).get("companies") or []
    if kind == "contacts":
        if not _done(view):
            return Step("reply", action, "There are no researched companies to find contacts at yet.")
        job = (view or {}).get("contacts_job") or {}
        if job.get("state") == "running":
            return Step("reply", action, "Already finding contacts: they'll appear in the People tab.",
                        ui={"type": "view", "view": "people"})
        domains = _contact_domains(arg or "high", view, selected)
        if not domains:
            what = {"high": "high-fit", "medium": "medium-fit", "more": "other qualified",
                    "selected": "ticked"}.get(arg, "researched")
            return Step("reply", action, f"There are no {what} companies to search for contacts.")
        score = {c["domain"]: c.get("score") or 0 for c in companies}
        domains = sorted(domains, key=lambda d: -score.get(d, 0))[: config.AGENT_MAX_CONTACT_COMPANIES]
        persona = persona_for(session, view)
        if job.get("state") == "done" and set(domains) <= set(job.get("companies") or {}) \
                and " ".join(job.get("persona", "").lower().split()) == " ".join(persona.lower().split()):
            return Step("reply", action, "Those companies were already searched: their contacts are in the People tab.",
                        ui={"type": "view", "view": "people"})
        return Step("contacts", action, domains=domains, persona=persona)
    if kind == "filter":
        if not companies:
            return Step("reply", action, "There are no results to filter yet.")
        if arg in ("", "all"):
            n = len([c for c in companies if c["status"] != "failed"])
            return Step("ui", action, f"Showing all {_plural(n, 'company', 'companies')}.",
                        ui={"type": "filter", "fit": None})
        fits = [f for f in arg.split(",") if f]
        shown = [c for c in _done(view) if c.get("fit") in fits]
        label = " or ".join(FIT_WORD.get(f, f.lower()) for f in fits)
        if not shown:
            return Step("reply", action, f"None of these companies is {label} yet.")
        return Step("ui", action, f"Showing the {_plural(len(shown), label + ' company', label + ' companies')}.",
                    ui={"type": "filter", "fit": fits})
    if kind == "export":
        if not companies:
            return Step("reply", action, "There's nothing to export yet.")
        target, _, rest = arg.partition(":")
        if target == "contacts":
            contacts = (view or {}).get("contacts") or []
            if not contacts:
                return Step("reply", action, "There are no contacts to export yet. Find some first.")
            kind_ = rest or "email"
            if kind_ == "email" and not any(c.get("email") for c in contacts):
                kind_ = "all"
            words = {"email": "the contacts with work emails", "verified": "the contacts with verified emails",
                     "all": f"all {_plural(len(contacts), 'contact')}"}[kind_]
            return Step("ui", action, f"Downloading {words} as CSV.",
                        ui={"type": "export", "target": "contacts", "kind": kind_})
        fits = [f for f in rest.split(",") if f]
        rows = [c for c in companies if c["status"] != "failed" and (not fits or c.get("fit") in fits)]
        if not rows:
            return Step("reply", action, "No companies match that.")
        return Step("ui", action, f"Downloading {_plural(len(rows), 'company', 'companies')} as CSV.",
                    ui={"type": "export", "target": "companies",
                        "domains": [c["domain"] for c in rows] if fits else None})
    if kind == "view":
        if arg == "people":
            n = len((view or {}).get("contacts") or [])
            return Step("ui", action, f"Here are the {_plural(n, 'contact')}." if n else "No contacts yet.",
                        ui={"type": "view", "view": "people"})
        return Step("ui", action, "Here are the companies.", ui={"type": "view", "view": "companies"})
    if kind == "edit":
        if not session.get("icp"):
            return Step("reply", action, "There are no criteria yet: tell me what you sell, or whom to find.")
        return Step("ui", action, "The criteria are open below. Change a weight, or tell me what to change.",
                    ui={"type": "edit_criteria"})
    if kind == "hunter":
        return Step("ui", action, "", ui={"type": "hunter"})  # api.py words it: owner-only
    if kind in ("segment", "search"):
        segments = session.get("segments") or []
        try:
            i = int(arg)
        except ValueError:
            return Step("reply", action, "No such segment.")
        if not 0 <= i < len(segments):
            return Step("reply", action, "No such segment.")
        name = segments[i]["target"]["segment"]
        searched = segments[i].get("run_id")
        if kind == "search" and not searched:
            return Step("agent", action, message=f"Search {name}")
        # Searched already: show its table instead of searching it again (finding more is "Find more").
        again = " It's already searched: say “find more” for new companies." if kind == "search" else ""
        if i == (session.get("segment") or 0):
            return Step("ui", action, f"This is {name}.{again}", ui={"type": "view", "view": "companies"})
        return Step("segment", action, f"Switched to {name}.{again}", segment=i)
    if kind == "more":
        segment = (session.get("target") or {}).get("segment")
        if not segment:
            return Step("reply", action, "Tell me whom to look for first.")
        return Step("agent", action, message=f"Find more {segment}")
    if kind == "continue":
        return Step("agent", action, message="continue")
    if action == "criteria:confirm":
        draft = (nxt or {}).get("draft")
        if not draft:
            return Step("reply", action, "There's no change to the criteria waiting.")
        return Step("research", action, icp=draft)
    if action == "criteria:keep":
        return Step("reply", action, "OK, the criteria stay as they are.")
    return Step("reply", action, "I can't do that here.")


CONFIRM_CHIPS = [chip("criteria:confirm", "Research again", "Yes, research them again", paid=True),
                 chip("criteria:keep", "Keep criteria", "No, keep the criteria")]


def ask_to_confirm(session, step, store):
    """A paid change waits for a yes: kept as the pending step with its draft."""
    view = _view(session, store)
    session["next"] = {"key": state_key(session, view), "question": "Go ahead?", "pending": "criteria:confirm",
                       "chips": CONFIRM_CHIPS, "declined": [], "draft": step.icp}
    return session["next"]


def attach(session, nxt):
    """Keep the question with the turn's reply, so it stays in the conversation (and the agent sees what
    was asked), unless the reply before already asked the same thing."""
    messages = [m for m in session.get("messages") or [] if m["role"] in ("user", "assistant")]
    replies = [m for m in messages if m["role"] == "assistant"]
    question = (nxt or {}).get("question")
    if not question or not messages or messages[-1]["role"] != "assistant":  # the turn sent no reply
        return
    before = next((m.get("ask") for m in reversed(replies[:-1]) if m.get("ask")), None)
    if question != before:
        replies[-1]["ask"] = question
