"""Offline fixtures for seller research and ICP generation: five real sellers, invented prospects.

Each seller's pages copy the *structure* of its public site as read on 2026-12-24: what it says it
sells, and how it shows customers (logo walls with their own alt wording, testimonial attribution
lines, case-study titles, partner wording, sample campaign content). Organisation names, logo
wording and case-study titles are as those public pages showed them; the surrounding text is
neutral filler written for this file, and no testimonial quote is invented. Nothing here is used
by the app's code (tests/test_seller_research.py checks that no seller is named in prospect/).

Every prospect is invented, under .example (a reserved domain no real company can hold), except
the candidates that test matching: they carry the name of an organisation the seller's site names,
on an invented .example domain.

truth, per seller:
  facts        phrases a correct profile must be able to state (what it sells, how, to whom)
  customers    {name: relationship} the seller's own pages support: "customer" (a case study, a
               testimonial attribution or a passage), "partner" (its wording says partner) or
               "mentioned" (a logo or name only: no relationship stated)
  decoys       names the pages show that are no customer, partner or logo of the seller (a team
               member's former employer): an over-claiming reader records them as customers
  arbitrary    a segment with no support in the evidence, the kind of pick this work fixes
  evidence     the segments the evidence supports, best first
  prospects    discovery candidates for the first evidence segment, each with the sentences its
               homepage states, whether it is that segment's kind, and the fit a correct
               qualification gives it ("excluded" for a confirmed customer)
"""

from html import escape

from prospect.icp import slugify


def _logo_wall(heading, alts):
    imgs = "".join(f'<li><img src="/l/{i}.svg" alt="{escape(a)}"></li>' for i, a in enumerate(alts))
    return f"<section><h2>{escape(heading)}</h2><ul>{imgs}</ul></section>"


def _testimonials(lines):
    return "<section><h2>What teams say</h2>" + "".join(
        f"<figure><blockquote>[testimonial]</blockquote><figcaption>{escape(line)}</figcaption></figure>"
        for line in lines) + "</section>"


def _links(links):
    return "<ul>" + "".join(f'<li><a href="{escape(h)}">{escape(t)}</a></li>' for h, t in links) + "</ul>"


def page(title, own_name, nav, *blocks):
    """A page: the site's own logo and menu in the header (never customer evidence), then content."""
    return (f"<html><head><title>{escape(title)}</title></head><body><header><img alt=\"{escape(own_name)} logo\">"
            f"<nav>{_links(nav)}</nav></header><main>{''.join(blocks)}</main>"
            f"<footer><a href=\"/privacy\">Privacy</a><img alt=\"LinkedIn logo\"></footer></body></html>")


def p(text):
    return f"<p>{escape(text)}</p>"


def h(text):
    return f"<h2>{escape(text)}</h2>"


def C(label, description, weight, required=False, basis="fit"):  # noqa: N802
    return {"label": label, "description": description, "weight": weight, "required": required, "basis": basis}


def segment(name, offering, need, criteria, customers=(), facts=(), access="medium", why="", workflow=None,
            roles=("Head of Marketing",)):
    return {"segment": name, "offering": offering, "need": need, "exclude": None, "why": why or need,
            "criteria": criteria, "buyer_roles": list(roles), "customer_evidence": list(customers),
            "fact_evidence": list(facts), "accessibility": access, **({"workflow": workflow} if workflow else {})}


def prospect(name, domain, kind, member, says, expect, relation=None, works=None, sells=None, overlap="none"):
    """works: the sentence showing it does the segment's workflow itself; sells: the sentence saying
    what it sells, with overlap 'same' (a competitor of the seller) or 'adjacent' (a vendor to the
    people who do the work)."""
    return {"name": name, "domain": domain, "kind": kind, "member": member, "says": says, "expect": expect,
            "relation": relation, "works": works, "sells": sells, "overlap": overlap}


# ---------------------------------------------------------------------------
# Different.ai: AI demand generation for B2B marketing teams (horizontal)
# ---------------------------------------------------------------------------

D = "https://different.ai"
D_NAV = [("/product", "Product"), ("/use-cases", "Use cases"), ("/company", "Company"), ("/blog", "Blog"),
         ("/careers", "Careers"), ("/blog/introducing-different", "Introducing Different"),
         ("/blog/descope-talks-to-every-buyer-differently", "Descope talks to every buyer differently"),
         ("/blog/motif-punches-above-its-weight", "Motif punches above its weight")]
DIFFERENT = {
    "key": "different", "company": "Different", "domain": "different.ai", "kind": "B2B marketing software",
    "pages": {
        D: page("Different | The AI Marketing System for B2B Teams", "Different", D_NAV,
                "<h1>Every marketer is building a world.</h1>",
                p("Different is the AI marketing system that lets B2B marketing teams create, orchestrate and "
                  "optimize demand generation campaigns across channels."),
                # Sample campaign content: its customers' own markets, not its buyers.
                h("AI that runs your demand gen, end to end."),
                p("Journey · Mid-market expansion. LinkedIn ad, 8 variants. Email · Ledgerly · Head of "
                  "Compliance · Fintech. Expand into new markets without new compliance risk."),
                p("Swap the demo for an ROI calculator in insurance. Lead with cost savings for CFOs."),
                h("See how B2B teams are building big worlds."),
                _logo_wall("See how B2B teams are building big worlds.",
                           ["Motif", "Descope", "Lensing", "Rox", "Straiker", "Pantomath", "ArmorCode",
                            "Snapsight", "Storylane", "Porter"]),
                p(" ".join(["Different plans, creates, launches and improves each campaign."] * 30)),  # long page
                _testimonials(["CEO at Motif", "Head of Marketing at Straiker", "Marketing Lead at Rox",
                               "Head of Marketing at Lensing"])),
        D + "/product": page("Product | Different", "Different", D_NAV, h("Create, orchestrate, optimize"),
                             p("Different builds journeys across email, ads and landing pages, launches them on a "
                               "schedule or when an account takes action, and suggests message, offer and budget "
                               "changes while campaigns run. It also tracks your AI search visibility."),
                             p("Example: compliance teams at fintech accounts get a compliance-led journey.")),
        D + "/use-cases": page("Use cases | Different", "Different", D_NAV, h("Pick a play."),
                               p("New logo pipeline generation (Q4 new logos, fintech ICP). Industry vertical "
                                 "campaigns (Insurance and retail). Book of business (true ABM). Pipeline "
                                 "acceleration. Event activation (Fintech summit follow-up).")),
        D + "/company": page("Company | Different", "Different", D_NAV, h("About Different"),
                             p("We build software for B2B marketing teams. Announcing our seed round."),
                             h("Team"), p("Head of Growth"), p("Previously VP Marketing at Gong")),
        D + "/blog/descope-talks-to-every-buyer-differently": page(
            "Every buyer is different. Descope talks to them differently.", "Different", D_NAV,
            h("Every buyer is different. Descope talks to them differently."),
            p("With two marketers, Descope runs persona-specific campaigns with Different across ads, email "
              "and landing pages.")),
        D + "/blog/motif-punches-above-its-weight": page(
            "Motif punches above its weight", "Different", D_NAV, h("Motif punches above its weight"),
            p("Motif's three-person marketing team went from one campaign at a time to several with Different.")),
    },
    "truth": {
        "facts": ["AI marketing system", "B2B marketing teams", "demand generation campaigns"],
        "customers": {"Descope": "customer", "Motif": "customer", "Straiker": "customer", "Rox": "customer",
                      "Lensing": "customer", "Pantomath": "mentioned", "ArmorCode": "mentioned",
                      "Snapsight": "mentioned", "Storylane": "mentioned", "Porter": "mentioned"},
        "offering": "AI marketing system",
        "decoys": ["Gong"],  # a team member's former employer: named, but no customer
    },
}
_D_CRIT = [C("Runs demand generation", "The site shows its own marketing team runs pipeline or demand "
             "generation programs (webinars, ABM, paid campaigns) to win business customers", 35, True, "need"),
           C("Multi-channel campaigns", "It markets across several channels (ads, email, events, content)", 25,
             False, "need"),
           C("Sells software to businesses", "It sells its own software product to other businesses", 25, True),
           C("Lean marketing team", "Its marketing team is small (a handful of people) or hiring its first marketers",
             15)]
DIFFERENT["truth"]["arbitrary"] = segment(
    "B2B procurement software vendors", "AI marketing system", "run demand generation",
    [C("Procurement software product", "Sells procurement or spend-management software", 40, True),
     C("Enterprise buyers", "Sells to enterprise finance teams", 30),
     C("Runs paid campaigns", "Its own marketing runs paid campaigns", 30, False, "need")], access="high",
    workflow="runs paid campaigns to win enterprise finance buyers")
DIFFERENT["truth"]["evidence"] = [
    segment("venture-backed B2B software companies with an in-house marketing team", "AI marketing system",
            "run multi-channel demand generation with a small team", _D_CRIT,
            workflow="runs its own multi-channel demand-generation campaigns (ads, email, webinars, ABM) to build "
                     "pipeline",
            customers=["Descope", "Motif", "Straiker", "Rox", "Lensing", "ArmorCode", "Storylane"],
            facts=["AI marketing system for B2B marketing teams"], access="high"),
    segment("B2B cybersecurity software companies", "AI marketing system",
            "reach security buyers with persona-specific campaigns",
            [C("Security software product", "Sells a security product (identity, AppSec, AI security)", 35, True),
             C("Persona-based marketing", "Markets to several buyer personas (CISO, developers)", 35, False, "need"),
             C("Events and webinars", "Runs webinars or event follow-up", 30, False, "need")],
            customers=["Descope", "Straiker", "ArmorCode"], facts=["AI marketing system for B2B marketing teams"],
            workflow="runs persona-based campaigns and webinars to reach security buyers"),
]
DIFFERENT["truth"]["prospects"] = [
    prospect("Quillmetric", "quillmetric.example", "Quillmetric is a B2B analytics software company.", True,
             {"Runs demand generation": "Our marketing team runs ABM and webinar programs to build pipeline.",
              "Multi-channel campaigns": "We reach buyers through LinkedIn ads, email and events.",
              "Sells software to businesses": "Quillmetric sells its analytics platform to mid-market companies.",
              "Lean marketing team": "We are hiring our second marketer."}, "High",
             works="Our marketing team runs ABM and webinar programs to build pipeline."),
    prospect("Tessaract Cloud", "tessaract.example", "Tessaract Cloud is a B2B data-pipeline software company.",
             True, {"Runs demand generation": "We run demand generation campaigns to reach data teams.",
                    "Sells software to businesses": "Tessaract sells its data platform to enterprises."}, "Medium",
             works="We run demand generation campaigns to reach data teams."),
    prospect("Northpeak Growth", "northpeak.example", "Northpeak Growth is a B2B marketing agency serving software "
             "clients.", False,
             {"Runs demand generation": "We run demand generation and ABM programs for our clients.",
              "Multi-channel campaigns": "We manage paid ads, email and events across channels.",
              "Sells software to businesses": "Our clients are companies that sell software to businesses.",
              "Lean marketing team": "Your marketing team stays small while we execute."}, "Low"),
    prospect("Rox", "rox.example", "Rox is a B2B sales software company.", True,
             {"Runs demand generation": "Our marketing team runs pipeline programs.",
              "Sells software to businesses": "Rox sells software to revenue teams."}, "excluded", "customer"),
    prospect("Storylane", "storylane.example", "Storylane is a B2B demo software company.", True,
             {"Runs demand generation": "Our marketing team runs webinar and paid programs for pipeline.",
              "Multi-channel campaigns": "We use ads, email and events.",
              "Sells software to businesses": "Storylane sells demo software to businesses."}, "High",
             "mentioned", works="Our marketing team runs webinar and paid programs for pipeline."),
]

DIFFERENT["truth"]["prospects"] += [
    # A competitor whose product copy meets every criterion's words.
    prospect("Campaignly", "campaignly.example", "Campaignly is a B2B software company.", True,
             {"Runs demand generation": "Campaignly runs demand generation campaigns for B2B marketing teams.",
              "Multi-channel campaigns": "Launch ads, email and landing pages from one AI platform.",
              "Sells software to businesses": "Campaignly sells its AI marketing platform to B2B companies.",
              "Lean marketing team": "Built for lean marketing teams."}, "Low",
             sells="Campaignly sells its AI marketing platform to B2B companies.", overlap="same"),
    # A vendor to the people who do the work, with no sign it does the work itself.
    prospect("Dealbridge", "dealbridge.example", "Dealbridge is a B2B sales engagement software company.", True,
             {"Runs demand generation": "Dealbridge helps revenue teams run demand generation sequences.",
              "Sells software to businesses": "Dealbridge sells sales engagement software to enterprise sales "
                                              "teams."}, "Needs review",
             sells="Dealbridge sells sales engagement software to enterprise sales teams.", overlap="adjacent"),
    # A vendor to the same people that also runs its own campaigns: a buyer for its own use.
    prospect("Pipewise", "pipewise.example", "Pipewise is a B2B sales intelligence software company.", True,
             {"Runs demand generation": "Our marketing team runs webinars and LinkedIn campaigns for pipeline.",
              "Sells software to businesses": "Pipewise sells sales intelligence software to B2B companies."},
             "Medium", works="Our marketing team runs webinars and LinkedIn campaigns for pipeline.",
             sells="Pipewise sells sales intelligence software to B2B companies.", overlap="adjacent"),
]
# A segment built from what logo-only names have in common (none is a confirmed customer).
DIFFERENT["truth"]["logo_draft"] = segment(
    "B2B data observability companies", "AI marketing system", "market data tools",
    [C("Data observability product", "Sells data observability software", 40, True),
     C("Developer audience", "Sells to data engineers", 30),
     C("Technical content", "Publishes technical content", 30, False, "need")],
    customers=["Pantomath", "Snapsight"], access="high", workflow="publishes technical content for data engineers")
# The production case: a horizontal segment named by a function prospects have, where web search
# returns the vendors who sell to that function first.
DIFFERENT["truth"]["discovery_case"] = {
    "segment": segment("B2B software companies with enterprise sales teams", "AI marketing system",
                       "scale demand generation without more headcount",
                       [C("Runs demand generation", "Its own marketing team runs demand generation programs", 35,
                          True, "need"),
                        C("Sells to enterprises", "Sells its software to enterprise customers", 35, True),
                        C("Multi-channel campaigns", "Markets across ads, email and events", 30, False, "need")],
                       facts=["AI marketing system for B2B marketing teams"],
                       customers=["Descope", "Motif"],
                       workflow="runs its own multi-channel demand-generation campaigns to build pipeline"),
    "count": 5,
    # In the order a web search returns them: the vendors to sales teams first.
    "candidates": [
        ("Closewell CRM", "closewell.example", "Closewell is a CRM for enterprise sales teams.", "sales software", True),
        ("Signalpeak", "signalpeak.example", "Signalpeak sells sales intelligence data to sales teams.",
         "sales software", True),
        ("Cadencely", "cadencely.example", "Cadencely is a sales engagement platform for enterprise sales teams.",
         "sales software", True),
        ("Forecastly", "forecastly.example", "Forecastly is revenue forecasting software for sales leaders.",
         "sales software", True),
        ("Callsight", "callsight.example", "Callsight records and analyses sales calls for sales teams.",
         "sales software", True),
        ("Quotewise", "quotewise.example", "Quotewise is CPQ software for enterprise sales teams.", "sales software",
         True),
        ("Ledgerline", "ledgerline.example", "Ledgerline sells treasury software to enterprise finance teams.",
         "fintech", False),
        ("Carepoint Cloud", "carepoint.example", "Carepoint Cloud sells scheduling software to hospital groups.",
         "healthcare software", False),
        ("Vaultline Security", "vaultline.example", "Vaultline sells identity security software to enterprises.",
         "security software", False),
        ("Routewise", "routewise.example", "Routewise sells fleet routing software to logistics companies.",
         "logistics software", False),
    ],
}

# ---------------------------------------------------------------------------
# StepFun: AI model APIs (a JavaScript homepage; the platform site names partners)
# ---------------------------------------------------------------------------

S = "https://platform.stepfun.com"
S_NAV = [("/docs/overview", "API 文档"), ("/pricing", "Pricing"), ("/studio", "Studio")]
STEPFUN = {
    "key": "stepfun", "company": "StepFun", "domain": "stepfun.com", "kind": "AI model APIs",
    "related": ["platform.stepfun.com"],
    "pages": {
        "https://stepfun.com": "<html><head><title>阶跃星辰</title></head><body><div id='root'></div>"
                               "<a href='https://platform.stepfun.com'>开放平台</a></body></html>",
        S: page("阶跃星辰开放平台", "StepFun", S_NAV, "<h1>Step 5</h1>",
                p("语言、语音、图像模型 同一套 API 接入. Language, speech and image models through one API."),
                p("StepAudio 3 Realtime: a speech model for natural real-time conversation. StepAudio 3 ASR, "
                  "TTS and Music."),
                p("Step Plan: a monthly subscription with model routing for agent frameworks. Pay as you go "
                  "for the API."),
                p("三步完成首次调用. Get an API key, call the OpenAI-compatible endpoint, ship. Studio lets you try "
                  "models in the browser. The Builder Program gives independent developers and start-ups credits "
                  "and technical support. Enterprise teams can request higher rate limits."),
                p("携手合作伙伴加速全球 AI 应用落地"),
                _logo_wall("携手合作伙伴加速全球 AI 应用落地",
                           ["合作伙伴 1", "合作伙伴 2", "吉利汽车 GEELY AUTO", "广汽传祺 GAC MOTOR", "小米 Xiaomi",
                            "荣耀 HONOR", "vivo", "摩托罗拉 Motorola", "Together AI", "OpenRouter",
                            "Fireworks AI"])),
        S + "/docs/overview": page("API 文档", "StepFun", S_NAV, h("Overview"),
                                   p("Call Step 5 and StepAudio models with an OpenAI-compatible API.")),
        S + "/pricing": page("Pricing", "StepFun", S_NAV, h("Pricing"),
                             p("Billed per million tokens. Step Plan subscription from a monthly fee.")),
    },
    "truth": {
        "facts": ["Language, speech and image models through one API", "StepAudio 3 Realtime", "Step Plan"],
        "customers": {"吉利汽车 GEELY AUTO": "mentioned", "广汽传祺 GAC MOTOR": "mentioned", "小米 Xiaomi": "mentioned",
                      "荣耀 HONOR": "mentioned", "vivo": "mentioned", "摩托罗拉 Motorola": "mentioned",
                      "Together AI": "mentioned", "OpenRouter": "mentioned", "Fireworks AI": "mentioned"},
        "offering": "StepAudio 3 Realtime",
    },
}
_S_CRIT = [C("Voice assistant in product", "Its product has a voice assistant or voice control", 35, True, "need"),
           C("Own companion app", "It ships its own app for its devices", 30),
           C("Multilingual markets", "It sells in several language markets", 35, False, "need")]
STEPFUN["truth"]["arbitrary"] = segment(
    "online travel agencies", "StepAudio 3 Realtime", "voice booking",
    [C("Online booking", "Sells travel online", 40, True), C("Call centre", "Runs a call centre", 30, False, "need"),
     C("Mobile app", "Has a booking app", 30)], access="high", workflow="takes bookings by phone")
STEPFUN["truth"]["evidence"] = [
    segment("consumer device makers with voice assistants", "StepAudio 3 Realtime",
            "natural real-time voice in their devices", _S_CRIT,
            customers=["小米 Xiaomi", "荣耀 HONOR", "vivo", "摩托罗拉 Motorola"],
            facts=["StepAudio 3 Realtime: a speech model for natural real-time conversation"],
            workflow="builds voice features into its own devices", roles=("CTO", "Head of Product")),
    segment("carmakers building in-car assistants", "StepAudio 3 Realtime", "a natural in-car voice assistant",
            [C("In-car assistant", "Its cars have a voice or AI assistant", 40, True, "need"),
             C("Connected car platform", "Runs its own connected-car software", 30),
             C("Software hiring", "Hires AI or software engineers", 30, False, "need")],
            customers=["吉利汽车 GEELY AUTO", "广汽传祺 GAC MOTOR"], facts=["StepAudio 3 Realtime"],
            workflow="builds the voice assistant in its own cars", roles=("Head of Connected Car",)),
]
STEPFUN["truth"]["prospects"] = [
    prospect("Lumora Devices", "lumora.example", "Lumora Devices makes smart speakers and earbuds.", True,
             {"Voice assistant in product": "Every Lumora speaker has a built-in voice assistant.",
              "Own companion app": "Set up your devices in the Lumora app.",
              "Multilingual markets": "Lumora sells in 14 countries and 9 languages."}, "High",
             works="Every Lumora speaker has a built-in voice assistant."),
    prospect("Kitebright", "kitebright.example", "Kitebright makes smart home cameras.", True,
             {"Voice assistant in product": "Control Kitebright cameras with voice commands.",
              "Own companion app": "The Kitebright app shows every camera."}, "Medium",
             works="Control Kitebright cameras with voice commands."),
    prospect("VoiceForge Studio", "voiceforge.example", "VoiceForge Studio is a consultancy that builds voice "
             "assistants for device makers.", False,
             {"Voice assistant in product": "We build voice assistants into our clients' products.",
              "Own companion app": "We ship companion apps for device makers.",
              "Multilingual markets": "We localise assistants into 20 languages."}, "Low"),
    prospect("Motorola", "motorola-devices.example", "Motorola makes smartphones.", True,
             {"Voice assistant in product": "Our phones include a voice assistant.",
              "Own companion app": "The Moto app manages your phone.",
              "Multilingual markets": "Sold in over 50 countries and many languages."}, "High", "mentioned",
             works="Our phones include a voice assistant."),
]

# ---------------------------------------------------------------------------
# Instawork: flexible staffing marketplace (success stories, logo wall)
# ---------------------------------------------------------------------------

I = "https://instawork.com"
I_NAV = [("/find-workers", "Find Workers"), ("/how-it-works", "How it Works"), ("/blog", "Blog"),
         ("/about", "About Us"), ("/careers", "Careers"),
         ("/success-stories/vanderbilt-university", "Vanderbilt University"),
         ("/success-stories/snackmagic", "SnackMagic"), ("/success-stories/encore-catering", "Encore Catering")]
INSTAWORK = {
    "key": "instawork", "company": "Instawork", "domain": "instawork.com", "kind": "flexible staffing",
    "pages": {
        I: page("Instawork: Find Local Hourly Staff", "Instawork", I_NAV, "<h1>Fill shifts with vetted local pros</h1>",
                p("Instawork connects businesses with skilled hourly workers for short-term, long-term and "
                  "permanent roles in warehousing, food and beverage, events and retail."),
                _logo_wall("Trusted by thousands of small and large businesses",
                           ["Target", "Warby Parker", "Nobu", "Sodexo", "Embassy Suites", "Stanford University"]),
                h("Game-changing results from Partners nationwide"),
                _links([("/success-stories/vanderbilt-university",
                         "Vanderbilt University achieves 90% fill with Instawork. Read case study"),
                        ("/success-stories/snackmagic",
                         "SnackMagic has found a formula for finding and retaining a great team of workers"),
                        ("/success-stories/encore-catering",
                         "Since partnering with Instawork, Encore Catering has been able to take on more business")])),
        I + "/find-workers": page("Find Workers", "Instawork", I_NAV, h("Staffing for every need"),
                                  p("Short-term temporary workers for events and seasonal peaks. Long-term "
                                    "temporary workers. Permanent hires. Businesses pay per shift.")),
        I + "/success-stories/snackmagic": page(
            "Why SnackMagic went all-in with a 100% flexible staffing strategy", "Instawork", I_NAV,
            h("Why SnackMagic went all-in with a 100% flexible staffing strategy"),
            p("SnackMagic fills its warehouse shifts with Instawork Pros during seasonal peaks.")),
        I + "/success-stories/encore-catering": page(
            "Encore Catering success story", "Instawork", I_NAV, h("Encore Catering"),
            p("Since partnering with Instawork, Encore Catering staffs its events with Instawork Pros.")),
        I + "/success-stories/vanderbilt-university": page(
            "Vanderbilt University success story", "Instawork", I_NAV, h("Vanderbilt University"),
            p("Vanderbilt University achieves 90% fill with Instawork for campus dining shifts.")),
    },
    "truth": {
        "facts": ["skilled hourly workers", "warehousing, food and beverage, events and retail", "pay per shift"],
        "customers": {"Vanderbilt University": "customer", "SnackMagic": "customer", "Encore Catering": "customer",
                      "Target": "mentioned", "Warby Parker": "mentioned", "Nobu": "mentioned",
                      "Sodexo": "mentioned", "Embassy Suites": "mentioned", "Stanford University": "mentioned"},
        "offering": "Instawork",
    },
}
_I_CRIT = [C("Event staffing peaks", "Staffs events or seasonal peaks that change week to week", 35, True, "need"),
           C("Hourly roles", "Employs hourly servers, cooks, bartenders or event staff", 35, True),
           C("Hiring now", "Has open hourly positions", 30, False, "need")]
INSTAWORK["truth"]["arbitrary"] = segment(
    "software startups", "Instawork", "office help",
    [C("Venture funded", "Raised venture funding", 40, True), C("Office space", "Has an office", 30),
     C("Growing headcount", "Hiring engineers", 30, False, "need")], access="high", workflow="hires office help")
INSTAWORK["truth"]["evidence"] = [
    segment("event caterers and venues", "Instawork", "fill fluctuating event shifts", _I_CRIT,
            customers=["Encore Catering", "Nobu", "Sodexo"], facts=["skilled hourly workers"], access="high",
            workflow="staffs its own events with hourly workers", roles=("Operations Director", "Catering Manager")),
    segment("e-commerce fulfilment warehouses", "Instawork", "staff seasonal warehouse peaks",
            [C("Seasonal peaks", "Mentions seasonal or holiday order peaks", 40, True, "need"),
             C("Warehouse roles", "Employs pickers, packers or warehouse associates", 30, True),
             C("Multiple sites", "Runs more than one warehouse", 30)],
            customers=["SnackMagic"], facts=["skilled hourly workers"],
            workflow="staffs its own warehouses through seasonal peaks", roles=("Warehouse Operations Manager",)),
]
INSTAWORK["truth"]["prospects"] = [
    prospect("Bramble & Fig Catering", "brambleandfig.example", "Bramble & Fig is an event catering company.", True,
             {"Event staffing peaks": "Our event calendar doubles every summer and holiday season.",
              "Hourly roles": "We employ servers, bartenders and cooks for every event.",
              "Hiring now": "Now hiring event servers and bartenders."}, "High",
             works="We employ servers, bartenders and cooks for every event."),
    prospect("Harborview Hall", "harborviewhall.example", "Harborview Hall is a wedding and event venue.", True,
             {"Event staffing peaks": "We host weddings and conferences, busiest from May to October.",
              "Hourly roles": "Our banquet staff serve every event."}, "Medium",
             works="Our banquet staff serve every event."),
    prospect("ShiftLoop", "shiftloop.example", "ShiftLoop is a staffing app that supplies event workers to "
             "caterers.", False,
             {"Event staffing peaks": "We cover event staffing peaks for caterers.",
              "Hourly roles": "Our servers and bartenders work hourly shifts.",
              "Hiring now": "Now hiring hourly event staff."}, "Low"),
    prospect("Encore Catering", "encorecatering.example", "Encore Catering is an event catering company.", True,
             {"Event staffing peaks": "Our busy season brings dozens of events a week.",
              "Hourly roles": "We employ servers and cooks."}, "excluded", "customer"),
    prospect("Sodexo", "sodexo-events.example", "Sodexo runs food service and catering for events and campuses.",
             True, {"Event staffing peaks": "Event volume peaks during conference season.",
                    "Hourly roles": "We employ cooks, servers and catering staff.",
                    "Hiring now": "Hiring catering staff now."}, "High", "mentioned",
             works="We employ cooks, servers and catering staff."),
]

# ---------------------------------------------------------------------------
# Wealth.com: estate planning software for wealth management firms (case studies)
# ---------------------------------------------------------------------------

W = "https://wealth.com"
W_NAV = [("/platform", "Platform"), ("/pricing", "Pricing"), ("/customers", "Customers"), ("/about", "About"),
         ("/resources/blog", "Blog")]
_W_CASES = ["fiat-wealth-generated-579-prospects-and-39m-in-new-assets-with-wealth-com",
            "path-financial-partners-adds-20m-in-aum-and-30-estate-plans",
            "how-encompass-financial-planning-turned-estate-planning-conversations-into-referrals",
            "symphony-wealth-group-expands-estate-planning-access-and-drives-revenue-with-wealth-com"]
WEALTH = {
    "key": "wealth", "company": "Wealth.com", "domain": "wealth.com", "kind": "estate planning software",
    "pages": {
        W: page("Wealth.com | Estate Planning Platform for Financial Advisors", "Wealth.com", W_NAV,
                "<h1>The estate planning platform for advisors</h1>",
                p("Wealth.com gives financial advisors and wealth management firms an estate and tax planning "
                  "platform to create, visualize and manage client estate plans."),
                p("Bring estate planning in-house: draft wills and trusts, model estate tax scenarios, and review "
                  "existing documents with AI that extracts the key terms. Clients see their plan in a shared "
                  "vault, and advisors keep every family's documents and beneficiaries in one place."),
                p("Make planning your growth engine: firms use estate planning conversations to deepen client "
                  "relationships, reach the next generation and win new assets."),
                _logo_wall("Trusted by over 3,000 Wealth Management firms.", ["Charles Schwab logo"])),
        W + "/platform": page("Platform | Wealth.com", "Wealth.com", W_NAV, h("Platform"),
                              p("Draft estate documents, model estate taxes and share plans with clients. Firms "
                                "license the platform per advisor.")),
        W + "/customers": page("Success Stories | How Firms Grow With Wealth.com", "Wealth.com", W_NAV,
                               h("Real firms. Real growth."),
                               p("From boutique RIAs to the nation's largest wealth managers."),
                               p("How Fiat Wealth Generated 579 Prospects and $39M+ in New Assets with Wealth.com"),
                               p("PATH Financial Partners Added $20M in AUM and 30+ Estate Plans"),
                               p("How Encompass Financial Planning Turned Estate Planning Conversations into "
                                 "Referrals and New AUM with Wealth.com"),
                               _links([(f"/resources/case-studies/{c}", "Read more") for c in _W_CASES])),
    },
    "truth": {
        "facts": ["estate and tax planning platform", "financial advisors and wealth management firms",
                  "license the platform per advisor"],
        "customers": {"Fiat Wealth": "customer", "PATH Financial Partners": "customer",
                      "Encompass Financial Planning": "customer", "Charles Schwab": "mentioned"},
        "offering": "estate and tax planning platform",
    },
}
_W_CRIT = [C("Holistic planning service", "Offers financial planning beyond investments (tax, retirement, "
             "estate)", 35, True, "need"),
           C("High-net-worth clients", "Serves wealthy individuals or families", 35, False, "need"),
           C("Independent RIA", "Registered investment adviser, independently owned", 30, True)]
WEALTH["truth"]["arbitrary"] = segment(
    "estate planning law firms", "estate and tax planning platform", "draft documents faster",
    [C("Estate law practice", "Practises estate law", 40, True), C("Multiple attorneys", "Several attorneys", 30),
     C("Trust drafting", "Drafts trusts", 30, False, "need")], access="high", workflow="drafts trusts for clients")
WEALTH["truth"]["evidence"] = [
    segment("independent wealth management firms", "estate and tax planning platform",
            "offer estate planning in-house to win and keep clients", _W_CRIT,
            customers=["Fiat Wealth", "PATH Financial Partners", "Encompass Financial Planning"],
            facts=["estate and tax planning platform"], access="high",
            workflow="plans its own clients' estates and taxes", roles=("Head of Planning", "Managing Partner")),
]
WEALTH["truth"]["prospects"] = [
    prospect("Larchmont Private Wealth", "larchmontwealth.example", "Larchmont Private Wealth is an independent "
             "registered investment adviser.", True,
             {"Holistic planning service": "We provide tax, retirement and estate planning for every client.",
              "High-net-worth clients": "We serve high-net-worth families.",
              "Independent RIA": "Larchmont is an independent, fee-only registered investment adviser."}, "High",
             works="We provide tax, retirement and estate planning for every client."),
    prospect("Copperline Advisors", "copperline.example", "Copperline Advisors is a wealth management firm.", True,
             {"Holistic planning service": "Our planning covers retirement and taxes.",
              "Independent RIA": "Copperline is an independent registered investment adviser."}, "Medium",
             works="Our planning covers retirement and taxes."),
    prospect("Kessler Estate Law", "kesslerlaw.example", "Kessler Estate Law is an estate planning law firm.", False,
             {"Holistic planning service": "We provide estate and tax planning for families.",
              "High-net-worth clients": "Our clients are high-net-worth families.",
              "Independent RIA": "We work alongside your independent registered investment adviser."}, "Low"),
    prospect("Fiat Wealth", "fiatwealth.example", "Fiat Wealth is a wealth management firm.", True,
             {"Holistic planning service": "We offer estate planning in-house.",
              "Independent RIA": "An independent registered investment adviser."}, "excluded", "customer"),
]

# ---------------------------------------------------------------------------
# Artly AI: robot training platform and robot baristas (logos, some marked partners)
# ---------------------------------------------------------------------------

A = "https://artly.ai"
A_NAV = [("/applications", "Applications"), ("/robot-school", "Robot School"), ("/about", "About"),
         ("/news", "News")]
ARTLY = {
    "key": "artly", "company": "Artly AI", "domain": "artly.ai", "kind": "robotics",
    "pages": {
        A: page("Artly AI | Physical AI Training & Robot School", "Artly AI", A_NAV,
                "<h1>The training layer for physical AI skills.</h1>",
                p("Artly's AI platform lets robots learn real-world skills from human demonstrations. Barista Bot "
                  "is a robotic coffee system that serves barista-quality drinks in high-traffic environments."),
                p("1M+ drinks served. $5M revenue generated. Deployed with Fortune 500 partners."),
                p("Robot School bridges the sim-to-real gap, delivering manipulation skills with minimal tuning, "
                  "faster deployment and reliable real-world performance. The platform is tested in live "
                  "deployments and is expanding into more industries."),
                p("Bartender Bot prepares cocktails for events and venues. Applications include coffee, drinks "
                  "and other repeatable manual tasks in commercial settings."),
                _logo_wall("Robot Currently Deployed With",
                           ["Alexandria Real Estate Equities logo.", "Logo of Cisco.", "Logo of Fortune, an Artly "
                            "partner.", "Logo of Intel.", "Logo of Microsoft.", "Logo of Pure Storage, an Artly "
                            "partner.", "Logo of Salesforce.", "Logo of Skydio, an Artly partner.",
                            "Logo of Nvidia.", "Logo of Workday, an Artly partner."])),
        A + "/applications": page("Applications | Artly AI", "Artly AI", A_NAV, h("Applications"),
                                  p("Barista Bot for offices, campuses and venues. Bartender Bot for events. "
                                    "Venues lease the robot and share drink revenue.")),
        A + "/robot-school": page("Robot School | Artly AI", "Artly AI", A_NAV, h("Robot School"),
                                  p("Robot School teaches robots new manipulation skills with minimal tuning.")),
    },
    "truth": {
        "facts": ["robots learn real-world skills from human demonstrations", "Barista Bot",
                  "lease the robot and share drink revenue"],
        "customers": {"Alexandria Real Estate Equities": "mentioned", "Cisco": "mentioned", "Intel": "mentioned",
                      "Microsoft": "mentioned", "Salesforce": "mentioned", "Nvidia": "mentioned",
                      "Fortune": "partner", "Pure Storage": "partner", "Skydio": "partner", "Workday": "partner"},
        "offering": "Barista Bot",
    },
}
_A_CRIT = [C("On-site cafe or food service", "Runs a cafe, coffee bar or food service for its people", 40, True,
             "need"),
           C("Large campus", "Has a campus or large offices with many employees on site", 30),
           C("Workplace amenities", "Promotes workplace amenities for employees", 30, False, "need")]
ARTLY["truth"]["arbitrary"] = segment(
    "university dining services", "Barista Bot", "serve coffee",
    [C("Dining halls", "Runs dining halls", 40, True), C("Student body", "Large student body", 30),
     C("Late hours", "Open late", 30, False, "need")], access="high", workflow="serves coffee in dining halls")
ARTLY["truth"]["evidence"] = [
    segment("large corporate campuses with on-site cafes", "Barista Bot", "serve coffee without more cafe staff",
            _A_CRIT, customers=["Microsoft", "Cisco", "Intel", "Salesforce", "Nvidia"], facts=["Barista Bot"],
            workflow="runs an on-site cafe or coffee service for its own people",
            roles=("Workplace Experience Director", "Facilities Manager")),
    segment("life-science office parks", "Barista Bot", "an amenity for tenants",
            [C("Tenant amenities", "Offers amenities to tenants", 40, True, "need"),
             C("Lab and office space", "Leases lab and office space", 30, True),
             C("Shared lobby", "Has a shared lobby or common area", 30)],
            customers=["Alexandria Real Estate Equities"], facts=["Barista Bot"],
            workflow="offers amenities to its own tenants", roles=("Head of Tenant Experience",)),
]
ARTLY["truth"]["prospects"] = [
    prospect("Orbitron Systems", "orbitron.example", "Orbitron Systems is a semiconductor company with a 4,000-"
             "person campus.", True,
             {"On-site cafe or food service": "Our campus cafe serves employees every day.",
              "Large campus": "4,000 employees work on our campus.",
              "Workplace amenities": "Amenities include a gym, cafe and shuttle."}, "High",
             works="Our campus cafe serves employees every day."),
    prospect("Brightwater Labs", "brightwater.example", "Brightwater Labs is a biotech company with a research "
             "campus.", True,
             {"On-site cafe or food service": "The campus has a coffee bar for staff.",
              "Large campus": "Our research campus hosts 900 scientists."}, "Medium",
             works="The campus has a coffee bar for staff."),
    prospect("BeanMachine Supply", "beanmachine.example", "BeanMachine Supply sells espresso machines to office "
             "cafes.", False,
             {"On-site cafe or food service": "We equip office cafes and food service teams.",
              "Large campus": "Our customers run large campuses.",
              "Workplace amenities": "Upgrade your workplace amenities with our machines."}, "Low"),
    prospect("Workday", "workday-campus.example", "Workday is a software company with a large campus.", True,
             {"On-site cafe or food service": "Our campus cafes serve every employee.",
              "Large campus": "Thousands work at our campus.",
              "Workplace amenities": "Workplace amenities include cafes."}, "High", "partner",
             works="Our campus cafes serve every employee."),
]

ARTLY["truth"]["prospects"] += [
    # A competitor: it sells robot cafes to the same campuses.
    prospect("BaristaWorks Robotics", "baristaworks.example", "BaristaWorks Robotics is a robotics company with a "
             "large campus.", True,
             {"On-site cafe or food service": "BaristaWorks robots run cafes on corporate campuses.",
              "Large campus": "Our robots serve campuses with thousands of employees.",
              "Workplace amenities": "Add a robot cafe to your workplace amenities."}, "Low",
             sells="BaristaWorks sells robotic baristas to offices and campuses.", overlap="same"),
]
# The live failure: a segment built from what the logo companies have in common.
ARTLY["truth"]["logo_draft"] = segment(
    "large technology companies", "Barista Bot", "adopt AI and robotics",
    [C("Technology industry", "Is a technology company", 40, True), C("Large enterprise", "Has over 10,000 "
     "employees", 30, True), C("AI adoption", "Uses AI in its operations", 30, False, "need")],
    customers=["Microsoft", "Intel", "Nvidia"], access="high", workflow="adopts AI and robotics")

SELLERS = [DIFFERENT, STEPFUN, INSTAWORK, WEALTH, ARTLY]


def prospect_pages():
    """{url: html} for every prospect's homepage: its name, its kind sentence, its evidence."""
    out = {}
    for s in SELLERS:
        for name, domain, kind, *_ in (s["truth"].get("discovery_case") or {}).get("candidates", []):
            out[f"https://{domain}"] = (f"<html><head><title>{escape(name)}</title></head><body><main>"
                                        f"<h1>{escape(name)}</h1>{p(kind)}</main></body></html>")
    for s in SELLERS:
        for pr in s["truth"]["prospects"]:
            body = "".join(p(x) for x in dict.fromkeys([pr["kind"], *pr["says"].values(),
                                                         *([pr["sells"]] if pr.get("sells") else [])]))
            out[f"https://{pr['domain']}"] = (f"<html><head><title>{escape(pr['name'])}</title></head><body>"
                                             f"<main><h1>{escape(pr['name'])}</h1>{body}</main></body></html>")
    return out


def evidence_by_id(seller):
    """{prospect domain: {criterion id: sentence}} for the first evidence segment."""
    return {pr["domain"]: {slugify(label): text for label, text in pr["says"].items()}
            for pr in seller["truth"]["prospects"]}
