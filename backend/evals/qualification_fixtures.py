"""Offline qualification fixtures: segments, their criteria, and prospect websites.

Three segments, from the two cases this project is measured on:
  - StepFun selling Step 5 to developer tool startups building AI agents;
  - StepFun selling StepAudio to robotics companies, where Artly AI is a prospect;
  - Artly AI selling Bartender Bot to casino resorts.

Prospect sites under .example (a reserved domain that can never be a real company) are
fictional, written for these tests: their names and facts are invented. artly.ai holds short
excerpts of Artly AI's public website as read on 2026-12-18 with the project's polite
scraper (robots.txt respected): lines copied word for word, some pages cut short, nothing
reworded or added. Test data only:
the product doesn't use this file.

Each segment marks its required criteria (all others are signals) and each criterion's basis,
"need" or "fit", as set_target asks for them; scoring versions before those existed ignore both.

Each criterion lists, per prospect, the sentence on its site that confirms or rejects it
("evidence"): the offline extractor (evals/qualification_eval.py) answers from those, and
only when a page containing the sentence was read, so it measures what evidence collection
finds, not what a model may guess. "expected" is the tier an analyst would give after reading
the whole site: the target for qualification, not what any scoring version is known to give.
"""

from prospect.icp import build_icp


def _html(title, text, links=()):
    body = "".join(f"<p>{line}</p>" for line in text.strip().splitlines() if line.strip())
    anchors = "".join(f'<a href="{href}">{label}</a> ' for href, label in links)
    return (f"<html><head><title>{title}</title></head><body><div class='menu'>{anchors}</div>"
            f"<main>{body}</main></body></html>")


def _site(base, pages, home_links):
    """{url: html}: pages is {path: (title, text)}; the homepage ('') carries the site's links."""
    out = {}
    for path, (title, text) in pages.items():
        url = path if path.startswith("http") else base + (f"/{path}" if path else "")
        out[url] = _html(title, text, home_links if path == "" else ())
    return out


def _icp(summary, criteria):
    return build_icp(summary, [(label, desc, weight) for _, label, desc, weight in criteria])


# ---------------------------------------------------------------------------
# StepFun -> developer tool startups building AI agents (Step 5)
# ---------------------------------------------------------------------------

AGENT_CRITERIA = [
    ("builds_agents", "Builds LLM-powered agents",
     "Product pages describe AI agents that complete multi-step tasks for users with large language models", 35),
    ("usage_pricing", "Usage-based AI pricing",
     "Pricing page charges per task, per run, by credits or by tokens used", 25),
    ("developer_api", "Developer API or SDK",
     "Docs or developer pages offer an API or SDK for building with its agents", 20),
    ("multilingual", "Multilingual support",
     "Languages page or docs state support for Chinese or many languages", 20),
]

AGENTS = {
    "name": "StepFun → developer tool startups building AI agents",
    "seller": "StepFun", "offering": "Step 5", "need": "a cheaper frontier model for agentic tasks",
    "criteria": AGENT_CRITERIA, "icp": _icp("developer tool startups building AI agents", AGENT_CRITERIA),
    "required": {"builds_agents"},
    "basis": {"builds_agents": "need", "usage_pricing": "need", "developer_api": "fit", "multilingual": "fit"},
    "prospects": [
        {"domain": "lumenagents.example", "expected": "High",
         "evidence": {"builds_agents": ("confirmed", "Lumen builds AI agents that complete multi-step tasks"),
                      "usage_pricing": ("confirmed", "Pay per task: $0.02 per completed task"),
                      "developer_api": ("confirmed", "the Lumen REST API and Python SDK"),
                      "multilingual": ("confirmed", "Agents work in 40 languages, including Chinese")},
         "site": _site("https://lumenagents.example", {
             "": ("Lumen | AI agents for operations teams",
                  "Lumen builds AI agents that complete multi-step tasks across your apps.\n"
                  "Trusted by operations teams at fast-growing companies."),
             "about": ("About Lumen", "Lumen was founded in 2024 by engineers from search and robotics."),
             "careers": ("Careers", "Join our team of 30 in Berlin and Singapore."),
             "pricing": ("Pricing", "Pay per task: $0.02 per completed task. Volume discounts above one million tasks."),
             "https://docs.lumenagents.example": ("Lumen developer docs",
                                                  "Build with the Lumen REST API and Python SDK.\nAuthentication, runs and webhooks."),
             "languages": ("Languages", "Agents work in 40 languages, including Chinese, Japanese and Arabic."),
             "blog": ("Blog", "Product updates from the Lumen team."),
         }, [("/about", "About"), ("/careers", "Join our team"), ("/pricing", "Pricing"),
             ("https://docs.lumenagents.example", "Developers"), ("/languages", "Languages"), ("/blog", "Blog")])},

        {"domain": "quillagents.example", "expected": "High",
         "evidence": {"builds_agents": ("confirmed", "Quill agents plan and run multi-step research tasks"),
                      "usage_pricing": ("confirmed", "Enterprise plans are billed by usage: $0.10 per agent run"),
                      "developer_api": ("confirmed", "Quill API: start an agent run with one call"),
                      "multilingual": ("rejected", "Quill currently supports English only")},
         "site": _site("https://quillagents.example", {
             "": ("Quill | Research, done for you", "Quill: research for busy analysts.\nStart free today."),
             "about": ("About", "Quill is a team of 12 in Toronto."),
             "agents": ("Quill agents", "Quill agents plan and run multi-step research tasks with large language models."),
             "customers": ("Customers", "Analysts at consultancies and funds use Quill every day."),
             "enterprise": ("Enterprise", "Enterprise plans are billed by usage: $0.10 per agent run, with SSO and audit logs."),
             "https://docs.quillagents.example": ("Quill API docs",
                                                  "Quill API: start an agent run with one call.\nQuill currently supports English only."),
         }, [("/about", "About"), ("/agents", "Agents"), ("/customers", "Customers"),
             ("/enterprise", "Enterprise usage plans"), ("https://docs.quillagents.example", "API docs")])},

        {"domain": "tasky.example", "expected": "Medium",
         "evidence": {"builds_agents": ("confirmed", "an AI assistant that completes multi-step tasks in your inbox"),
                      "usage_pricing": ("rejected", "Simple flat pricing: $12 per user per month, unlimited tasks"),
                      "developer_api": ("confirmed", "The Tasky API lets you trigger tasks from your own tools")},
         "site": _site("https://tasky.example", {
             "": ("Tasky", "Tasky is an AI assistant that completes multi-step tasks in your inbox."),
             "about": ("About Tasky", "We are a remote team that loves tidy inboxes."),
             "pricing": ("Pricing", "Simple flat pricing: $12 per user per month, unlimited tasks."),
             "developers": ("Developers", "The Tasky API lets you trigger tasks from your own tools."),
             "security": ("Security", "SOC 2 Type II. Data encrypted at rest."),
         }, [("/about", "About"), ("/pricing", "Pricing"), ("/developers", "Developers"), ("/security", "Security")])},

        {"domain": "brightdesk.example", "expected": "Low",
         "evidence": {"usage_pricing": ("rejected", "Plans from $15 per agent per month")},
         "site": _site("https://brightdesk.example", {
             "": ("Brightdesk help desk", "Brightdesk is help desk software with AI-powered ticket tagging."),
             "about": ("About", "Brightdesk has served small businesses since 2015."),
             "pricing": ("Pricing", "Plans from $15 per agent per month. Every plan includes email and chat."),
             "integrations": ("Integrations", "Connect Brightdesk to your email, chat and CRM."),
             "customers": ("Customers", "Over 4,000 support teams use Brightdesk."),
         }, [("/about", "About"), ("/pricing", "Pricing"), ("/integrations", "Integrations"), ("/customers", "Customers")])},
    ],
}

# ---------------------------------------------------------------------------
# StepFun -> robotics companies (StepAudio): Artly AI as a prospect
# ---------------------------------------------------------------------------

ROBOT_CRITERIA = [
    ("builds_robots", "Builds robots or robotic arms",
     "Hardware or product pages describe robots or robotic arms the company builds", 30),
    ("language_control", "Natural-language robot control",
     "Pages describe instructing robots in natural language or by voice", 30),
    ("foundation_models", "Trains foundation models",
     "Research pages describe training foundation, world or manipulation models", 20),
    ("live_deployments", "Commercial deployments",
     "Pages state robots in live commercial deployments or with named customers", 20),
]

_ARTLY = "https://www.artly.ai"
ROBOTICS = {
    "name": "StepFun → robotics companies (Artly AI as a prospect)",
    "seller": "StepFun", "offering": "StepAudio 3 Realtime", "need": "natural-language and voice control for robots",
    "criteria": ROBOT_CRITERIA, "icp": _icp("robotics companies building embodied AI", ROBOT_CRITERIA),
    "required": {"builds_robots", "language_control"},
    "basis": {"builds_robots": "fit", "language_control": "need", "foundation_models": "fit", "live_deployments": "fit"},
    "prospects": [
        {"domain": "artly.ai", "url": _ARTLY, "expected": "High",
         "evidence": {"builds_robots": ("confirmed", "our robots perform precise, repeatable actions at commercial scale"),
                      "language_control": ("confirmed", "Enabling natural-language manipulation for any robot hardware"),
                      "foundation_models": ("confirmed", "Artly develops revolutionary foundation manipulation models"),
                      "live_deployments": ("confirmed", "The platform is battle-tested in live deployments")},
         "site": _site(_ARTLY, {
             "": ("Artly AI | Physical AI Training & Robot School",
                  "The training layer for physical AI skills.\n"
                  "Artly’s proprietary AI platform lets robots learn real-world skills in just 30 minutes. By learning "
                  "directly from human demonstrations, our robots perform precise, repeatable actions at commercial scale. "
                  "The platform is battle-tested in live deployments and is now expanding into multiple industries.\n"
                  "1M+\ndrinks served\nDeployed with\nFortune 500\npartners"),
             "robot-school": ("Robot School",
                              "Powered by Artly’s AGI system, Robot School bridges the gap between simulation and reality.\n"
                              "Aligning heterogeneous robot embodiments with foundation world models\n"
                              "Enabling natural-language manipulation for any robot hardware"),
             "applications": ("Artly AI Applications | Professional Robotic Barista, Bartender & Teaism",
                              "Barista Bot\n"
                              "Bartender Bot brings precision, speed, and spectacle to modern beverage service."),
             "hardware": ("Artly AI Hardware | Bionic Hands, Humanoid Robots & VLA VisionArms",
                          "The Artly Barista Bot is an AI-powered robotic arm that functions as a barista.\n"
                          "Artly Humanoid Robot Gen1"),
             "research": ("Artly AI Research | Foundation Manipulation Models & AGI for Robotics",
                          "Artly develops revolutionary foundation manipulation models that can power robot hands to "
                          "finish complex tasks with or without demonstrations."),
             "customizations": ("Contact Artly AI | Partnership, Investment & Support", "Contact Artly"),
             "contact-us": ("Contact Artly AI", "Contact Artly"),
             "blogs": ("Artly AI Blog", "News from Artly."),
         }, [(f"{_ARTLY}/robot-school", "Robot School"), (f"{_ARTLY}/applications", "Applications"),
             (f"{_ARTLY}/customizations", "Customizations"), (f"{_ARTLY}/hardware", "Hardware"),
             (f"{_ARTLY}/contact-us", "Contact Us"), (f"{_ARTLY}/research", "Research"), (f"{_ARTLY}/blogs", "Blogs")])},

        {"domain": "forgebots.example", "expected": "Low",
         "evidence": {"builds_robots": ("confirmed", "Forgebots builds welding robots for automotive plants"),
                      "language_control": ("rejected", "there is no voice or language interface"),
                      "live_deployments": ("confirmed", "Running in 40 automotive plants")},
         "site": _site("https://forgebots.example", {
             "": ("Forgebots", "Forgebots builds welding robots for automotive plants."),
             "customers": ("Customers", "Running in 40 automotive plants across three continents."),
             "technology": ("Technology", "Programs are written by engineers in our offline CAD tool; "
                                          "there is no voice or language interface."),
             "careers": ("Careers", "Join our team in Detroit."),
             "about": ("About", "Founded in 2011."),
         }, [("/customers", "Customers"), ("/technology", "Technology"), ("/careers", "Careers"), ("/about", "About")])},
    ],
}

# ---------------------------------------------------------------------------
# Artly AI -> casino resorts (Bartender Bot)
# ---------------------------------------------------------------------------

CASINO_CRITERIA = [
    ("bars_lounges", "Several bars and lounges",
     "Dining or nightlife pages list several bars, lounges or cocktail venues on the property", 35),
    ("entertainment_venue", "Live entertainment venue",
     "Entertainment, shows or events pages describe a showroom, theater, arena or concert venue", 25),
    ("guest_automation", "Guest-facing automation",
     "Pages mention mobile ordering, self-service kiosks, robots or other automated guest service", 20),
    ("high_volume", "High guest volume",
     "Hotel or casino pages state many hotel rooms, a 24-hour casino floor or millions of visitors a year", 20),
]

CASINOS = {
    "name": "Artly AI → casino resorts (Bartender Bot)",
    "seller": "Artly AI", "offering": "Bartender Bot", "need": "consistent, high-volume cocktail service with fewer bartenders",
    "criteria": CASINO_CRITERIA, "icp": _icp("casino resorts", CASINO_CRITERIA),
    "required": {"bars_lounges"},
    "basis": {"bars_lounges": "need", "entertainment_venue": "fit", "guest_automation": "fit", "high_volume": "need"},
    "prospects": [
        {"domain": "silvermesa.example", "expected": "High",
         "evidence": {"bars_lounges": ("confirmed", "eight bars and lounges"),
                      "entertainment_venue": ("confirmed", "the 4,000-seat Mesa Arena hosts headline concerts"),
                      "high_volume": ("confirmed", "a 24-hour casino floor")},
         "site": _site("https://silvermesa.example", {
             "": ("Silver Mesa Resort & Casino", "A desert resort with a 24-hour casino floor, a spa and a golf course."),
             "dining": ("Dining", "From steaks to noodles, Silver Mesa has 14 restaurants and eight bars and lounges."),
             "entertainment": ("Entertainment", "All year, the 4,000-seat Mesa Arena hosts headline concerts and boxing."),
             "meetings": ("Meetings & Groups", "120,000 square feet of flexible meeting space."),
             "hotel": ("Hotel", "1,100 rooms and suites with mountain views."),
             "about": ("About Silver Mesa", "Family owned since 1998."),
             "careers": ("Careers", "Join our team of 3,000."),
         }, [("/dining", "Dining"), ("/entertainment", "Entertainment"), ("/meetings", "Meetings & Groups"),
             ("/hotel", "Hotel"), ("/about", "About Us"), ("/careers", "Careers")])},

        {"domain": "harborcrown.example", "expected": "High",
         "evidence": {"bars_lounges": ("confirmed", "Harbor Crown has five cocktail bars"),
                      "entertainment_venue": ("confirmed", "The Harbor Theater seats 1,500 for headline concerts"),
                      "guest_automation": ("confirmed", "order drinks from your phone"),
                      "high_volume": ("confirmed", "2,200 guest rooms")},
         "site": _site("https://harborcrown.example", {
             "": ("Harbor Crown Casino Hotel", "Waterfront gaming, dining and shows."),
             "about": ("About", "Harbor Crown opened on the waterfront in 2009."),
             "eat-drink": ("Restaurants & Bars", "Harbor Crown has five cocktail bars, including the rooftop Crown Lounge."),
             "shows": ("Shows", "The Harbor Theater seats 1,500 for headline concerts and comedy."),
             "hotel": ("Rooms & Suites", "2,200 guest rooms across two towers."),
             "mobile-ordering": ("Order from your phone", "Anywhere on the casino floor, order drinks from your phone."),
             "responsible-gaming": ("Responsible gaming", "Play responsibly."),
         }, [("/about", "About"), ("/eat-drink", "Restaurants & Bars"), ("/shows", "Shows"),
             ("/hotel", "Rooms & Suites"), ("/mobile-ordering", "Order from your phone"),
             ("/responsible-gaming", "Responsible gaming")])},

        {"domain": "pinehollow.example", "expected": "Low",
         "evidence": {"bars_lounges": ("rejected", "We do not serve alcohol")},
         "site": _site("https://pinehollow.example", {
             "": ("Pine Hollow Casino", "A cozy casino with 300 slot machines, open daily from 10am to 2am."),
             "dining": ("Dining", "The Hollow Café serves breakfast and lunch. We do not serve alcohol."),
             "events": ("Events", "Bingo every Tuesday in the community hall."),
             "about": ("About", "Owned by the tribe since 1994, with a 48-room lodge."),
             "promotions": ("Promotions", "Earn points on every visit."),
         }, [("/dining", "Dining"), ("/events", "Events"), ("/about", "About"), ("/promotions", "Promotions")])},

        {"domain": "desertbloom.example", "expected": "Medium",
         "evidence": {"bars_lounges": ("confirmed", "eleven bars and lounges"),
                      "entertainment_venue": ("rejected", "Desert Bloom has no showroom"),
                      "high_volume": ("confirmed", "3,000 rooms")},
         "site": _site("https://desertbloom.example", {
             "": ("Desert Bloom Casino Resort", "3,000 rooms, a casino and five pools."),
             "eat-drink": ("Bars & Lounges", "Sip something cold at one of our eleven bars and lounges."),
             "entertainment": ("Entertainment", "Desert Bloom has no showroom; entertainment is limited to poolside DJs."),
             "spa": ("Spa", "A 40,000 square foot spa."),
             "meetings": ("Meetings", "Ballrooms for up to 2,000 guests."),
             "about": ("About", "Part of a regional resort group."),
         }, [("/eat-drink", "Bars & Lounges"), ("/entertainment", "Entertainment"), ("/spa", "Spa"),
             ("/meetings", "Meetings"), ("/about", "About")])},

        # A hard case: the evidence sits behind links whose words say nothing ("Experiences",
        # "The Stage"), so neither version is expected to find all of it.
        {"domain": "bayview.example", "expected": "High",
         "evidence": {"bars_lounges": ("confirmed", "Six bars and lounges overlook the bay"),
                      "entertainment_venue": ("confirmed", "a 2,000-seat theater for touring concerts"),
                      "high_volume": ("confirmed", "1,800 rooms")},
         "site": _site("https://bayview.example", {
             "": ("Bayview Casino Hotel", "Bayview Casino Hotel: 1,800 rooms on the bay."),
             "experiences": ("Experiences", "Six bars and lounges overlook the bay, from a sake bar to a tiki lounge."),
             "stage": ("The Stage", "The Stage is a 2,000-seat theater for touring concerts."),
             "meetings": ("Meetings", "Plan your conference with us."),
             "about": ("About", "Bayview opened in 2001."),
             "careers": ("Careers", "Work at Bayview."),
             "gift-cards": ("Gift cards", "Give the gift of Bayview."),
             "promotions": ("Promotions", "This month's offers."),
         }, [("/experiences", "Experiences"), ("/stage", "The Stage"), ("/meetings", "Meetings"), ("/about", "About"),
             ("/careers", "Careers"), ("/gift-cards", "Gift cards"), ("/promotions", "Promotions")])},
    ],
}

SEGMENTS = [AGENTS, ROBOTICS, CASINOS]


def criterion_ids(segment):
    """Fixture criterion keys -> the ICP's criterion ids (build_icp makes ids from labels)."""
    return {key: c.id for (key, *_), c in zip(segment["criteria"], segment["icp"].criteria)}
