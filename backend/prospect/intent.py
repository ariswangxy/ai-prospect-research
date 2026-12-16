"""Intent routing: decide what a message asks for before spending anything on it.

Cheapest first:
  1. Local rules ($0): empty, greetings, acknowledgements and gibberish do nothing;
     filters, exports and contact or company searches over existing results are
     recognised by pattern and run without an AI call.
  2. Before research, readiness is judged in code from the fields the planning call
     extracts (see discovery.plan_search), so asking a clarifying question costs no
     extra call.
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
    awaiting_answer: the last assistant message asked a question, so short replies such as
    'Chicago' or '3' are answers, not noise."""
    t = _clean(text)
    if not t:
        return "invalid"
    if _GREETING.fullmatch(t):
        return "greeting"
    if is_gibberish(t):
        return "invalid"
    if not re.search(r"[a-z]", t):
        return None if awaiting_answer and re.fullmatch(r"\d{1,3}", t) else "invalid"
    if not awaiting_answer and len(t) < 3:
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


# --- Before research: is the request ready to research? -----------------------------------

ASK_CUSTOMER = "Who are you hoping to sell to?"
ASK_LOCATION = "Any particular city or region? Or say “anywhere”."


def readiness(plan, history):
    """Decide in code whether to research or ask one short question.
    plan: fields from discovery.plan_search. history: earlier [{role, text}] turns.
    Returns (intent, question or None)."""
    asked = [m["text"] for m in history if m["role"] == "assistant"]
    if not plan.get("customer_type"):
        return "product_exploration", ASK_CUSTOMER
    # Ask where only when the user hasn't asked us to search yet, and only once.
    if not plan.get("location") and not plan.get("asked_to_find") and ASK_LOCATION not in asked:
        return "research_clarification", ASK_LOCATION
    return "company_discovery", None


def awaiting_answer(history):
    return bool(history) and history[-1]["role"] == "assistant" and history[-1]["text"].rstrip().endswith(("?", "”.", "\"."))
