"""The strategist turn before research: tool use, grounding checks and the plan it hands
to discovery. The model is faked; what it decides is its own call, so these tests check
the plumbing and the guarantees the code enforces around it. No network."""

import json
from types import SimpleNamespace

import pytest

from prospect import config

from prospect import strategist
from prospect.contacts import ContactResearcher
from prospect.discovery import Discoverer
from prospect.icp import DEFAULT_ICP
from prospect.research import Researcher, run_view
from prospect.scraper import PoliteFetcher, decode_html, site_links
from prospect.store import Store
from prospect.strategist import Turn, mentioned_domains, next_turn, read_website
from tests.fakes import FakeSession
from tests.test_discovery import SITES, RoutingClient, cand, fetchers

SELLER = {"company": "Augmentus", "website": "augmentus.tech", "offering": "AI robot programming for high-mix "
          "manufacturing", "use_cases": ["welding", "spraying"], "sources": ["https://augmentus.tech"]}
SEGMENT = {"name": "aerospace coating shops", "why": "thermal spray on complex parts",
           "decision_makers": ["Head of automation"], "buying_signals": ["new coating lines"]}


def search(**fields):
    base = {"customer_type": "aerospace coating shops", "location": None, "product": "robot programming",
            "contacts_request": None, "target_roles": [], "requested_count": None,
            "exclude": "robotics software vendors",
            "request": "Find aerospace coating shops for AI robot programming", "search_query": "aerospace thermal spray"}
    return {**base, **fields}


def final(action, message="ok", seller=None, segments=(), search_=None):
    return Turn.model_validate({"action": action, "message": message, "seller": seller,
                                "segments": list(segments), "search": search_})


class Model:
    """Fake OpenAI client. `script` is a list of steps: a list of tool calls
    [(name, args)] or a final Turn."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = []
        self.responses = SimpleNamespace(parse=self.parse)

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100)
        if isinstance(step, Turn):
            return SimpleNamespace(output=[], output_parsed=step, usage=usage)
        output = [SimpleNamespace(type="function_call", name=name, call_id=f"c{i}", arguments=json.dumps(args))
                  for i, (name, args) in enumerate(step)]
        return SimpleNamespace(output=output, output_parsed=None, usage=usage)


def tool_outputs(call):
    return [json.loads(i["output"]) for i in call["input"] if isinstance(i, dict) and i.get("type") == "function_call_output"]


def test_reads_the_sellers_site_then_recommends():
    reads = []
    model = Model([("read_website", {"url": "augmentus.tech"})],
                  final("recommend", "Augmentus programs robots. - Aerospace coating shops ...", SELLER, [SEGMENT]))
    turn, usage = next_turn("for company Augmentus.tech", client=model,
                            read=lambda url: reads.append(url) or {"domain": "augmentus.tech", "pages": []})
    assert reads == ["augmentus.tech"] and turn["action"] == "recommend" and turn["plan"] is None
    assert turn["seller"] == SELLER and turn["segments"] == [SEGMENT]
    assert usage["calls"] == 2 and usage["cost_usd"] > 0  # every model call is counted
    assert tool_outputs(model.calls[1]) == [{"domain": "augmentus.tech", "pages": []}]


def test_never_reads_a_site_the_user_didnt_name():
    """The model can't pick a seller for the user: unnamed sites are refused."""
    reads = []
    model = Model([("read_website", {"url": "zoho.com"})], final("ask", "What do you sell?"))
    turn, _ = next_turn("I'm not sure", history=[{"role": "user", "text": "I need some prospects"},
                                                 {"role": "assistant", "text": "What do you sell?"}],
                        client=model, read=lambda url: reads.append(url) or {})
    assert reads == [] and "Only websites the user wrote" in tool_outputs(model.calls[1])[0]["error"]


def test_pages_of_a_named_site_and_the_known_sellers_site_can_be_read():
    reads = []
    model = Model([("read_website", {"url": "https://www.augmentus.tech/applications/spraying"})], final("recommend"))
    next_turn("you tell me", brief={"seller": SELLER}, client=model, read=lambda url: reads.append(url) or {})
    assert reads == ["https://www.augmentus.tech/applications/spraying"]


def test_the_conversation_and_the_brief_reach_the_model():
    model = Model(final("recommend"))
    history = [{"role": "user", "text": "for a.tech"}, {"role": "assistant", "text": "Who decides?"}]
    next_turn("you tell me", history=history, brief={"seller": SELLER, "segments": [SEGMENT]}, client=model)
    call = model.calls[0]
    assert [m["content"] for m in call["input"]] == ["for a.tech", "Who decides?", "you tell me"]
    assert "aerospace coating shops" in call["instructions"] and "already know" in call["instructions"]


def test_the_seller_carries_over_when_a_turn_learns_nothing_new():
    turn, _ = next_turn("you tell me", brief={"seller": SELLER}, client=Model(final("recommend", seller=None)))
    assert turn["seller"] == SELLER


def test_a_search_excludes_the_sellers_own_site_and_skips_unasked_contacts():
    model = Model(final("search", "Looking for aerospace coating shops.", SELLER,
                        search_=search(target_roles=["Head of automation"])))
    turn, _ = next_turn("yes", brief={"seller": SELLER}, client=model)
    plan = turn["plan"]
    assert plan["segment"] == "aerospace coating shops" and plan["count"] == config.MAX_DISCOVERED_COMPANIES
    assert plan["exclude_domains"] == ["augmentus.tech"]
    assert plan["wants_contacts"] is False and plan["target_roles"] == []  # the user never asked for people


def test_look_alikes_are_kept_out_of_the_web_search(tmp_path, monkeypatch):
    """Competitors look like buyers to a search ('companies with robotic welding'): the plan
    says who to leave out, and the search is told."""
    turn, _ = next_turn("yes", brief={"seller": SELLER}, client=Model(final("search", search_=search())))
    assert turn["plan"]["exclude"] == "robotics software vendors"
    client = RoutingClient([])
    from prospect.discovery import search_companies
    search_companies(turn["plan"], DEFAULT_ICP.criteria, client)
    assert "Don't include: robotics software vendors" in client.calls[0]["input"]


def test_contacts_only_when_the_user_really_asked():
    asked = Model(final("search", search_=search(contacts_request="and their office managers",
                                                  target_roles=["Office manager"])))
    turn, _ = next_turn("Find 3 dental clinics in Austin and their office managers", client=asked)
    assert turn["plan"]["wants_contacts"] is True and turn["plan"]["target_roles"] == ["Office manager"]
    invented = Model(final("search", search_=search(contacts_request="find decision makers",
                                                     target_roles=["CEO"])))
    turn, _ = next_turn("Find 3 dental clinics in Austin", client=invented)
    assert turn["plan"]["wants_contacts"] is False


def test_a_search_with_nothing_to_search_for_becomes_a_reply():
    turn, _ = next_turn("go", client=Model(final("search", "Who should I look for?", search_=None)))
    assert turn["action"] == "ask" and turn["plan"] is None and turn["message"] == "Who should I look for?"


def test_the_last_step_offers_no_tools_so_the_turn_always_ends():
    loops = [[("read_website", {"url": "augmentus.tech"})]] * (strategist.MAX_STEPS - 1)
    model = Model(*loops, final("recommend"))
    next_turn("for augmentus.tech", client=model, read=lambda url: {})
    assert model.calls[-1]["tools"] == [] and all(c["tools"] for c in model.calls[:-1])


def test_mentioned_domains():
    assert mentioned_domains(["for company Augmentus.tech", "see https://www.acme.co.uk/about, thanks",
                              "no site here. Really."]) == {"augmentus.tech", "acme.co.uk"}


# --- reading websites --------------------------------------------------------------

PAGES = {
    "https://augmentus.tech": "<title>Augmentus</title><a href='/about'>About</a><a href='/applications/spraying'>"
                              "Spraying</a><a href='/legal/privacy-policy'>Privacy</a><p>AI programs the robot.</p>",
    "https://augmentus.tech/about": "<title>About</title><p>Founded in Singapore.</p>",
    "https://augmentus.tech/applications/spraying": "<title>Spraying</title><p>Thermal spray for aerospace parts.</p>",
}


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    session = FakeSession(PAGES)
    scrape = lambda url: __import__("prospect.scraper", fromlist=["x"]).scrape_company(  # noqa: E731
        url, session=session, url_check=lambda u: None)
    fetcher = lambda base: PoliteFetcher(base, session=session, url_check=lambda u: None)  # noqa: E731
    return scrape, fetcher


def test_a_domain_gives_main_pages_and_a_list_of_other_pages(site, tmp_path):
    scrape, fetcher = site
    store = Store(tmp_path / "r.db")
    r = read_website("augmentus.tech", store, scrape=scrape, fetcher_factory=fetcher)
    assert [p["title"] for p in r["pages"]] == ["Augmentus", "About"]
    assert r["other_pages"] == ["https://augmentus.tech/applications/spraying"] and r["next"]  # no legal pages
    # Cached: the second read doesn't fetch.
    assert read_website("augmentus.tech", store, scrape=lambda u: pytest.fail("fetched again"))["pages"] == r["pages"]


def test_a_page_url_gives_that_page(site, tmp_path):
    _, fetcher = site
    store = Store(tmp_path / "r.db")
    r = read_website("https://augmentus.tech/applications/spraying", store, fetcher_factory=fetcher)
    assert r["title"] == "Spraying" and "Thermal spray" in r["text"]
    again = read_website("augmentus.tech/applications/spraying", store, fetcher_factory=lambda b: pytest.fail("fetched"))
    assert again["text"] == r["text"]


def test_unreadable_sites_say_why():
    failed = SimpleNamespace(ok=False, error="Blocked by robots.txt")
    assert read_website("example.com", scrape=lambda u: failed) == {"domain": "example.com", "error": "Blocked by robots.txt"}
    assert read_website("not a site")["error"]


def test_pages_without_a_charset_are_read_as_utf8():
    body = "Augmentus — Physical AI".encode()
    response = SimpleNamespace(content=body, text=body.decode("latin-1"), apparent_encoding="utf-8")
    assert decode_html(response, "text/html") == "Augmentus — Physical AI"
    assert decode_html(response, "text/html; charset=iso-8859-1") == response.text  # a declared charset wins


def test_site_links_skip_legal_and_files():
    html = ("<a href='/a'>A</a><a href='/a#x'>A again</a><a href='/terms'>T</a><a href='/x.pdf'>F</a>"
            "<a href='https://other.com/b'>B</a><a href='/legal/cookie-policy'>C</a>")
    assert site_links(html, "https://s.com") == ["https://s.com/a"]


# --- the plan in discovery -------------------------------------------------------------

def homepage_verdict(client, kind, excluded):
    """Make the fake client answer the homepage look-alike check (one call for all of them)."""
    from prospect.discovery import _KindItem, _Kinds
    plain = client.parse

    def parse(**kwargs):
        if kwargs["text_format"] is _Kinds:
            client.calls.append(kwargs)
            n = kwargs["input"].count("\n[")
            return SimpleNamespace(output=[], usage=SimpleNamespace(input_tokens=900, output_tokens=20),
                                   output_parsed=_Kinds(items=[_KindItem(index=i, kind=kind, excluded=excluded)
                                                               for i in range(n)]))
        return plain(**kwargs)

    client.responses = SimpleNamespace(parse=parse)
    return client


def test_the_searchs_look_alike_flag_is_a_hint_the_homepage_decides(tmp_path, monkeypatch):
    """The search labels candidates from snippets; a buyer it took for a competitor is kept when
    its homepage shows otherwise (checked last, like any other candidate)."""
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    store = Store(tmp_path / "x.db")
    client = homepage_verdict(RoutingClient([cand("Acme Wealth", "https://acme.com", excluded=True)]),
                              "advisory firm", False)
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: client,
                      fetcher_factory=fetchers(), url_check=lambda u: None)
    plan = {"product": "x", "segment": "advisory firms", "location": None, "search_query": "q", "target_roles": [],
            "wants_contacts": False, "count": 2, "exclude": "robotics software vendors"}
    run_id = disc.start("x", DEFAULT_ICP, disc.save_plan(plan, {}), background=False)
    view = run_view(store.get_run(run_id), store)
    assert [c["domain"] for c in view["companies"]] == ["acme.com"]
    entry = view["discovery"]["candidates"][0]
    assert entry["result"] == "Verified" and entry["search_hint"] == "The search took it for: robotics software vendor"


def test_look_alikes_the_search_missed_are_caught_on_their_homepage(tmp_path, monkeypatch):
    """The search's own label comes from snippets; the homepage decides."""
    from prospect.discovery import _Kinds
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    store = Store(tmp_path / "y.db")
    client = homepage_verdict(RoutingClient([cand("Acme Wealth", "https://acme.com")]), "advisory software vendor", True)
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: client,
                      fetcher_factory=fetchers(), url_check=lambda u: None)
    plan = {"product": "x", "segment": "advisory firms", "location": None, "search_query": "q", "target_roles": [],
            "wants_contacts": False, "count": 2, "exclude": "advisory software vendors"}
    run_id = disc.start("x", DEFAULT_ICP, disc.save_plan(plan, {}), background=False)
    view = run_view(store.get_run(run_id), store)
    assert view["companies"] == []
    assert view["discovery"]["candidates"][0]["result"] == "Excluded: advisory software vendor"
    check = next(c for c in client.calls if c["text_format"] is _Kinds)
    assert "Kinds to exclude: advisory software vendors" in check["input"] and "Acme Wealth" in check["input"]
    assert view["costs"]["parts"]["Web search"]["calls"] >= 2  # the homepage check is counted


def test_without_anything_to_exclude_there_is_no_extra_check(tmp_path, monkeypatch):
    from prospect.discovery import _Kinds
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    store = Store(tmp_path / "z.db")
    client = RoutingClient([cand("Acme Wealth", "https://acme.com")])
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: client,
                      fetcher_factory=fetchers(), url_check=lambda u: None)
    plan = {"product": "x", "segment": "advisory firms", "location": None, "search_query": "q", "target_roles": [],
            "wants_contacts": False, "count": 2}
    disc.start("x", DEFAULT_ICP, disc.save_plan(plan, {}), background=False)
    assert not any(c["text_format"] is _Kinds for c in client.calls)


def test_discovery_never_returns_the_sellers_own_company(tmp_path, monkeypatch):
    monkeypatch.setattr("prospect.config.DELAY_BETWEEN_REQUESTS", 0)
    store = Store(tmp_path / "d.db")
    client = RoutingClient([cand("Acme Wealth", "https://acme.com")])
    disc = Discoverer(store, Researcher(store), ContactResearcher(store), client_factory=lambda: client,
                      fetcher_factory=fetchers(), url_check=lambda u: None)
    plan = {"product": "x", "segment": "advisory firms", "location": None, "search_query": "q", "target_roles": [],
            "wants_contacts": False, "count": 2, "exclude_domains": ["acme.com"]}
    run_id = disc.start("x", DEFAULT_ICP, disc.save_plan(plan, {}), background=False)
    view = run_view(store.get_run(run_id), store)
    assert view["companies"] == [] and view["discovery"]["candidates"][0]["result"] == "This is your own company"
    assert SITES  # the same fake sites as the discovery tests
