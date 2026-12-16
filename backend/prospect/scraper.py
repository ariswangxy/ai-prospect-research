"""Step 1 - Website scraping.

Given a company URL, fetch up to 4 pages (homepage, about, services, team),
strip them down to readable text, and keep track of where each piece of text
came from so the AI can cite its sources later.
"""

import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from prospect import config
from prospect.safety import UnsafeURLError, check_public_url, normalize_url  # noqa: F401  (re-exported)


@dataclass
class Page:
    url: str
    kind: str  # "homepage", "about", "services" or "team"
    title: str
    text: str


@dataclass
class ScrapeResult:
    input_url: str
    pages: list = field(default_factory=list)
    error: str = None  # set when the site could not be scraped at all
    favicon: str = None

    @property
    def ok(self):
        return bool(self.pages)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def same_site(url_a, url_b):
    """True if both URLs are on the same domain (ignoring a leading 'www.')."""
    host_a = urlparse(url_a).netloc.lower().removeprefix("www.")
    host_b = urlparse(url_b).netloc.lower().removeprefix("www.")
    return host_a == host_b


def clean_text(html):
    """Remove scripts, menus and other noise, then return readable text."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
        tag.decompose()
    lines = (line.strip() for line in soup.get_text(separator="\n").splitlines())
    text = "\n".join(line for line in lines if line)
    return text[: config.MAX_CHARS_PER_PAGE]


def find_favicon(html, base_url):
    """Absolute URL of the site's icon, falling back to /favicon.ico."""
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        if "icon" in rel:
            return urljoin(base_url + "/", link["href"])
    return base_url + "/favicon.ico"


def page_title(html):
    soup = BeautifulSoup(html, "html.parser")
    return soup.title.get_text(strip=True) if soup.title else ""


def link_score(path, link_text, keywords):
    """Score how well a link matches a page type. Lower is better; None = no match.

    Earlier keywords in the list are stronger signals, a match in the URL path
    beats a match in the link text, and shorter paths (e.g. /about rather than
    /blog/about-our-new-office) are preferred.
    """
    for rank, keyword in enumerate(keywords):
        if keyword in path:
            return (rank, 0, len(path))
        if keyword in link_text:
            return (rank, 1, len(path))
    return None


def find_relevant_links(html, base_url):
    """Pick the best internal link for each page type (about, services, team).

    Returns e.g. {"about": "https://acme.com/about-us", "team": "..."}.
    """
    soup = BeautifulSoup(html, "html.parser")
    best = {}  # kind -> (score, url)
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if not url.startswith("http") or not same_site(url, base_url) or url == base_url:
            continue
        path = urlparse(url).path.lower()
        link_text = a.get_text(" ", strip=True).lower().replace(" ", "-")
        for kind, keywords in config.PAGE_KEYWORDS.items():
            score = link_score(path, link_text, keywords)
            if score is not None and (kind not in best or score < best[kind][0]):
                best[kind] = (score, url)

    # Never use the same URL for two page types.
    found, used = {}, set()
    for kind, (_, url) in sorted(best.items(), key=lambda item: item[1][0]):
        if url not in used:
            found[kind] = url
            used.add(url)
    return found


# ---------------------------------------------------------------------------
# Polite fetching: robots.txt + rate limiting
# ---------------------------------------------------------------------------

class PoliteFetcher:
    """Fetches pages from one website while respecting robots.txt and a delay."""

    def __init__(self, base_url, session=None, url_check=check_public_url):
        self.base_url = base_url
        self.url_check = url_check
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = config.USER_AGENT
        self.last_request_time = 0.0
        self.robots = self._load_robots()
        crawl_delay = self.robots.crawl_delay(config.USER_AGENT) if self.robots else None
        self.delay = max(config.DELAY_BETWEEN_REQUESTS, float(crawl_delay or 0))

    def _load_robots(self):
        """Download robots.txt. If it is missing or unreachable, allow everything."""
        parser = RobotFileParser()
        try:
            response = self.session.get(self.base_url + "/robots.txt", timeout=config.REQUEST_TIMEOUT)
            if response.status_code >= 400:
                return None
            parser.parse(response.text.splitlines())
            return parser
        except requests.RequestException:
            return None

    def allowed(self, url):
        return self.robots is None or self.robots.can_fetch(config.USER_AGENT, url)

    def get(self, url):
        """Return the page's HTML, or raise an error explaining why not."""
        self.url_check(url)
        if not self.allowed(url):
            raise PermissionError(f"Blocked by robots.txt: {url}")
        wait = self.delay - (time.time() - self.last_request_time)
        if wait > 0:
            time.sleep(wait)
        self.last_request_time = time.time()
        response = self.session.get(url, timeout=config.REQUEST_TIMEOUT)
        response.raise_for_status()
        if response.url.rstrip("/") != url.rstrip("/"):
            self.url_check(response.url)  # a redirect must also land on a public site
        if "html" not in response.headers.get("Content-Type", "html"):
            raise ValueError(f"Not an HTML page: {url}")
        return response.text, response.url.rstrip("/")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def scrape_company(url, session=None, url_check=check_public_url):
    """Scrape a company's homepage plus up to 3 relevant internal pages."""
    url = normalize_url(url)
    result = ScrapeResult(input_url=url)
    if not url:
        result.error = "No URL provided"
        return result

    # 1. Homepage (if HTTPS fails, try plain HTTP once).
    fetcher = None
    for candidate in (url, url.replace("https://", "http://", 1)):
        try:
            url_check(candidate)
            fetcher = PoliteFetcher(candidate, session=session, url_check=url_check)
            html, final_url = fetcher.get(candidate)
            break
        except (PermissionError, UnsafeURLError) as exc:  # robots.txt or a non-public URL
            result.error = str(exc)
            return result
        except requests.HTTPError as exc:  # e.g. 403 from a bot-protection wall
            result.error = f"Website returned HTTP {exc.response.status_code}"
            fetcher = None
        except Exception as exc:  # DNS failures, timeouts, SSL problems...
            result.error = f"Could not reach website ({type(exc).__name__})"
            fetcher = None
    if fetcher is None:
        return result

    result.error = None
    result.favicon = find_favicon(html, final_url)
    result.pages.append(Page(final_url, "homepage", page_title(html), clean_text(html)))

    # 2. Discover and fetch about / services / team pages.
    links = find_relevant_links(html, final_url)
    for kind, link in list(links.items())[: config.MAX_PAGES - 1]:
        try:
            sub_html, sub_url = fetcher.get(link)
            result.pages.append(Page(sub_url, kind, page_title(sub_html), clean_text(sub_html)))
        except Exception:
            continue  # one broken subpage should not sink the whole company
    return result
