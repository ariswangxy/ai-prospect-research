"""Step 1 - Website scraping.

Given a company URL, fetch up to 4 pages (homepage, about, services, team),
strip them down to readable text, and keep track of where each piece of text
came from so the AI can cite its sources later.
"""

import re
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
    links: list = field(default_factory=list)  # other pages on the site (for reading on demand)
    hosts: list = field(default_factory=list)  # other websites its pages link to
    link_texts: list = field(default_factory=list)  # [url, link text]: the homepage's links, for choosing pages
    page_hosts: list = field(default_factory=list)  # the websites each page links to, page by page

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


_BORING = re.compile(r"/(legal|privacy|cookie|terms|login|log-in|sign-?in|sign-?up|cart|checkout|account|wp-|tag/|"
                     r"author/|feed)|\.(pdf|jpe?g|png|gif|svg|zip)$")


def site_links(html, base_url, limit=40):
    """Other pages on the same site, in page order, without legal, login and file links."""
    soup = BeautifulSoup(html, "html.parser")
    seen, links = set(), []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if (url.startswith("http") and same_site(url, base_url) and url != base_url.rstrip("/")
                and url not in seen and not _BORING.search(urlparse(url).path.lower())):
            seen.add(url)
            links.append(url)
    return links[:limit]


# Subdomains of the site's owner where products are documented: their pages can be read too.
EVIDENCE_SUBDOMAINS = ("docs", "developers", "developer", "dev", "api", "platform", "help")


def page_links(html, base_url, limit=80):
    """[url, link text] for the homepage's links worth reading: same site, or the owner's docs or
    developer subdomain (docs.acme.com for acme.com); no legal, login or file links."""
    from prospect.website import same_owner  # website imports this module

    soup = BeautifulSoup(html, "html.parser")
    base_host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    seen, links = {base_url.rstrip("/")}, []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"]).split("#")[0].split("?")[0].rstrip("/")
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        own = same_site(url, base_url) or (host.split(".")[0] in EVIDENCE_SUBDOMAINS and same_owner(host, base_host))
        if (url.startswith("http") and own and url not in seen
                and not _BORING.search(urlparse(url).path.lower())):
            seen.add(url)
            links.append([url, " ".join(a.get_text(" ", strip=True).split())[:80]])
    return links[:limit]


def linked_hosts(html, base_url, limit=40):
    """The other websites a page links to (host names), in page order."""
    soup = BeautifulSoup(html, "html.parser")
    hosts = []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"])
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if url.startswith("http") and host and not same_site(url, base_url) and host not in hosts:
            hosts.append(host)
    return hosts[:limit]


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

def decode_html(response, content_type=""):
    """The page's text. Without a charset in the header, requests assumes Latin-1, which
    garbles UTF-8 pages ("â" for "—"); most such pages are UTF-8, so try that first."""
    if "charset" in content_type.lower() or not isinstance(getattr(response, "content", None), bytes):
        return response.text
    try:
        return response.content.decode("utf-8")
    except UnicodeDecodeError:
        return response.content.decode(response.apparent_encoding or "latin-1", errors="replace")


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
        content_type = response.headers.get("Content-Type", "html")
        if "html" not in content_type:
            raise ValueError(f"Not an HTML page: {url}")
        return decode_html(response, content_type), response.url.rstrip("/")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def scrape_company(url, session=None, url_check=check_public_url, pick=None):
    """Scrape a company's homepage plus up to 3 relevant internal pages.

    pick([url, link text] list) -> [(kind, url)] chooses those pages (evidence.pick_pages chooses
    them for a segment's criteria); without it, the about, services and team pages."""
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
    result.links = site_links(html, final_url)
    result.hosts = linked_hosts(html, final_url)
    result.link_texts = page_links(html, final_url)
    result.page_hosts = [list(result.hosts)]

    # 2. Fetch the chosen pages: by default about / services / team.
    chosen = (pick(result.link_texts) if pick else list(find_relevant_links(html, final_url).items()))
    fetchers = {_origin(final_url): fetcher}
    for kind, link in chosen:
        if len(result.pages) >= config.MAX_PAGES:
            break  # the pick may list spares, for pages that fail or repeat one already read
        try:
            origin = _origin(link)
            if origin not in fetchers:  # the owner's docs subdomain: its own robots.txt and delay
                fetchers[origin] = PoliteFetcher(origin, session=session, url_check=url_check)
            sub_html, sub_url = fetchers[origin].get(link)
            text = clean_text(sub_html)
            if not text.strip() or sub_url.rstrip("/") in {p.url.rstrip("/") for p in result.pages}:
                continue  # empty, or two links redirecting to one page
            result.pages.append(Page(sub_url, kind, page_title(sub_html), text))
            hosts = linked_hosts(sub_html, sub_url)
            result.page_hosts.append(hosts)
            result.hosts += [h for h in hosts if h not in result.hosts]
        except Exception:
            continue  # one broken subpage should not sink the whole company
    return result


def _origin(url):
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"
