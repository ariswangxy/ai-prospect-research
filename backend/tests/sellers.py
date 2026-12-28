"""Four sellers for offline conversation tests: StepFun, Instawork, Wealth.com and Artly AI.

Each has a profile (its offerings), two or three customer segments with criteria and buyer
roles, and invented prospects for each segment: a homepage sentence (what the research reads),
a team page (whom the contact search finds) and, for the owner's Hunter lookups, addresses
Hunter would find. Prospect names and sites are made up; nothing here is fetched.

Used two ways:
  - tests/test_assistant_conversations.py seeds sessions from it (no pipeline, no network);
  - e2e/mock_backend.py serves the pages and drives the real pipeline with a fake model.

The fake research (both places) confirms a criterion when its page uses one of the criterion's
longer words, so each prospect's sentence is written to land on a planned fit:
  High: every criterion's word; Medium: the required and fit words, not the need;
  Needs review: none of the required words.
"""

import re

from prospect.icp import slugify


def _p(name, domain, says, team=(), hunter=None):
    return {"name": name, "domain": domain, "says": says, "team": list(team), "hunter": hunter or {}}


def _c(label, description, weight, basis, required=False):
    return {"label": label, "description": description, "weight": weight, "required": required, "basis": basis}


SELLERS = {
    "StepFun": {
        "website": "stepfun.com",
        "summary": "Multimodal foundation models and speech models, sold through an API",
        "offerings": {
            "Step LLM API": "Step LLM API: multimodal language models for developers, priced per token",
            "Step voice models": "Step voice models: speech recognition and text to speech in many languages",
        },
        "segments": [
            {"segment": "customer-support software companies", "offering": "Step LLM API",
             "need": "cheaper inference for their AI agents", "why": "their chatbots run on paid model calls",
             "keywords": ["support", "helpdesk", "chatbot"],
             "buyer_roles": ["CTO", "Head of AI"],
             "criteria": [_c("Ships helpdesk chatbots", "Its product answers support tickets with a chatbot", 40, "fit", True),
                          _c("Heavy inference volume", "Says it runs a large volume of model calls", 35, "need"),
                          _c("Multilingual deployments", "Its product is deployed in several languages", 25, "fit")],
             "prospects": [
                 _p("Helply", "helply.io", "Helply ships helpdesk chatbots for online retailers, runs a heavy inference "
                    "volume every day and supports multilingual deployments across Europe.",
                    [("Lena Ortiz", "Chief Technology Officer", "lena@helply.io"), ("Raj Mehta", "Head of AI", None)],
                    hunter={"Raj Mehta": "raj@helply.io"}),
                 _p("Ticketly", "ticketly.ai", "Ticketly ships helpdesk chatbots with multilingual deployments for "
                    "travel brands.", [("Chris Wong", "Chief Executive Officer", None)]),
                 _p("Deskmind", "deskmind.com", "Deskmind sells standing desks and office chairs for open-plan teams."),
                 _p("Supportbase", "supportbase.io", "Supportbase ships helpdesk chatbots, handles heavy inference "
                    "volume for banks and offers multilingual deployments.",
                    [("Nora Diaz", "Chief Technology Officer", "nora@supportbase.io")]),
             ]},
            {"segment": "language-learning apps", "offering": "Step voice models",
             "need": "speaking practice with instant feedback", "why": "learners practise speaking out loud",
             "keywords": ["language", "learning", "speaking"],
             "buyer_roles": ["CTO", "Head of Product"],
             "criteria": [_c("Speaking practice", "Learners practise speaking in the app", 40, "fit", True),
                          _c("Pronunciation feedback", "Gives feedback on pronunciation", 35, "need"),
                          _c("Mobile lessons", "Lessons in a mobile app", 25, "fit")],
             "prospects": [
                 _p("Lingora", "lingora.app", "Lingora offers speaking practice with pronunciation feedback in short "
                    "mobile lessons.", [("Ivo Petrov", "Chief Technology Officer", "ivo@lingora.app")]),
                 _p("VoxTutor", "voxtutor.com", "VoxTutor pairs speaking practice with mobile lessons for travellers.",
                    [("Amara Obi", "Head of Product", None)]),
                 _p("Quizlane Kids", "quizlane.com", "Worksheets and printable grammar quizzes for schools."),
             ]},
        ],
    },
    "Instawork": {
        "website": "instawork.com",
        "summary": "A marketplace for flexible hourly work",
        "offerings": {
            "On-demand hourly staffing": "On-demand hourly staffing: vetted local workers for warehouse shifts",
            "Shift scheduling tools": "Shift scheduling tools: fill and manage weekend shifts in one place",
        },
        "segments": [
            {"segment": "regional warehouse operators", "offering": "On-demand hourly staffing",
             "need": "extra hands at seasonal peaks", "why": "peaks need more hourly workers than they employ",
             "keywords": ["warehouse", "fulfillment", "logistics"],
             "buyer_roles": ["Operations Director", "HR Manager"],
             "criteria": [_c("Runs fulfillment warehouses", "Operates fulfillment warehouses", 40, "fit", True),
                          _c("Seasonal peak hiring", "Hires extra staff for seasonal peaks", 35, "need"),
                          _c("Multiple distribution sites", "Runs several distribution sites", 25, "fit")],
             "prospects": [
                 _p("Northgate Logistics", "northgate-logistics.com", "Northgate Logistics runs fulfillment warehouses "
                    "at multiple distribution sites and does seasonal hiring every autumn.",
                    [("Dana Brooks", "Operations Director", "dana@northgate-logistics.com"),
                     ("Sam Lee", "HR Manager", None)], hunter={"Sam Lee": "sam.lee@northgate-logistics.com"}),
                 _p("Crateway", "crateway.com", "Crateway runs fulfillment warehouses across multiple distribution "
                    "centres in the Midwest.", [("Priya Nair", "Operations Director", None)]),
                 _p("Bayline Storage", "bayline-storage.com", "Bayline rents self-storage units by the month."),
             ]},
            {"segment": "event venues and caterers", "offering": "Shift scheduling tools",
             "need": "banquet staff for busy weekends", "why": "weekend events need short shifts filled fast",
             "keywords": ["venue", "event", "catering", "banquet"],
             "buyer_roles": ["General Manager", "Catering Director"],
             "criteria": [_c("Hosts large events", "Hosts large events", 40, "fit", True),
                          _c("Banquet staffing gaps", "Mentions hiring banquet staff", 35, "need"),
                          _c("Weekend shifts", "Runs weekend shifts", 25, "fit")],
             "prospects": [
                 _p("Riverside Hall", "riverside-hall.com", "Riverside Hall hosts large events and weddings, posts "
                    "banquet staffing roles and runs weekend shifts.",
                    [("Mia Clarke", "General Manager", "mia@riverside-hall.com")]),
                 _p("Copper Kettle Catering", "copperkettle-catering.com", "Copper Kettle hosts large events with "
                    "weekend shifts for its servers.", [("Leo Grant", "Catering Director", None)]),
             ]},
        ],
    },
    "Wealth.com": {
        "website": "wealth.com",
        "summary": "Estate planning software for financial advisers and their clients",
        "offerings": {
            "Estate planning platform": "Estate planning platform: advisers build trusts and wills with their clients",
            "Tax planning module": "Tax planning module: model estate and gift tax scenarios for business owners",
        },
        "segments": [
            {"segment": "independent RIA firms", "offering": "Estate planning platform",
             "need": "estate plans for wealthy families", "why": "advisers are asked for estate plans",
             "keywords": ["ria", "adviser", "advisor", "fiduciary"],
             "buyer_roles": ["Managing Partner", "Head of Planning"],
             "criteria": [_c("Fiduciary advisers", "Says it is a fiduciary adviser", 40, "fit", True),
                          _c("Estate planning", "Offers estate planning to clients", 35, "need"),
                          _c("High-net-worth clients", "Serves high-net-worth clients", 25, "fit")],
             "prospects": [
                 _p("Harbor Lane Wealth", "harborlane-wealth.com", "Harbor Lane Wealth is a team of fiduciary "
                    "advisers offering estate planning to high-net-worth clients.",
                    [("Grace Kim", "Managing Partner", "grace@harborlane-wealth.com"),
                     ("Omar Haddad", "Head of Planning", None)], hunter={"Omar Haddad": "omar@harborlane-wealth.com"}),
                 _p("Cedar Point Advisors", "cedarpoint-advisors.com", "Cedar Point Advisors are fiduciary advisers "
                    "serving clients across New England.", [("Ben Ross", "Managing Partner", None)]),
                 _p("Summit Ledger", "summitledger.com", "Summit Ledger sells bookkeeping software to restaurants."),
             ]},
            {"segment": "CPA firms with tax practices", "offering": "Tax planning module",
             "need": "tax scenarios for owner clients", "why": "owners ask their accountants about succession",
             "keywords": ["cpa", "accountant", "accounting"],
             "buyer_roles": ["Tax Partner"],
             "criteria": [_c("Certified public accountants", "A firm of certified public accountants", 40, "fit", True),
                          _c("Succession advice", "Advises owners on succession", 35, "need"),
                          _c("Business owner clients", "Serves business owners", 25, "fit")],
             "prospects": [
                 _p("Marlow & Finch CPAs", "marlowfinch.com", "Marlow & Finch are certified public accountants giving "
                    "succession advice to business owners.", [("Ruth Abbott", "Tax Partner", "ruth@marlowfinch.com")]),
                 _p("Keystone Accounting", "keystone-accounting.com", "Keystone files certified public accountants' "
                    "returns for owners of business groups.", [("Tom Reyes", "Tax Partner", None)]),
             ]},
        ],
    },
    "Artly AI": {
        "website": "artly.ai",
        "summary": "Robot coffee bars that make barista-quality drinks",
        "offerings": {
            "Robot coffee bars": "Robot coffee bars: a robot barista serves specialty coffee around the clock",
            "Kiosk placement program": "Kiosk placement program: compact coffee kiosks placed in busy terminals",
        },
        "segments": [
            {"segment": "university dining services", "offering": "Robot coffee bars",
             "need": "coffee when cafés are closed", "why": "students want coffee late at night",
             "keywords": ["university", "campus", "dining"],
             "buyer_roles": ["Director of Dining"],
             "criteria": [_c("Campus dining halls", "Runs dining halls on a campus", 40, "fit", True),
                          _c("Late-night demand", "Mentions late-night hours or demand", 35, "need"),
                          _c("Cashless payments", "Takes cashless payments", 25, "fit")],
             "prospects": [  # weak: no site says it runs campus dining halls
                 _p("Brightfield College Store", "brightfield-store.com", "Textbooks, hoodies and stationery for "
                    "Brightfield students."),
                 _p("Quadrangle Foods", "quadranglefoods.com", "Quadrangle Foods supplies groceries to restaurants "
                    "with cashless payments."),
             ]},
            {"segment": "airport concession operators", "offering": "Kiosk placement program",
             "need": "faster service at peak times", "why": "travellers queue for coffee before flights",
             "keywords": ["airport", "concession", "terminal"],
             "buyer_roles": ["VP of Concessions", "Head of Food and Beverage"],
             "criteria": [_c("Airport concessions", "Operates airport concessions", 40, "fit", True),
                          _c("Traveler wait times", "Mentions traveler wait times", 35, "need"),
                          _c("Self-service kiosks", "Uses self-service kiosks", 25, "fit")],
             "prospects": [
                 _p("Jetway Provisions", "jetway-provisions.com", "Jetway Provisions runs airport concessions, cuts "
                    "traveler wait times and installs self-service kiosks.",
                    [("Elena Park", "VP of Concessions", "elena@jetway-provisions.com")]),
                 _p("Gateside Eats", "gateside-eats.com", "Gateside Eats runs airport concessions with self-service "
                    "kiosks in two terminals.", [("Hugo Lane", "Head of Food and Beverage", None)]),
             ]},
        ],
    },
}


def seller_named(text):
    """The seller a message names ("I work at Wealth.com", "artly.ai"), or None."""
    t = text.lower()
    for name, s in SELLERS.items():
        if name.lower() in t or s["website"] in t or name.lower().split()[0].split(".")[0] in re.findall(r"[a-z]+", t):
            return name
    return None


def criteria(segment):
    """The segment's criteria as the ICP stores them (ids from their labels)."""
    return [{**c, "id": slugify(c["label"])} for c in segment["criteria"]]


def answers(segment, prospect):
    """What the fake research says about this prospect: a criterion is confirmed when its page uses one
    of the criterion's longer words (the same rule as e2e/mock_backend.py)."""
    words = set(re.findall(r"[a-z]+", prospect["says"].lower()))
    out = {}
    for c in criteria(segment):
        if any(w in words for w in c["id"].split("_") if len(w) > 4):
            out[c["id"]] = {"status": "confirmed", "quote": prospect["says"].split(". ")[0][:120],
                            "source_url": f"https://{prospect['domain']}", "strength": "direct", "note": None}
    return out


def seller_args(name):
    """save_seller's arguments for this seller, quoting its homepage."""
    s = SELLERS[name]
    return {"company": name, "website": s["website"], "summary": s["summary"], "opportunities": [],
            "facts": [{"category": "offering", "offering": offering, "text": text.split(": ", 1)[1],
                       "source_url": f"https://{s['website']}", "quote": text.split(": ", 1)[1].lower()}
                      for offering, text in s["offerings"].items()]}


def target_args(name):
    """set_target's arguments: the first segment, the others as other_segments."""
    s = SELLERS[name]
    drafts = [{"segment": g["segment"], "offering": g["offering"], "need": g["need"], "exclude": None, "why": g["why"],
               "criteria": g["criteria"], "buyer_roles": g["buyer_roles"]} for g in s["segments"]]
    return {"seller": name, **drafts[0], "location": None, "other_segments": drafts[1:],
            "assumptions": ["Location anywhere"]}


def segment_for(text, name=None):
    """(seller, segment) a search names, by its keywords."""
    t = text.lower()
    best, hits = None, 0
    for seller, s in SELLERS.items():
        if name and seller != name:
            continue
        for g in s["segments"]:
            n = sum(bool(re.search(rf"\b{re.escape(k)}s?\b", t)) for k in g["keywords"]) + 3 * (g["segment"].lower() in t)
            if n > hits:
                best, hits = (seller, g), n
    return best


def team_page(prospect):
    return "".join(f"<div class='card'><h3>{n}</h3><p>{title}</p>"
                   + (f"<a href='mailto:{email}'>Email</a>" if email else "") + "</div>"
                   for n, title, email in prospect["team"])


def pages():
    """Every page of every seller and prospect, as {url: html}."""
    out = {}
    for name, s in SELLERS.items():
        text = f"{name}. {s['summary']}. " + " ".join(t.split(": ", 1)[1] + "." for t in s["offerings"].values())
        out[f"https://{s['website']}"] = f"<title>{name}</title><h1>{name}</h1><p>{' '.join([text] * 4)}</p>"
        for g in s["segments"]:
            for p in g["prospects"]:
                link = "<a href='/team'>Our team</a>" if p["team"] else ""
                out[f"https://{p['domain']}"] = (f"<title>{p['name']}</title><h1>{p['name']}</h1>"
                                                 f"<p>{' '.join([p['says']] * 6)}</p>{link}")
                if p["team"]:
                    out[f"https://{p['domain']}/team"] = team_page(p)
    return out


def hunter_finds(full_name):
    """The address fake Hunter finds for this person, or None."""
    for s in SELLERS.values():
        for g in s["segments"]:
            for p in g["prospects"]:
                if full_name in p["hunter"]:
                    return p["hunter"][full_name], p["domain"]
    return None
