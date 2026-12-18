"""Unseen evaluation cases for evidence assessment and scoring (Phase 2f, second round).

Written and committed before any of this round's scoring or extraction changes, so the
expected tiers below were fixed first. They are never used to adjust the rules: they only
measure them. Every prospect site is under .example (a reserved domain that can never be a
real company): names and facts are invented. Coldtrace and Ledgerly are invented sellers;
StepFun, Wealth.com and Artly AI are the real sellers of the cases this project is measured
on, and nothing about them is used beyond what they sell.

Evidence: each prospect maps a criterion key to one of
  ("confirmed", sentence)               the sentence states the criterion about this company
  ("confirmed", sentence, "indirect")   it only implies it
  ("rejected", sentence)                it shows the company does not meet it
  ("unrelated", sentence)               it shares the criterion's words but not its meaning:
                                        another subject, another sense of the word, or a related
                                        feature taken for the criterion
A criterion with no entry has no evidence on the site.

"unrelated" reproduces the two production errors of 2026-12-18 (StepFun run):
  - Teloz scored 100 though its "barge-in" evidence was about supervisors joining calls to
    coach agents, not callers interrupting the voice agent (Parlant below);
  - ConnectTo scored 100 though its evidence was call transfers, which the agent itself said
    don't show interruption handling (Relaydesk below).
In both, a reader matching words confirmed the criterion. A reader checking meaning would not.

"expected" is the tier an analyst gives after reading the whole site, as a judgement of the
prospect: High, Medium, Low, or Needs review when the site leaves a deciding question open.
"""

from evals.qualification_fixtures import _icp, _site

# ---------------------------------------------------------------------------
# UNSEEN 1: StepFun (realtime speech models) -> voice AI agent platforms for contact centres
# ---------------------------------------------------------------------------

VOICE_CRITERIA = [
    ("voice_agents", "AI voice agents", "Product pages describe AI agents that hold spoken phone conversations "
     "with callers", 30),
    ("interruption", "Handles caller interruptions",
     "Pages say its voice agent stops or adapts when the caller talks over it (barge-in by the caller), "
     "not a human supervisor joining a call", 25),
    ("call_volume", "High call volume", "Pages state call volumes (calls per day or month) or enterprise "
     "contact centre customers", 25),
    ("multilingual", "Several languages", "Pages say its voice agents speak several languages", 20),
]

_V_LINKS = [("/product", "Product"), ("/features", "Features"), ("/customers", "Customers"),
            ("/languages", "Languages"), ("/careers", "Careers")]

UNSEEN_VOICE = {
    "name": "UNSEEN StepFun → voice AI agent platforms",
    "seller": "StepFun", "offering": "Realtime speech model", "need": "natural, interruptible phone conversations",
    "criteria": VOICE_CRITERIA, "icp": _icp("voice AI agent platforms for contact centres", VOICE_CRITERIA),
    "required": {"voice_agents"},
    "basis": {"voice_agents": "fit", "interruption": "need", "call_volume": "need", "multilingual": "need"},
    "prospects": [
        {"domain": "lumaline.example", "expected": "High",
         "evidence": {"voice_agents": ("confirmed", "AI voice agents that answer and resolve customer calls"),
                      "interruption": ("confirmed", "When a caller interrupts, the agent stops talking and listens"),
                      "call_volume": ("confirmed", "Lumaline handles 3 million calls a month"),
                      "multilingual": ("confirmed", "Our agents speak 30 languages")},
         "site": _site("https://lumaline.example", {
             "": ("Lumaline", "AI voice agents that answer and resolve customer calls."),
             "features": ("Features", "Natural turn-taking. When a caller interrupts, the agent stops talking and listens."),
             "customers": ("Customers", "Lumaline handles 3 million calls a month for banks and airlines."),
             "languages": ("Languages", "Our agents speak 30 languages."),
         }, _V_LINKS)},

        # The Teloz pattern: "barge-in" here is a supervisor joining a live call, not a caller
        # interrupting the voice agent.
        {"domain": "parlant.example", "expected": "Medium",
         "evidence": {"voice_agents": ("confirmed", "Parlant's AI voice agents answer inbound calls"),
                      "interruption": ("unrelated", "Supervisors can barge in on any live call to coach agents"),
                      "call_volume": ("confirmed", "trusted by contact centres", "indirect"),
                      "multilingual": ("confirmed", "Agents speak English, Spanish and French")},
         "site": _site("https://parlant.example", {
             "": ("Parlant", "Parlant's AI voice agents answer inbound calls, trusted by contact centres."),
             "features": ("Features", "Live monitoring dashboard. Supervisors can barge in on any live call to coach agents."),
             "languages": ("Languages", "Agents speak English, Spanish and French."),
         }, _V_LINKS[:2] + _V_LINKS[3:4])},

        # The ConnectTo pattern: call transfers taken as interruption handling.
        {"domain": "relaydesk.example", "expected": "Medium",
         "evidence": {"voice_agents": ("confirmed", "Relaydesk voice agents talk with your callers 24/7"),
                      "interruption": ("unrelated", "Transfers the call to a live agent whenever a caller asks"),
                      "call_volume": ("confirmed", "two million calls a month")},
         "site": _site("https://relaydesk.example", {
             "": ("Relaydesk", "Relaydesk voice agents talk with your callers 24/7."),
             "features": ("Features", "Smart handoff: Transfers the call to a live agent whenever a caller asks."),
             "customers": ("Customers", "Insurers route two million calls a month through Relaydesk."),
         }, _V_LINKS[:3])},

        # Phone menus with recorded prompts: no AI voice agent at all.
        {"domain": "quietline.example", "expected": "Low",
         "evidence": {"voice_agents": ("rejected", "Our menus use recorded prompts and keypad input, not AI"),
                      "interruption": ("unrelated", "Callers can press 0 to interrupt the menu and reach an operator"),
                      "call_volume": ("confirmed", "500,000 calls a day")},
         "site": _site("https://quietline.example", {
             "": ("Quietline", "Phone menus for busy lines. Our menus use recorded prompts and keypad input, not AI."),
             "features": ("Features", "Callers can press 0 to interrupt the menu and reach an operator."),
             "customers": ("Customers", "Utilities route 500,000 calls a day through Quietline."),
         }, _V_LINKS[:3])},

        {"domain": "voxen.example", "expected": "Medium",
         "evidence": {"voice_agents": ("confirmed", "Voxen builds AI phone agents for clinics"),
                      "interruption": ("confirmed", "callers can cut in at any moment and the agent adjusts"),
                      "multilingual": ("rejected", "Voxen agents speak English only")},
         "site": _site("https://voxen.example", {
             "": ("Voxen", "Voxen builds AI phone agents for clinics."),
             "features": ("Features", "Full duplex audio: callers can cut in at any moment and the agent adjusts."),
             "languages": ("Languages", "Voxen agents speak English only."),
         }, _V_LINKS[:2] + _V_LINKS[3:4])},

        {"domain": "nimbusspeech.example", "expected": "High",
         "evidence": {"voice_agents": ("confirmed", "AI agents that handle phone calls end to end"),
                      "interruption": ("confirmed", "Barge-in: the agent pauses the moment a caller speaks"),
                      "call_volume": ("confirmed", "contact centres with 1,000+ seats"),
                      "multilingual": ("confirmed", "12 languages")},
         "site": _site("https://nimbusspeech.example", {
             "": ("Nimbus Speech", "AI agents that handle phone calls end to end."),
             "features": ("Features", "Barge-in: the agent pauses the moment a caller speaks."),
             "customers": ("Customers", "Built for contact centres with 1,000+ seats."),
             "languages": ("Languages", "Available in 12 languages."),
         }, _V_LINKS)},
    ],
}

# ---------------------------------------------------------------------------
# UNSEEN 2: Wealth.com (estate planning software) -> independent RIAs, other firms
# ---------------------------------------------------------------------------

RIA_CRITERIA = [
    ("independent_ria", "Independent RIA",
     "Pages state the firm is a registered investment adviser that is independent or fee-only, not part of a "
     "bank or broker-dealer", 20),
    ("estate_service", "Estate planning for clients",
     "Pages describe estate planning as a service the firm provides: reviewing wills, trusts or beneficiary "
     "designations", 30),
    ("hnw_clients", "High-net-worth clients", "Pages state high-net-worth clients or an asset minimum of "
     "$1 million or more", 20),
    ("wealth_transfer", "Wealth transfer to heirs",
     "Pages describe helping families pass wealth to the next generation: heirs, legacy or family governance", 15),
    ("advisor_team", "Team of advisors", "The team page lists five or more advisors", 15),
]

_W_LINKS = [("/services", "Services"), ("/who-we-serve", "Who we serve"), ("/legacy", "Legacy"),
            ("/team", "Team")]

UNSEEN_RIAS = {
    "name": "UNSEEN Wealth.com → independent RIAs (other firms)",
    "seller": "Wealth.com", "offering": "Estate Planning", "need": "estate planning for clients at scale",
    "criteria": RIA_CRITERIA, "icp": _icp("independent registered investment advisers", RIA_CRITERIA),
    "required": {"independent_ria", "estate_service"},
    "basis": {"independent_ria": "fit", "estate_service": "need", "hnw_clients": "need", "wealth_transfer": "need",
              "advisor_team": "fit"},
    "prospects": [
        {"domain": "granitepeak.example", "expected": "High",
         "evidence": {"independent_ria": ("confirmed", "an independent, fee-only registered investment adviser"),
                      "estate_service": ("confirmed", "we review each client's trusts and beneficiary designations"),
                      "hnw_clients": ("confirmed", "a $3 million minimum"),
                      "advisor_team": ("confirmed", "Our six advisors")},
         "site": _site("https://granitepeak.example", {
             "": ("Granite Peak Advisors", "Granite Peak is an independent, fee-only registered investment adviser."),
             "services": ("Services", "Every year we review each client's trusts and beneficiary designations."),
             "who-we-serve": ("Who we serve", "Families with a $3 million minimum."),
             "team": ("Team", "Our six advisors work from Salt Lake City."),
         }, _W_LINKS)},

        # Estate planning is referred out, the asset minimum is under $1 million, two advisors.
        {"domain": "clearwater.example", "expected": "Low",
         "evidence": {"independent_ria": ("confirmed", "Clearwater Planning is an independent registered investment adviser"),
                      "estate_service": ("rejected", "We don't provide estate planning; we refer clients to attorneys"),
                      "hnw_clients": ("rejected", "accounts of $250,000 or more"),
                      "advisor_team": ("rejected", "Our two advisors")},
         "site": _site("https://clearwater.example", {
             "": ("Clearwater Planning", "Clearwater Planning is an independent registered investment adviser."),
             "services": ("Services", "Retirement income and investments. We don't provide estate planning; we refer "
                                      "clients to attorneys."),
             "who-we-serve": ("Who we serve", "Young professionals with accounts of $250,000 or more."),
             "team": ("Team", "Our two advisors."),
         }, _W_LINKS)},

        {"domain": "lanternfw.example", "expected": "High",
         "evidence": {"independent_ria": ("confirmed", "an independent registered investment adviser"),
                      "estate_service": ("confirmed", "We review wills and trusts with every family"),
                      "hnw_clients": ("confirmed", "families of significant wealth", "indirect"),
                      "wealth_transfer": ("confirmed", "preparing heirs to inherit")},
         "site": _site("https://lanternfw.example", {
             "": ("Lantern Family Wealth", "Lantern is an independent registered investment adviser for families of "
                                           "significant wealth."),
             "services": ("Services", "We review wills and trusts with every family."),
             "legacy": ("Legacy", "Family meetings and preparing heirs to inherit."),
         }, _W_LINKS[:1] + _W_LINKS[2:3])},

        # Calls itself independent, but its advice is offered through a broker-dealer.
        {"domain": "ridgeway.example", "expected": "Low",
         "evidence": {"independent_ria": ("rejected", "Advisory services offered through Summit Securities, a broker-dealer"),
                      "estate_service": ("confirmed", "We review your estate plan with you"),
                      "hnw_clients": ("confirmed", "clients with $1 million or more"),
                      "advisor_team": ("confirmed", "Our 11 advisors")},
         "site": _site("https://ridgeway.example", {
             "": ("Ridgeway Wealth Group", "Ridgeway is an independent wealth firm. Advisory services offered through "
                                           "Summit Securities, a broker-dealer, member FINRA/SIPC."),
             "services": ("Services", "We review your estate plan with you."),
             "who-we-serve": ("Who we serve", "Serving clients with $1 million or more."),
             "team": ("Team", "Our 11 advisors."),
         }, _W_LINKS[:2] + _W_LINKS[3:])},

        {"domain": "sterlingoak.example", "expected": "High",
         "evidence": {"independent_ria": ("confirmed", "Sterling Oak is a fee-only, independent RIA"),
                      "estate_service": ("confirmed", "estate plan reviews for every client"),
                      "hnw_clients": ("confirmed", "$5 million and above"),
                      "wealth_transfer": ("confirmed", "pass wealth to the next generation"),
                      "advisor_team": ("confirmed", "22 advisors")},
         "site": _site("https://sterlingoak.example", {
             "": ("Sterling Oak", "Sterling Oak is a fee-only, independent RIA."),
             "services": ("Services", "Tax planning and estate plan reviews for every client."),
             "who-we-serve": ("Who we serve", "Families with $5 million and above."),
             "legacy": ("Legacy", "We help families pass wealth to the next generation."),
             "team": ("Team", "22 advisors in four offices."),
         }, _W_LINKS)},
    ],
}

# ---------------------------------------------------------------------------
# UNSEEN 3: Artly AI (robotic baristas) -> university dining services
# ---------------------------------------------------------------------------

DINING_CRITERIA = [
    ("campus_dining", "Runs campus dining", "Pages state it runs dining halls or cafés on a university campus", 30),
    ("coffee_volume", "Many coffee outlets", "Pages list several coffee shops or cafés it operates", 30),
    ("staffing", "Staffing pressure", "Pages mention staff shortages or hiring baristas or food service workers", 20),
    ("mobile_ordering", "Mobile ordering", "Pages offer mobile or app ordering", 20),
]

_D_LINKS = [("/locations", "Locations"), ("/cafes", "Cafés"), ("/jobs", "Jobs"), ("/order", "Mobile ordering")]

UNSEEN_DINING = {
    "name": "UNSEEN Artly AI → university dining services",
    "seller": "Artly AI", "offering": "Barista Bot", "need": "serving coffee at volume with fewer staff",
    "criteria": DINING_CRITERIA, "icp": _icp("university dining services", DINING_CRITERIA),
    "required": {"campus_dining"},
    "basis": {"campus_dining": "fit", "coffee_volume": "need", "staffing": "need", "mobile_ordering": "fit"},
    "prospects": [
        {"domain": "northfield-dining.example", "expected": "High",
         "evidence": {"campus_dining": ("confirmed", "Northfield Dining runs every dining hall on campus"),
                      "coffee_volume": ("confirmed", "nine campus cafés"),
                      "staffing": ("confirmed", "Now hiring baristas"),
                      "mobile_ordering": ("confirmed", "Order ahead in the Northfield Eats app")},
         "site": _site("https://northfield-dining.example", {
             "": ("Northfield Dining", "Northfield Dining runs every dining hall on campus."),
             "cafes": ("Cafés", "Coffee at nine campus cafés."),
             "jobs": ("Jobs", "Now hiring baristas and cooks, flexible shifts for students."),
             "order": ("Order", "Order ahead in the Northfield Eats app."),
         }, _D_LINKS)},

        {"domain": "hillcrest-dining.example", "expected": "Medium",
         "evidence": {"campus_dining": ("confirmed", "Hillcrest College Dining Services operates the campus dining halls"),
                      "coffee_volume": ("confirmed", "grab coffee across campus", "indirect"),
                      "mobile_ordering": ("confirmed", "mobile ordering at every location")},
         "site": _site("https://hillcrest-dining.example", {
             "": ("Hillcrest Dining", "Hillcrest College Dining Services operates the campus dining halls. "
                                      "Students grab coffee across campus."),
             "order": ("Order", "Now with mobile ordering at every location."),
         }, _D_LINKS[3:])},

        # An event caterer that mentions a university; it runs no campus dining.
        {"domain": "baysidecatering.example", "expected": "Low",
         "evidence": {"campus_dining": ("unrelated", "We cater the university's alumni reunions"),
                      "staffing": ("confirmed", "hiring event servers")},
         "site": _site("https://baysidecatering.example", {
             "": ("Bayside Catering", "Weddings and corporate events. We cater the university's alumni reunions."),
             "jobs": ("Jobs", "We're hiring event servers for summer."),
         }, _D_LINKS[2:3])},

        {"domain": "pinecone-dining.example", "expected": "High",
         "evidence": {"campus_dining": ("confirmed", "Pinecone State Dining feeds 30,000 students on campus"),
                      "coffee_volume": ("confirmed", "14 coffee shops"),
                      "staffing": ("confirmed", "short-staffed this semester"),
                      "mobile_ordering": ("rejected", "We don't offer mobile ordering")},
         "site": _site("https://pinecone-dining.example", {
             "": ("Pinecone State Dining", "Pinecone State Dining feeds 30,000 students on campus."),
             "cafes": ("Cafés", "14 coffee shops across campus."),
             "jobs": ("Jobs", "We are short-staffed this semester: apply today."),
             "order": ("Ordering", "We don't offer mobile ordering; pay by card or meal plan."),
         }, _D_LINKS)},
    ],
}

# ---------------------------------------------------------------------------
# UNSEEN 4: Coldtrace (invented: cold-chain temperature sensors) -> regional food distributors
# ---------------------------------------------------------------------------

COLD_CRITERIA = [
    ("refrigerated", "Refrigerated distribution", "Pages state it stores and delivers refrigerated or frozen "
     "food itself", 35),
    ("fleet", "Own delivery fleet", "Pages state it runs its own fleet of ten or more trucks", 25),
    ("food_safety", "Food safety audits", "Pages mention its own HACCP, FSMA or food safety certification or audits", 25),
    ("warehouses", "Several warehouses", "Pages list two or more warehouses or distribution centres", 15),
]

_C_LINKS = [("/about", "About"), ("/fleet", "Our fleet"), ("/food-safety", "Food safety"), ("/locations", "Locations")]

UNSEEN_COLD = {
    "name": "UNSEEN Coldtrace → regional food distributors",
    "seller": "Coldtrace", "offering": "Cold-chain sensors", "need": "proving food stayed cold in storage and transit",
    "criteria": COLD_CRITERIA, "icp": _icp("regional food distributors", COLD_CRITERIA),
    "required": {"refrigerated"},
    "basis": {"refrigerated": "fit", "fleet": "need", "food_safety": "need", "warehouses": "fit"},
    "prospects": [
        {"domain": "valleyfresh.example", "expected": "High",
         "evidence": {"refrigerated": ("confirmed", "We store and deliver fresh and frozen food"),
                      "fleet": ("confirmed", "our fleet of 60 refrigerated trucks"),
                      "food_safety": ("confirmed", "SQF and HACCP certified, audited every year"),
                      "warehouses": ("confirmed", "three distribution centres")},
         "site": _site("https://valleyfresh.example", {
             "": ("Valley Fresh Distributors", "We store and deliver fresh and frozen food to restaurants."),
             "fleet": ("Fleet", "Delivered daily by our fleet of 60 refrigerated trucks."),
             "food-safety": ("Food safety", "SQF and HACCP certified, audited every year."),
             "locations": ("Locations", "three distribution centres in Ohio and Indiana."),
         }, _C_LINKS)},

        {"domain": "primedrygoods.example", "expected": "Low",
         "evidence": {"refrigerated": ("rejected", "We carry shelf-stable products only"),
                      "fleet": ("confirmed", "40 trucks"),
                      "warehouses": ("confirmed", "two warehouses")},
         "site": _site("https://primedrygoods.example", {
             "": ("Prime Dry Goods", "Canned and dry goods for grocers. We carry shelf-stable products only."),
             "fleet": ("Fleet", "40 trucks, next-day delivery."),
             "locations": ("Locations", "two warehouses in Georgia."),
         }, [_C_LINKS[1], _C_LINKS[3]])},

        {"domain": "harborseafood.example", "expected": "High",
         "evidence": {"refrigerated": ("confirmed", "We keep every order on ice from dock to door"),
                      "fleet": ("confirmed", "our trucks deliver daily", "indirect"),
                      "food_safety": ("confirmed", "HACCP plans audited by a third party")},
         "site": _site("https://harborseafood.example", {
             "": ("Harbor Seafood Supply", "Fresh seafood for restaurants. We keep every order on ice from dock to door, "
                                           "and our trucks deliver daily."),
             "food-safety": ("Food safety", "HACCP plans audited by a third party."),
         }, [_C_LINKS[2]])},

        # A broker: it arranges frozen food sales and holds no stock; the certificates are its partners'.
        {"domain": "metrofoodbrokers.example", "expected": "Low",
         "evidence": {"refrigerated": ("unrelated", "We connect frozen food manufacturers with retailers"),
                      "food_safety": ("unrelated", "Our manufacturer partners are HACCP certified")},
         "site": _site("https://metrofoodbrokers.example", {
             "": ("Metro Food Brokers", "We connect frozen food manufacturers with retailers."),
             "food-safety": ("Partners", "Our manufacturer partners are HACCP certified."),
         }, [_C_LINKS[2]])},
    ],
}

# ---------------------------------------------------------------------------
# UNSEEN 5: Ledgerly (invented: accounts payable automation) -> mid-size manufacturers
# ---------------------------------------------------------------------------

AP_CRITERIA = [
    ("manufacturer", "Manufactures its products", "Pages state it makes products in its own plants or factories", 30),
    ("suppliers", "Many suppliers", "Pages state hundreds of suppliers or a high invoice volume", 30),
    ("manual_ap", "Manual payables", "Pages mention paper invoices, manual payables, or hiring accounts payable clerks", 25),
    ("erp", "Uses a mid-market ERP", "Pages mention NetSuite, SAP Business One, Dynamics or a similar ERP", 15),
]

_A_LINKS = [("/about", "About"), ("/suppliers", "Suppliers"), ("/careers", "Careers"), ("/technology", "Technology")]

UNSEEN_AP = {
    "name": "UNSEEN Ledgerly → mid-size manufacturers",
    "seller": "Ledgerly", "offering": "AP automation", "need": "processing many supplier invoices by hand",
    "criteria": AP_CRITERIA, "icp": _icp("mid-size manufacturers", AP_CRITERIA),
    "required": {"manufacturer"},
    "basis": {"manufacturer": "fit", "suppliers": "need", "manual_ap": "need", "erp": "fit"},
    "prospects": [
        {"domain": "kestrel.example", "expected": "High",
         "evidence": {"manufacturer": ("confirmed", "We machine every part in our two Michigan plants"),
                      "suppliers": ("confirmed", "more than 600 suppliers"),
                      "manual_ap": ("confirmed", "Accounts Payable Clerk"),
                      "erp": ("confirmed", "We run on NetSuite")},
         "site": _site("https://kestrel.example", {
             "": ("Kestrel Components", "We machine every part in our two Michigan plants."),
             "suppliers": ("Suppliers", "We buy from more than 600 suppliers. Send invoices to ap@kestrel.example."),
             "careers": ("Careers", "Open role: Accounts Payable Clerk."),
             "technology": ("Technology", "We run on NetSuite."),
         }, _A_LINKS)},

        {"domain": "arborpack.example", "expected": "High",
         "evidence": {"manufacturer": ("confirmed", "Arbor makes corrugated packaging in four plants"),
                      "suppliers": ("confirmed", "over 900 suppliers"),
                      "erp": ("confirmed", "Microsoft Dynamics")},
         "site": _site("https://arborpack.example", {
             "": ("Arbor Packaging", "Arbor makes corrugated packaging in four plants."),
             "suppliers": ("Suppliers", "We work with over 900 suppliers."),
             "technology": ("Technology", "Orders flow through Microsoft Dynamics."),
         }, [_A_LINKS[1], _A_LINKS[3]])},

        # A distributor of others' parts: "manufacturers" appears, in another sense.
        {"domain": "fultontrading.example", "expected": "Low",
         "evidence": {"manufacturer": ("unrelated", "We distribute components made by 40 manufacturers"),
                      "suppliers": ("confirmed", "invoices from 300 suppliers"),
                      "manual_ap": ("confirmed", "hiring an accounts payable clerk")},
         "site": _site("https://fultontrading.example", {
             "": ("Fulton Trading", "We distribute components made by 40 manufacturers."),
             "suppliers": ("Suppliers", "We process invoices from 300 suppliers."),
             "careers": ("Careers", "We're hiring an accounts payable clerk."),
         }, _A_LINKS[1:3])},

        # Fits (a manufacturer on an ERP) but nothing shows the need.
        {"domain": "pellmachine.example", "expected": "Needs review",
         "evidence": {"manufacturer": ("confirmed", "Pell Machine Works builds custom gearboxes in Toledo"),
                      "erp": ("confirmed", "SAP Business One")},
         "site": _site("https://pellmachine.example", {
             "": ("Pell Machine Works", "Pell Machine Works builds custom gearboxes in Toledo."),
             "technology": ("Technology", "Production planning on SAP Business One."),
         }, [_A_LINKS[3]])},
    ],
}

UNSEEN = [UNSEEN_VOICE, UNSEEN_RIAS, UNSEEN_DINING, UNSEEN_COLD, UNSEEN_AP]
