"""Intent routing: decide what a message asks for before spending anything on it.

Cheapest first:
  1. Local rules ($0): empty, greetings, acknowledgements and gibberish do nothing;
     filters, exports and contact or company searches over existing results are
     recognised by pattern and run without an AI call.
  2. Before research, every other message goes to the strategist (prospect/strategist.py),
     which decides whether to recommend segments, ask, or search.
  3. Anything else about existing results goes to the chat agent.

Intents: greeting, invalid, product_exploration, research_clarification, company_discovery,
company_qualification, contact_discovery, follow_up, filter, export.
"""

import re

NO_ACTION = {"greeting", "invalid"}

_GREETING = re.compile(
    r"(hi|hii+|hello|hey|heya|hiya|yo|sup|howdy|good (morning|afternoon|evening)|"
    r"thanks?|thank you|thx|ty|cheers|ok|okay|k|kk|cool|great|nice|awesome|got it|sounds good|perfect|"
    r"test|testing|ping|hmm+|yes|no|yep|nope|sure|bye)"
    r"( (there|again|so much|a lot|claude|all|guys|everyone|you))*")
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890")


def _clean(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'&-]", " ", (text or "").lower())).strip()


def _keyboard_run(w):
    return bool(re.search(r"(.)\1\1", w)) or any(
        w[i:i + 4] in row or w[i:i + 4] in row[::-1] for row in _KEYBOARD_ROWS for i in range(len(w) - 3))


def is_acronym(text):
    """A company written in capitals ('IBM', 'HGTV', '3M'): few vowels, but a name, not noise.
    Keyboard runs in capitals ('ASDF') are still noise."""
    t = (text or "").strip()
    return bool(re.fullmatch(r"[A-Z0-9][A-Z0-9&]{1,5}", t)) and bool(re.search(r"[A-Z]", t)) \
        and not _keyboard_run(t.lower())


def is_gibberish(text):
    """Keyboard mashing and random letters: 'asdfgh', 'qwerty', 'xkcdq', 'aaaaa'."""
    words = re.findall(r"[a-z]+", text.lower())
    if not words or len(words) > 3:
        return False

    def nonsense(w):
        if len(w) < 4:
            return False
        if re.search(r"(.)\1\1", w):
            return True
        if any(w[i:i + 4] in row or w[i:i + 4] in row[::-1] for row in _KEYBOARD_ROWS for i in range(len(w) - 3)):
            return True
        return sum(ch in "aeiouy" for ch in w) / len(w) < 0.2

    return all(nonsense(w) for w in words)


def quick_intent(text, awaiting_answer=False):
    """Local check, no API call. Returns 'greeting', 'invalid', or None (needs more routing).
    awaiting_answer: the last assistant message asked a question, so whatever comes back
    ("yes", "sure", "you tell me", "3") is an answer for the model to interpret."""
    t = _clean(text)
    if not t:
        return "invalid"
    if awaiting_answer:
        return None
    if _GREETING.fullmatch(t):
        return "greeting"
    if is_acronym(text):
        return None
    if is_gibberish(t):
        return "invalid"
    if not re.search(r"[a-z]", t) or len(t) < 3:
        return "invalid"
    return None


# --- Messages about existing results -----------------------------------------------------

_ROLE = (r"(coordinators?|directors?|managers?|ceos?|cfos?|coos?|ctos?|founders?|owners?|heads? of [a-z ]+|"
         r"presidents?|partners?|vps?|vice presidents?|contacts?|decision[- ]makers?|people|staff|leaders?|leadership|"
         r"executives?|buyers?|principals?)")
_ORGS = (r"(companies|company|organi[sz]ations?|orgs|firms?|businesses|rescues?|shelters?|agencies|startups?|"
         r"nonprofits?|non-profits?|clinics?|practices|schools?|hospitals?|brands?|retailers?|restaurants?|vendors?|"
         r"providers?|charities|groups)")
_FIND = r"\b(find|search|look for|look up|identify|get|list|discover|who are|who is)\b"
_FIT = {"high": "High", "medium": "Medium", "low": "Low", "needs review": "Needs review"}


# --- A company on its own, as the first message ------------------------------------------

# Words that make a short message a request or a description rather than a company's name.
_NOT_A_NAME = re.compile(
    r"\b(i|we|my|our|me|you|your|us|find|search|look|looking|sell|selling|sells|need|needs|want|help|show|list|"
    r"who|what|how|why|where|which|please|customers?|prospects?|leads?|clients?|buyers?|in|near|for|at|with|of|to|"
    r"from|like|similar|and|or|that|than)\b|\b" + _ORGS + r"\b")
_URL = re.compile(r"^(?:https?://)?(?:www\.)?((?:[a-z0-9-]+\.)+[a-z]{2,24})(?:/\S*)?$", re.I)


def standalone_company(text):
    """The whole message is one company: its website ('wealth.com', 'https://www.acme.ai/') or
    a short name ('Northwind', 'Fabrikam AI'). Returns ('website', domain), ('name', name) or None.
    A list of websites, a sentence or a description of a kind of organisation is not one."""
    t = (text or "").strip().strip("\"'“”‘’.,;:!")
    if not t or "\n" in t or len(t) > 60:
        return None
    m = _URL.match(t)
    if m:
        return "website", m.group(1).lower()
    words = t.split()
    if any(_URL.match(w) for w in words):  # several websites: a list of prospects, not one company
        return None
    if len(words) > 4 or "?" in t or "," in t or _NOT_A_NAME.search(t.lower()):
        return None
    if not re.search(r"[A-Za-z]", t) or quick_intent(t) is not None:
        return None
    return "name", t


def route_followup(text):
    """Classify a message sent after research. Returns (intent, args) for local handling,
    or ('follow_up', {}) to hand the message to the chat agent."""
    quick = quick_intent(text)
    if quick:
        return quick, {}
    t = _clean(text)

    if re.search(r"\b(export|download|csv|spreadsheet)\b", t):
        target = "contacts" if re.search(r"\b(contacts?|people|decision[- ]makers?|leads)\b", t) else "companies"
        return "export", {"target": target}

    fits = [v for k, v in _FIT.items() if re.search(rf"\b{k}[- ]?(fit|priority|match)?\b", t)]
    if fits and re.search(r"\b(show|filter|only|list|just|which|see|view|display|keep|narrow)\b|fit\b", t) \
            and not re.search(_FIND + r".*" + _ROLE, t):
        return "filter", {"fit": fits}

    if re.search(_FIND, t) and re.search(rf"\b{_ROLE}\b", t):
        m = re.search(rf"{_FIND}\s+(?:(?:all|the|their|our|any|of)\s+)*(.+?)(?:\s+(?:at|in|for|from)\s+(.+))?$", t)
        persona = m.group(2).strip() if m else None
        where = (m.group(3) or "") if m else ""
        if persona and re.fullmatch(r"(the )?(decision[- ]makers?|contacts|people|leaders?|leadership|staff)", persona):
            persona = None
        scope = "high" if re.search(r"high[- ]?fit", where + " " + t) else "all"
        return "contact_discovery", {"persona": persona, "scope": scope}

    if re.search(_FIND, t) and re.search(rf"\b{_ORGS}\b", t) and not re.search(r"\b(these|those|them|this|their|my)\b", t):
        return "company_discovery", {"prompt": text.strip()}

    return "follow_up", {}


# --- Before research ------------------------------------------------------------------
# Whether a request is ready to research, what to recommend and what to ask is decided by
# the strategist model (prospect/strategist.py), not here.


def awaiting_answer(history):
    """The assistant spoke last, so the next message is a reply to it."""
    return bool(history) and history[-1]["role"] == "assistant"
