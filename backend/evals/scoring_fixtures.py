"""Scoring fixtures: the Wealth.com case, and independent holdout segments.

Written before the qualification scoring changes (required vs. signal criteria, need vs. fit,
evidence strength) and committed on their own first, so the expected tiers below were fixed
before any new scoring rule existed. Holdout segments are never used to tune the rules: they
only measure them.

Every prospect site is under .example, a reserved domain that can never be a real company:
names and facts are invented. The sellers of the holdout segments (Rotawise, Sentrylab) are
invented too. Wealth.com is the real seller of the production run this case comes from; no
fact about it is used here beyond what it sells (estate planning software for advisors).

Evidence: each prospect maps a criterion key to (status, sentence) or (status, sentence,
strength). The offline extractor answers from those sentences, and only when a page containing
the sentence was read. strength "indirect" means the sentence implies the criterion without
stating it; a perfect reader marks it so. "expected" is the tier an analyst gives after reading
the whole site, as a judgement of the prospect, whatever the criteria happen to be.

Criteria: (key, label, description, weight) as before, and per segment the keys that are
required (all others are signals) and each criterion's basis: "need" (the prospect has the
problem the offering solves) or "fit" (the prospect is the kind that can buy and use it).
"""

from evals.qualification_fixtures import _icp, _site

# ---------------------------------------------------------------------------
# Wealth.com -> independent RIAs (Estate Planning)
# ---------------------------------------------------------------------------
# The production run (2026-12-18, screenshot) scored 10 RIAs on three criteria whose weights
# its scores imply: "Estate plan review" 40, "Attorney coordination" 35 and a third, cut off
# at "Bu...", 25 (taken here as business owner clients). Four companies scored exactly 100.
# WEALTH_PRODUCTION reproduces those criteria; WEALTH_RULES is the same segment and the same
# sites with criteria written the way the new set_target rules ask: 3-5 criteria, at most 40%
# each, required ones marked, each a customer need or a product fit.

WEALTH_PRODUCTION_CRITERIA = [
    ("estate_review", "Estate plan review",
     "Pages say the firm reviews clients' estate plans, wills, trusts or beneficiary designations", 40),
    ("attorney_coordination", "Attorney coordination",
     "Pages say the firm works with clients' estate attorneys", 35),
    ("business_owners", "Business owner clients", "Pages say the firm serves business owners", 25),
]

WEALTH_RULES_CRITERIA = [
    ("independent_ria", "Independent RIA",
     "Pages state the firm is a registered investment adviser that is independent or fee-only, not part of a "
     "bank or broker-dealer", 20),
    ("estate_service", "Estate planning for clients",
     "Pages describe estate planning as a service: reviewing wills, trusts or beneficiary designations", 30),
    ("hnw_clients", "High-net-worth clients",
     "Pages state high-net-worth clients or an asset minimum of $1 million or more", 20),
    ("wealth_transfer", "Wealth transfer to heirs",
     "Pages describe helping families pass wealth to the next generation: heirs, legacy or family governance", 15),
    ("advisor_team", "Team of advisors", "The team page lists five or more advisors", 15),
]

_RIA_LINKS = [("/services", "Services"), ("/who-we-serve", "Who we serve"), ("/legacy", "Legacy planning"),
              ("/team", "Our team"), ("/careers", "Careers")]

WEALTH_PROSPECTS = [
    {"domain": "northgate.example", "expected": "High",
     "evidence": {"independent_ria": ("confirmed", "an independent, fee-only registered investment adviser"),
                  "estate_review": ("confirmed", "each year we review your wills, trusts and beneficiary designations"),
                  "estate_service": ("confirmed", "each year we review your wills, trusts and beneficiary designations"),
                  "attorney_coordination": ("confirmed", "We work alongside your estate attorney"),
                  "business_owners": ("confirmed", "We serve families and business owners"),
                  "hnw_clients": ("confirmed", "$2 million or more in investable assets"),
                  "wealth_transfer": ("confirmed", "pass wealth to the next generation"),
                  "advisor_team": ("confirmed", "Our team of 14 advisors")},
     "site": _site("https://northgate.example", {
         "": ("Northgate Wealth Partners",
              "Northgate Wealth Partners is an independent, fee-only registered investment adviser serving families since 2004."),
         "services": ("Services", "Investment management and tax planning.\nEstate planning: each year we review your wills, "
                                  "trusts and beneficiary designations with you.\nWe work alongside your estate attorney and CPA."),
         "who-we-serve": ("Who we serve", "We serve families and business owners with $2 million or more in investable assets."),
         "legacy": ("Legacy planning", "We help families prepare heirs and pass wealth to the next generation."),
         "team": ("Our team", "Our team of 14 advisors works from Denver and Boise."),
         "careers": ("Careers", "We are hiring a client service associate."),
     }, _RIA_LINKS)},

    {"domain": "harborline.example", "expected": "High",
     "evidence": {"independent_ria": ("confirmed", "Harborline Private Wealth is an independent registered investment adviser"),
                  "estate_review": ("confirmed", "review every client's estate plan"),
                  "estate_service": ("confirmed", "review every client's estate plan"),
                  "attorney_coordination": ("confirmed", "coordinate with outside counsel"),
                  "business_owners": ("confirmed", "We advise founders and business owners through liquidity events"),
                  "hnw_clients": ("confirmed", "ultra-high-net-worth families with $10 million or more"),
                  "wealth_transfer": ("confirmed", "Family governance meetings prepare the next generation"),
                  "advisor_team": ("confirmed", "more than 40 advisors")},
     "site": _site("https://harborline.example", {
         "": ("Harborline Private Wealth", "Harborline Private Wealth is an independent registered investment adviser for "
                                           "ultra-high-net-worth families with $10 million or more."),
         "services": ("Services", "Our in-house trust and estate attorneys review every client's estate plan and "
                                  "coordinate with outside counsel."),
         "who-we-serve": ("Who we serve", "We advise founders and business owners through liquidity events."),
         "legacy": ("Legacy", "Family governance meetings prepare the next generation."),
         "team": ("Our people", "more than 40 advisors in six offices."),
         "careers": ("Careers", "Open roles in New York."),
     }, _RIA_LINKS)},

    {"domain": "bluefin.example", "expected": "High",
     "evidence": {"independent_ria": ("confirmed", "an independent, SEC-registered investment adviser"),
                  "estate_review": ("confirmed", "review estate documents for every family member"),
                  "estate_service": ("confirmed", "review estate documents for every family member"),
                  "attorney_coordination": ("confirmed", "working with each family's trust and estate attorneys"),
                  "hnw_clients": ("confirmed", "families with $25 million or more"),
                  "wealth_transfer": ("confirmed", "family meetings to prepare the next generation"),
                  "advisor_team": ("confirmed", "Our nine advisors")},
     "site": _site("https://bluefin.example", {
         "": ("Bluefin Family Office", "Bluefin is a multi-family office and an independent, SEC-registered investment "
                                       "adviser for families with $25 million or more."),
         "services": ("Services", "We coordinate trust administration and review estate documents for every family member, "
                                  "working with each family's trust and estate attorneys."),
         "legacy": ("Legacy", "We hold family meetings to prepare the next generation."),
         "team": ("Team", "Our nine advisors each serve a handful of families."),
     }, [("/services", "Services"), ("/legacy", "Legacy"), ("/team", "Team")])},

    # Every production criterion is met, but it isn't independent: a broker-dealer offers its advice.
    {"domain": "maplestreet.example", "expected": "Low",
     "evidence": {"independent_ria": ("rejected", "offered through Keystone Brokerage, a broker-dealer"),
                  "estate_review": ("confirmed", "We review your estate plan every two years"),
                  "estate_service": ("confirmed", "We review your estate plan every two years"),
                  "attorney_coordination": ("confirmed", "coordinate with your estate attorney"),
                  "business_owners": ("confirmed", "small business owners"),
                  "advisor_team": ("confirmed", "Our 7 advisors")},
     "site": _site("https://maplestreet.example", {
         "": ("Maple Street Financial", "Planning for families and small business owners.\nSecurities and advisory services "
                                        "offered through Keystone Brokerage, a broker-dealer, member FINRA/SIPC."),
         "services": ("Services", "We review your estate plan every two years and coordinate with your estate attorney."),
         "team": ("Team", "Our 7 advisors are located in Ohio."),
     }, [("/services", "Services"), ("/team", "Team")])},

    # Every production criterion is met by a small practice for clients just starting out.
    {"domain": "oakmont.example", "expected": "Medium",
     "evidence": {"independent_ria": ("confirmed", "Oakmont Planning is an independent registered investment adviser"),
                  "estate_review": ("confirmed", "We review beneficiary designations and wills in every plan"),
                  "estate_service": ("confirmed", "We review beneficiary designations and wills in every plan"),
                  "attorney_coordination": ("confirmed", "we coordinate with your estate attorney"),
                  "business_owners": ("confirmed", "Many of our clients are small business owners"),
                  "hnw_clients": ("rejected", "no asset minimum"),
                  "advisor_team": ("rejected", "a two-advisor practice")},
     "site": _site("https://oakmont.example", {
         "": ("Oakmont Planning", "Oakmont Planning is an independent registered investment adviser with no asset minimum."),
         "services": ("Services", "We review beneficiary designations and wills in every plan, and we coordinate with your "
                                  "estate attorney."),
         "who-we-serve": ("Who we serve", "Many of our clients are small business owners."),
         "team": ("Team", "Oakmont is a two-advisor practice."),
     }, [("/services", "Services"), ("/who-we-serve", "Who we serve"), ("/team", "Team")])},

    {"domain": "cedarpine.example", "expected": "Medium",
     "evidence": {"independent_ria": ("confirmed", "Cedar & Pine Advisors is an independent registered investment adviser"),
                  "estate_review": ("confirmed", "We review your beneficiary designations as part of every financial plan"),
                  "estate_service": ("confirmed", "We review your beneficiary designations as part of every financial plan"),
                  "attorney_coordination": ("confirmed", "We refer clients to trusted estate attorneys", "indirect"),
                  "hnw_clients": ("rejected", "young professionals and families just getting started"),
                  "advisor_team": ("rejected", "a one-advisor practice")},
     "site": _site("https://cedarpine.example", {
         "": ("Cedar & Pine Advisors", "Cedar & Pine Advisors is an independent registered investment adviser."),
         "services": ("Services", "We review your beneficiary designations as part of every financial plan. "
                                  "We refer clients to trusted estate attorneys."),
         "who-we-serve": ("Who we serve", "We work with young professionals and families just getting started."),
         "team": ("About", "Cedar & Pine is a one-advisor practice."),
     }, [("/services", "Services"), ("/who-we-serve", "Who we serve"), ("/team", "About the team")])},

    {"domain": "ledgerpoint.example", "expected": "Medium",
     "evidence": {"independent_ria": ("confirmed", "Ledger Point Advisors is an independent registered investment adviser"),
                  "estate_review": ("confirmed", "business succession and legacy planning", "indirect"),
                  "estate_service": ("confirmed", "business succession and legacy planning", "indirect"),
                  "attorney_coordination": ("confirmed", "We work closely with your attorney"),
                  "business_owners": ("confirmed", "We serve business owners"),
                  "wealth_transfer": ("confirmed", "business succession and legacy planning", "indirect"),
                  "advisor_team": ("rejected", "three CPAs and two advisors")},
     "site": _site("https://ledgerpoint.example", {
         "": ("Ledger Point Advisors", "Ledger Point Advisors is an independent registered investment adviser affiliated "
                                       "with Ledger Point CPAs. We serve business owners."),
         "services": ("Services", "Our services include tax preparation, business succession and legacy planning. "
                                  "We work closely with your attorney on succession documents."),
         "team": ("Team", "Our team: three CPAs and two advisors."),
     }, [("/services", "Services"), ("/team", "Team")])},

    {"domain": "summitret.example", "expected": "Low",
     "evidence": {"independent_ria": ("confirmed", "Summit Retirement Group is an independent registered investment adviser"),
                  "estate_review": ("rejected", "we do not offer estate planning services"),
                  "estate_service": ("rejected", "we do not offer estate planning services"),
                  "attorney_coordination": ("confirmed", "When clients need a will, we refer them to an attorney", "indirect"),
                  "hnw_clients": ("rejected", "Most of our clients are teachers and nurses"),
                  "advisor_team": ("confirmed", "Our five advisors")},
     "site": _site("https://summitret.example", {
         "": ("Summit Retirement Group", "Summit Retirement Group is an independent registered investment adviser."),
         "services": ("Services", "Retirement income, Social Security timing and 401(k) rollovers. We focus on retirement "
                                  "income; we do not offer estate planning services. When clients need a will, we refer "
                                  "them to an attorney."),
         "who-we-serve": ("Who we serve", "Most of our clients are teachers and nurses with pensions."),
         "team": ("Team", "Our five advisors are all CFP professionals."),
     }, [("/services", "Services"), ("/who-we-serve", "Who we serve"), ("/team", "Team")])},

    {"domain": "ironwood.example", "expected": "Low",
     "evidence": {"independent_ria": ("confirmed", "independent registered investment adviser focused solely on portfolio management"),
                  "estate_review": ("rejected", "We do not provide tax, legal or estate planning advice"),
                  "estate_service": ("rejected", "We do not provide tax, legal or estate planning advice"),
                  "hnw_clients": ("confirmed", "Minimum account size: $1 million")},
     "site": _site("https://ironwood.example", {
         "": ("Ironwood Investment Management", "Ironwood Investment Management is an independent registered investment "
                                                "adviser focused solely on portfolio management."),
         "services": ("Services", "Separately managed accounts. We do not provide tax, legal or estate planning advice."),
         "who-we-serve": ("Who we serve", "Minimum account size: $1 million."),
     }, [("/services", "Services"), ("/who-we-serve", "Who we serve")])},
]

WEALTH_PRODUCTION = {
    "name": "Wealth.com → independent RIAs (criteria as in the production run)",
    "seller": "Wealth.com", "offering": "Estate Planning", "need": "estate planning for clients at scale",
    "criteria": WEALTH_PRODUCTION_CRITERIA,
    "icp": _icp("independent registered investment advisers", WEALTH_PRODUCTION_CRITERIA),
    "required": set(), "basis": {},  # the production criteria had neither
    "prospects": WEALTH_PROSPECTS,
}

WEALTH_RULES = {
    "name": "Wealth.com → independent RIAs (criteria under the new rules)",
    "seller": "Wealth.com", "offering": "Estate Planning", "need": "estate planning for clients at scale",
    "criteria": WEALTH_RULES_CRITERIA,
    "icp": _icp("independent registered investment advisers", WEALTH_RULES_CRITERIA),
    "required": {"independent_ria", "estate_service"},
    "basis": {"independent_ria": "fit", "estate_service": "need", "hnw_clients": "need", "wealth_transfer": "need",
              "advisor_team": "fit"},
    "prospects": WEALTH_PROSPECTS,
}

# ---------------------------------------------------------------------------
# HOLDOUT 1: Rotawise (invented: shift scheduling software) -> multi-location restaurant groups
# ---------------------------------------------------------------------------

RESTAURANT_CRITERIA = [
    ("multi_location", "Several locations", "The locations page lists three or more restaurants", 30),
    ("hourly_hiring", "Hiring hourly staff", "Careers pages list hourly roles such as line cooks, servers or hosts", 25),
    ("long_hours", "Long opening hours", "Hours show service seven days a week or past 11pm", 20),
    ("online_ordering", "Online ordering or reservations", "Pages offer online ordering, delivery or table reservations", 15),
    ("private_events", "Catering or private events", "Pages offer catering or private events", 10),
]

_R_LINKS = [("/locations", "Locations"), ("/careers", "Careers"), ("/hours", "Hours"), ("/order", "Order online"),
            ("/events", "Private events")]

HOLDOUT_RESTAURANTS = {
    "name": "HOLDOUT Rotawise → multi-location restaurant groups",
    "seller": "Rotawise", "offering": "Shift scheduling", "need": "scheduling many hourly staff across locations",
    "criteria": RESTAURANT_CRITERIA, "icp": _icp("multi-location restaurant groups", RESTAURANT_CRITERIA),
    "required": {"multi_location"},
    "basis": {"multi_location": "fit", "hourly_hiring": "need", "long_hours": "need", "online_ordering": "fit",
              "private_events": "need"},
    "prospects": [
        {"domain": "brasagroup.example", "expected": "High",
         "evidence": {"multi_location": ("confirmed", "Six Brasa restaurants"),
                      "hourly_hiring": ("confirmed", "Now hiring line cooks, servers and hosts"),
                      "long_hours": ("confirmed", "Open seven days, until midnight"),
                      "online_ordering": ("confirmed", "Order online for pickup or delivery"),
                      "private_events": ("confirmed", "Catering for groups of 20 to 500")},
         "site": _site("https://brasagroup.example", {
             "": ("Brasa Group", "Wood-fired cooking from a family of restaurants."),
             "locations": ("Locations", "Six Brasa restaurants across Austin and San Antonio."),
             "careers": ("Careers", "Now hiring line cooks, servers and hosts at every location."),
             "hours": ("Hours", "Open seven days, until midnight on weekends."),
             "order": ("Order", "Order online for pickup or delivery."),
             "events": ("Events", "Catering for groups of 20 to 500."),
         }, _R_LINKS)},
        {"domain": "littlefern.example", "expected": "Low",
         "evidence": {"multi_location": ("rejected", "our one and only café"),
                      "hourly_hiring": ("confirmed", "We're hiring a barista"),
                      "long_hours": ("confirmed", "Open seven days a week")},
         "site": _site("https://littlefern.example", {
             "": ("Little Fern Café", "Welcome to our one and only café on Elm Street."),
             "careers": ("Jobs", "We're hiring a barista for weekend shifts."),
             "hours": ("Hours", "Open seven days a week, 7am to 3pm."),
         }, [("/careers", "Jobs"), ("/hours", "Hours")])},
        {"domain": "noodlelane.example", "expected": "Medium",
         "evidence": {"multi_location": ("confirmed", "Four Noodle Lane restaurants"),
                      "hourly_hiring": ("rejected", "We're not hiring right now"),
                      "long_hours": ("confirmed", "Open daily, 11am to 9pm"),
                      "online_ordering": ("confirmed", "Order online for pickup")},
         "site": _site("https://noodlelane.example", {
             "": ("Noodle Lane", "Hand-pulled noodles."),
             "locations": ("Locations", "Four Noodle Lane restaurants in Portland."),
             "careers": ("Careers", "We're not hiring right now. Check back soon."),
             "hours": ("Hours", "Open daily, 11am to 9pm."),
             "order": ("Order", "Order online for pickup."),
         }, _R_LINKS[:4])},
        # Several locations are implied ("our neighborhood kitchens") but never listed or counted.
        {"domain": "copperkettle.example", "expected": "Needs review",
         "evidence": {"multi_location": ("confirmed", "Visit any of our neighborhood kitchens", "indirect"),
                      "hourly_hiring": ("confirmed", "Hiring cooks and servers"),
                      "long_hours": ("confirmed", "open until 1am"),
                      "online_ordering": ("confirmed", "Reserve a table online")},
         "site": _site("https://copperkettle.example", {
             "": ("Copper Kettle", "Comfort food, late. Visit any of our neighborhood kitchens."),
             "careers": ("Careers", "Hiring cooks and servers. Apply in person."),
             "hours": ("Hours", "Kitchens open until 1am Friday and Saturday."),
             "order": ("Reservations", "Reserve a table online."),
         }, [("/careers", "Careers"), ("/hours", "Hours"), ("/order", "Reservations")])},
        {"domain": "saltwater.example", "expected": "High",
         "evidence": {"multi_location": ("confirmed", "three oyster bars"),
                      "hourly_hiring": ("confirmed", "Now hiring servers and shuckers"),
                      "online_ordering": ("rejected", "We do not take reservations"),
                      "private_events": ("confirmed", "Book a private event")},
         "site": _site("https://saltwater.example", {
             "": ("Saltwater", "Saltwater runs three oyster bars on the coast. We do not take reservations."),
             "careers": ("Careers", "Now hiring servers and shuckers."),
             "events": ("Events", "Book a private event for up to 80 guests."),
         }, [("/careers", "Careers"), ("/events", "Private events")])},
    ],
}

# ---------------------------------------------------------------------------
# HOLDOUT 2: Sentrylab (invented: phishing awareness training) -> community credit unions
# ---------------------------------------------------------------------------

CREDIT_UNION_CRITERIA = [
    ("credit_union", "Credit union", "Pages state it is a credit union: member-owned, NCUA-insured", 30),
    ("digital_banking", "Online and mobile banking", "Pages offer online or mobile banking to members", 20),
    ("fraud_warnings", "Fraud or scam warnings", "Pages warn members about fraud, phishing or scams", 20),
    ("size", "Many employees or branches", "Pages state 100 or more employees or five or more branches", 20),
    ("security_roles", "Security or compliance roles", "Careers pages list information security or compliance roles", 10),
]

_CU_LINKS = [("/about", "About us"), ("/digital-banking", "Digital banking"), ("/security", "Security center"),
             ("/branches", "Branches"), ("/careers", "Careers")]

HOLDOUT_CREDIT_UNIONS = {
    "name": "HOLDOUT Sentrylab → community credit unions",
    "seller": "Sentrylab", "offering": "Phishing awareness training", "need": "staff and members targeted by phishing",
    "criteria": CREDIT_UNION_CRITERIA, "icp": _icp("community credit unions", CREDIT_UNION_CRITERIA),
    "required": {"credit_union"},
    "basis": {"credit_union": "fit", "digital_banking": "need", "fraud_warnings": "need", "size": "fit",
              "security_roles": "fit"},
    "prospects": [
        {"domain": "riverbendcu.example", "expected": "High",
         "evidence": {"credit_union": ("confirmed", "a member-owned credit union, federally insured by NCUA"),
                      "digital_banking": ("confirmed", "Bank anywhere with our mobile app"),
                      "fraud_warnings": ("confirmed", "Beware of phishing texts"),
                      "size": ("confirmed", "12 branches"),
                      "security_roles": ("confirmed", "Information Security Analyst")},
         "site": _site("https://riverbendcu.example", {
             "": ("Riverbend Community Credit Union", "Riverbend is a member-owned credit union, federally insured by NCUA."),
             "digital-banking": ("Digital banking", "Bank anywhere with our mobile app."),
             "security": ("Security center", "Beware of phishing texts that ask for your code."),
             "branches": ("Branches", "12 branches across the valley."),
             "careers": ("Careers", "Open roles: Information Security Analyst, Teller."),
         }, _CU_LINKS[1:])},
        {"domain": "harveststate.example", "expected": "Low",
         "evidence": {"credit_union": ("rejected", "Harvest State Bank is a family-owned community bank"),
                      "digital_banking": ("confirmed", "online banking and mobile deposit"),
                      "fraud_warnings": ("confirmed", "Learn how to spot scams"),
                      "size": ("confirmed", "9 branches")},
         "site": _site("https://harveststate.example", {
             "": ("Harvest State Bank", "Harvest State Bank is a family-owned community bank. Member FDIC."),
             "digital-banking": ("Digital banking", "Free online banking and mobile deposit."),
             "security": ("Security", "Learn how to spot scams."),
             "branches": ("Locations", "9 branches in central Kansas."),
         }, _CU_LINKS[1:4])},
        {"domain": "pioneerteachers.example", "expected": "Medium",
         "evidence": {"credit_union": ("confirmed", "Pioneer Teachers Credit Union is federally insured by NCUA"),
                      "digital_banking": ("confirmed", "online and mobile banking"),
                      "size": ("rejected", "our two branches")},
         "site": _site("https://pioneerteachers.example", {
             "": ("Pioneer Teachers Credit Union", "Pioneer Teachers Credit Union is federally insured by NCUA."),
             "digital-banking": ("Digital banking", "Free online and mobile banking for members."),
             "branches": ("Branches", "Visit one of our two branches."),
         }, [("/digital-banking", "Digital banking"), ("/branches", "Branches")])},
        # A cooperative that never says "credit union": an analyst would still call it one.
        {"domain": "lakeshorefed.example", "expected": "High",
         "evidence": {"credit_union": ("confirmed", "a member-owned financial cooperative", "indirect"),
                      "digital_banking": ("confirmed", "mobile banking"),
                      "fraud_warnings": ("confirmed", "Phishing alert"),
                      "size": ("confirmed", "eight branches")},
         "site": _site("https://lakeshorefed.example", {
             "": ("Lakeshore Federal", "Lakeshore Federal is a member-owned financial cooperative."),
             "digital-banking": ("Digital banking", "Deposit checks with mobile banking."),
             "security": ("Security", "Phishing alert: we never ask for your password."),
             "branches": ("Branches", "eight branches around the lake."),
         }, _CU_LINKS[1:4])},
        {"domain": "summitpeakcu.example", "expected": "High",
         "evidence": {"credit_union": ("confirmed", "Summit Peak Credit Union, insured by NCUA"),
                      "digital_banking": ("confirmed", "online banking"),
                      "fraud_warnings": ("confirmed", "never share your PIN", "indirect"),
                      "size": ("confirmed", "230 employees"),
                      "security_roles": ("rejected", "No open positions")},
         "site": _site("https://summitpeakcu.example", {
             "": ("Summit Peak Credit Union", "Summit Peak Credit Union, insured by NCUA, with 230 employees."),
             "digital-banking": ("Digital banking", "Free online banking."),
             "security": ("Protect your account", "Protect your accounts: never share your PIN."),
             "careers": ("Careers", "No open positions at this time."),
         }, [("/digital-banking", "Digital banking"), ("/security", "Protect your account"), ("/careers", "Careers")])},
    ],
}

WEALTH = [WEALTH_PRODUCTION, WEALTH_RULES]
HOLDOUT = [HOLDOUT_RESTAURANTS, HOLDOUT_CREDIT_UNIONS]
