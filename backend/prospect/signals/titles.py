"""Seniority from a job title, shared by job postings (hiring.py) and appointments (announcements.py).

  executive               C-level, president, founder, managing director, VP and above
  management              head of a function, a director of a function, a general manager
  board                   a board or advisory board seat, a chair
  individual_contributor  everything else, including titles that carry "Director" for a client-facing
                          individual role (account, client, partner, territory director): an account
                          director manages accounts, not a team (owner, 2026-12-29)

Executive, management and board are leadership; an individual contributor's title never is.
"""

import re

_EXECUTIVE = re.compile(
    r"\bchief\b|\b(?:ceo|cfo|coo|cio|cto|cmo|cro|cpo|cso|cdo|cxo|cco|ciso|chro|clo)\b|(?<!vice )\bpresident\b|"
    r"\bco-?founder\b|\bfounder\b|\bmanaging director\b|\bvp\b|\bvice[- ]president\b|\b[se]vp\b", re.I)
_BOARD = re.compile(r"\bboard of directors\b|\bboard member\b|\bto (?:its|the|our) board\b|\badvisory board\b|"
                    r"\bchair(?:man|woman|person)?\b|\bnon-executive director\b|\bindependent director\b", re.I)
# "Director" as a client-facing individual role: the qualifier comes right before it (Account Director,
# Key Account Director, Area Sales Director). "Director of Sales" and "Director, Accounts" lead a function.
_IC_DIRECTOR = re.compile(
    r"\b(?:(?:senior|sr\.?|key|strategic|global|enterprise|named|major|regional|area|territory|district|field|"
    r"national|corporate)\s+)*(?:account|accounts|client|customer|partner|partnerships|alliance|alliances|channel|"
    r"business development|territory|(?:area|regional|territory|district|named|enterprise|field) sales)\s+director\b",
    re.I)
_MANAGEMENT = re.compile(r"\bhead of\b|\bhead,|^head\b|\bdirector\b|\bgeneral manager\b", re.I)
_MANAGER = re.compile(r"\bmanager\b|\blead\b|\bsupervisor\b", re.I)

LEADERSHIP_LEVELS = ("executive", "management", "board")


# A support role named after a leader ("Executive Assistant to the CEO", "Chief of Staff Office
# Coordinator") is not that leader's role.
_SUPPORT = re.compile(r"\bassistant\b|\bcoordinator\b|\bintern(?:ship)?\b|\bto the\b|\boffice of the\b|"
                      r"\bassociate\b(?!\s+(?:vice[- ]president|vp|director|general counsel))", re.I)
_ASSISTANT_VP = re.compile(r"\b(?:assistant|associate)\s+(?:vice[- ]president|vp)\b", re.I)


def level(title):
    text = " ".join((title or "").split())
    if _ASSISTANT_VP.search(text):
        return "management"
    if _SUPPORT.search(text):
        return "individual_contributor"
    if _EXECUTIVE.search(text):
        return "executive"
    if _BOARD.search(text):
        return "board"
    if _IC_DIRECTOR.search(text) and not re.search(r"\bdirector\s+(?:of|,)", text, re.I):
        return "individual_contributor"
    if _MANAGEMENT.search(text):
        return "management"
    return "individual_contributor"


def is_leadership(title):
    return level(title) in LEADERSHIP_LEVELS


def seniority(title):
    """The tracker's seniority labels (C-level, VP, Head or Director, Manager, IC), with individual
    contributor director titles as IC."""
    lv, text = level(title), (title or "").lower()
    if lv == "executive":
        return "VP" if re.search(r"\bvp\b|vice[- ]president|\b[se]vp\b", text) and not re.search(
            r"\bchief\b|\bc[a-z]{1,3}o\b|(?<!vice )president|founder|managing director", text) else "C-level"
    if lv == "management":
        return "Head or Director"
    if lv == "board":
        return "Board"
    return "Manager" if _MANAGER.search(text) else "IC"
