import pytest

from prospect import config, scraper
from tests.fakes import FakeSession

HOME = """
<html><head><title>Acme Wealth</title><script>var x = 1;</script></head>
<body>
  <nav><a href="/about-us">About Us</a> <a href="/services">Services</a>
       <a href="/our-team">Meet the Team</a> <a href="/blog">Blog</a>
       <a href="https://twitter.com/acme">Twitter</a></nav>
  <h1>Planning for families</h1>
  <p>We help families plan for retirement.</p>
  <footer>Copyright 2026</footer>
</body></html>
"""


def ALLOW(url):
    return url


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(config, "DELAY_BETWEEN_REQUESTS", 0)


def test_normalize_url():
    assert scraper.normalize_url(" acme.com/ ") == "https://acme.com"
    assert scraper.normalize_url("http://acme.com") == "http://acme.com"
    assert scraper.normalize_url("") == ""


def test_clean_text_removes_scripts_nav_and_footer():
    text = scraper.clean_text(HOME)
    assert "We help families plan for retirement." in text
    assert "var x" not in text
    assert "Copyright" not in text
    assert "Meet the Team" not in text  # nav is removed


def test_find_relevant_links_picks_internal_pages_only():
    links = scraper.find_relevant_links(HOME, "https://acme.com")
    assert links == {
        "about": "https://acme.com/about-us",
        "services": "https://acme.com/services",
        "team": "https://acme.com/our-team",
    }


def test_find_relevant_links_prefers_strong_keywords():
    html = '<a href="/trust-company">Trust Company</a><a href="/about">About</a>'
    assert scraper.find_relevant_links(html, "https://acme.com")["about"] == "https://acme.com/about"


def test_scrape_company_fetches_up_to_four_pages_with_sources():
    session = FakeSession({
        "https://acme.com": HOME,
        "https://acme.com/about-us": "<p>Founded in 1999.</p>",
        "https://acme.com/services": "<p>Estate planning and tax planning.</p>",
        "https://acme.com/our-team": "<p>Jane Doe, CFP</p>",
    })
    result = scraper.scrape_company("acme.com", session=session, url_check=ALLOW)
    assert result.ok and result.error is None
    assert [p.kind for p in result.pages] == ["homepage", "about", "services", "team"]
    assert result.pages[2].url == "https://acme.com/services"
    assert "Estate planning" in result.pages[2].text
    assert "https://acme.com/blog" not in session.requested


def test_scrape_company_respects_robots_txt():
    session = FakeSession(
        {"https://acme.com": HOME, "https://acme.com/about-us": "<p>About</p>"},
        robots_txt="User-agent: *\nDisallow: /about-us",
    )
    result = scraper.scrape_company("acme.com", session=session, url_check=ALLOW)
    assert "https://acme.com/about-us" not in session.requested
    assert "about" not in [p.kind for p in result.pages]


def test_scrape_company_blocked_homepage():
    session = FakeSession({"https://acme.com": HOME}, robots_txt="User-agent: *\nDisallow: /")
    result = scraper.scrape_company("acme.com", session=session, url_check=ALLOW)
    assert not result.ok
    assert "robots.txt" in result.error


def test_scrape_company_unreachable_site_returns_error_not_exception():
    result = scraper.scrape_company("acme.com", session=FakeSession({}), url_check=ALLOW)
    assert not result.ok
    assert result.error == "Website returned HTTP 404"


def test_find_favicon():
    html = '<link rel="shortcut icon" href="/static/fav.png">'
    assert scraper.find_favicon(html, "https://acme.com") == "https://acme.com/static/fav.png"
    assert scraper.find_favicon("<p></p>", "https://acme.com") == "https://acme.com/favicon.ico"


def test_scrape_company_rejects_unsafe_url():
    from prospect.safety import UnsafeURLError

    def block(url):
        raise UnsafeURLError("Domain does not point to a public website")
    result = scraper.scrape_company("localhost.test", session=FakeSession({}), url_check=block)
    assert not result.ok and "public website" in result.error
