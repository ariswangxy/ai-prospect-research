"""Step 1 - Website scraping.

Given a company URL, fetch up to 4 pages (homepage, about, services, team),
strip them down to readable text, and keep track of where each piece of text
came from so the AI can cite its sources later.
"""

import re
import threading
import time
import weakref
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
    mentions: list = field(default_factory=list)  # organisations its logos, testimonials and story links name
    # URLs of its scripts, frames, forms, links, outbound anchors and the URLs inside inline scripts
    # (page_assets), for technology observed on site (prospect/technology.py). None: not kept (a
    # page read before assets were), so its technology wasn't checked.
    assets: list = None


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


def _text(soup):
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"]):
        tag.decompose()
    lines = (line.strip() for line in soup.get_text(separator="\n").splitlines())
    return "\n".join(line for line in lines if line)


def clean_text(html):
    """Remove scripts, menus and other noise, then return readable text."""
    return _text(BeautifulSoup(html, "html.parser"))[: config.MAX_CHARS_PER_PAGE]


def read_html(html, url):
    """(readable text, mentions): clean_text, plus the organisations the page's logos, testimonials
    and story links name (prospect/customers.py), which the text alone loses. One parse."""
    from prospect.customers import page_mentions
    soup = BeautifulSoup(html, "html.parser")
    return page_mentions(soup, url, _text)


MAX_ASSETS = 150
_INLINE_URL = re.compile(r"(?:https?:)?//[a-z0-9][a-z0-9.-]*\.[a-z]{2,}(?:/[^\s'\"<>)]*)?", re.I)


def page_assets(html, base_url):
    """The URLs a page loads or links out to: script, iframe, embed and img sources, form actions,
    link hrefs, anchors to other sites, and URLs written inside inline scripts. In page order,
    without repeats, at most MAX_ASSETS. Only for matching tool signatures; never shown as text."""
    soup = BeautifulSoup(html, "html.parser")
    found = []

    def add(url):
        url = (url or "").strip()
        if url and not url.startswith(("data:", "javascript:", "mailto:", "tel:", "#")):
            url = urljoin(base_url + "/", url) if not url.startswith("//") else "https:" + url
            if url not in found:
                found.append(url)

    for tag, attr in (("script", "src"), ("iframe", "src"), ("embed", "src"), ("img", "src"),
                      ("form", "action"), ("link", "href")):
        for el in soup.find_all(tag, **{attr: True}):
            add(el[attr])
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"])
        if url.startswith("http") and not same_site(url, base_url):
            add(url)
    for script in soup.find_all("script", src=False):
        for match in _INLINE_URL.findall(script.string or "")[:40]:
            add(match)
    return found[:MAX_ASSETS]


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


class _Host:
    """What every fetcher of one site shares: its robots.txt (read once per ROBOTS_CACHE_SECONDS)
    and the time of its last request, so the site's delay holds across fetchers (verifying a
    candidate, then researching it) and threads."""

    def __init__(self):
        self.robots, self.robots_at, self.last = None, None, 0.0
        self.loading, self.pacing = threading.Lock(), threading.Lock()


_HOSTS = {}  # origin -> _Host, for fetchers on their own requests session (every live fetch)
_HOSTS_BY_SESSION = weakref.WeakKeyDictionary()  # a given session (tests' fakes) -> its own origins
_HOSTS_LOCK = threading.Lock()


def _host(session, base_url):
    key = base_url.rstrip("/")
    with _HOSTS_LOCK:
        table = _HOSTS if session is None else _HOSTS_BY_SESSION.setdefault(session, {})
        return table.setdefault(key, _Host())


def forget_hosts():
    """Drop every site's remembered robots.txt and last request (tests)."""
    with _HOSTS_LOCK:
        _HOSTS.clear()


class PoliteFetcher:
    """Fetches pages from one website while respecting robots.txt and a delay. Fetchers of the
    same site share its robots.txt and its pacing (_Host)."""

    def __init__(self, base_url, session=None, url_check=check_public_url):
        self.base_url = base_url
        self.url_check = url_check
        self.host = _host(session, base_url)
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = config.USER_AGENT
        with self.host.loading:  # one robots.txt request per site, however many fetchers start at once
            if self.host.robots_at is None or time.monotonic() - self.host.robots_at > config.ROBOTS_CACHE_SECONDS:
                self.host.robots, self.host.robots_at = self._load_robots(), time.monotonic()
        self.robots = self.host.robots
        crawl_delay = self.robots.crawl_delay(config.USER_AGENT) if self.robots else None
        self.delay = max(config.DELAY_BETWEEN_REQUESTS, float(crawl_delay or 0))

    @property
    def last_request_time(self):
        return self.host.last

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

    def get(self, url, kinds=("html",)):
        """Return the page's HTML (or, with kinds=("xml",), a sitemap's XML) and its final URL, or
        raise an error explaining why not."""
        self.url_check(url)
        if not self.allowed(url):
            raise PermissionError(f"Blocked by robots.txt: {url}")
        with self.host.pacing:  # one request at a time per site, the delay apart, across fetchers
            wait = self.delay - (time.time() - self.host.last)
            if wait > 0:
                time.sleep(wait)
            self.host.last = time.time()
        response = self.session.get(url, timeout=config.REQUEST_TIMEOUT)
        response.raise_for_status()
        if response.url.rstrip("/") != url.rstrip("/"):
            self.url_check(response.url)  # a redirect must also land on a public site
        content_type = response.headers.get("Content-Type", "html")
        if not any(kind in content_type for kind in kinds):
            raise ValueError(f"Not an {'HTML page' if kinds == ('html',) else ' or '.join(kinds).upper() + ' file'}: {url}")
        return decode_html(response, content_type), response.url.rstrip("/")


    def post_json(self, url, body):
        """A JSON POST to a public job-search API (one board's listing), under the same rules as get():
        public host, robots.txt, one request at a time and the delay apart. Returns the response text."""
        self.url_check(url)
        if not self.allowed(url):
            raise PermissionError(f"Blocked by robots.txt: {url}")
        with self.host.pacing:
            wait = self.delay - (time.time() - self.host.last)
            if wait > 0:
                time.sleep(wait)
            self.host.last = time.time()
        response = self.session.post(url, json=body, timeout=config.REQUEST_TIMEOUT, allow_redirects=False,
                                     headers={"Accept": "application/json"})
        response.raise_for_status()
        if "json" not in response.headers.get("Content-Type", ""):
            raise ValueError(f"Not JSON: {url}")
        return response.text


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def scrape_company(url, session=None, url_check=check_public_url, pick=None, home=None):
    """Scrape a company's homepage plus up to 3 relevant internal pages.

    pick([url, link text] list) -> [(kind, url)] chooses those pages (evidence.pick_pages chooses
    them for a segment's criteria); without it, the about, services and team pages.
    home: the homepage as verification just read it (discovery.verify_candidate's record), so it
    isn't fetched again; only with pick. Its site's robots.txt and pacing are shared (_Host)."""
    url = normalize_url(url)
    result = ScrapeResult(input_url=url)
    if not url:
        result.error = "No URL provided"
        return result
    if home and pick and home.get("pages"):
        page = home["pages"][0]
        final_url = page["url"]
        try:
            url_check(final_url)
            fetcher = PoliteFetcher(_origin(final_url), session=session, url_check=url_check)
        except (PermissionError, UnsafeURLError) as exc:
            result.error = str(exc)
            return result
        result.favicon = home.get("favicon")
        result.pages.append(Page(final_url, "homepage", page.get("title") or "", page.get("text") or "",
                                 assets=page.get("assets")))
        result.links, result.hosts = list(home.get("links") or []), list(home.get("hosts") or [])
        result.link_texts = [list(x) for x in home.get("link_texts") or []]
        result.page_hosts = [list(result.hosts)]
        return _fetch_chosen(result, pick(result.link_texts), final_url, fetcher, session, url_check)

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
    text, mentions = read_html(html, final_url)
    result.pages.append(Page(final_url, "homepage", page_title(html), text, mentions,
                             assets=page_assets(html, final_url)))
    result.links = site_links(html, final_url)
    result.hosts = linked_hosts(html, final_url)
    result.link_texts = page_links(html, final_url)
    result.page_hosts = [list(result.hosts)]

    # 2. Fetch the chosen pages: by default about / services / team.
    chosen = (pick(result.link_texts) if pick else list(find_relevant_links(html, final_url).items()))
    return _fetch_chosen(result, chosen, final_url, fetcher, session, url_check)


def _fetch_chosen(result, chosen, final_url, fetcher, session, url_check):
    """Add the chosen pages [(kind, url)] to result, up to MAX_PAGES in all."""
    fetchers = {_origin(final_url): fetcher}
    for kind, link in chosen:
        if len(result.pages) >= config.MAX_PAGES:
            break  # the pick may list spares, for pages that fail or repeat one already read
        try:
            origin = _origin(link)
            if origin not in fetchers:  # the owner's docs subdomain: its own robots.txt and delay
                fetchers[origin] = PoliteFetcher(origin, session=session, url_check=url_check)
            sub_html, sub_url = fetchers[origin].get(link)
            text, mentions = read_html(sub_html, sub_url)
            if not text.strip() or sub_url.rstrip("/") in {p.url.rstrip("/") for p in result.pages}:
                continue  # empty, or two links redirecting to one page
            result.pages.append(Page(sub_url, kind, page_title(sub_html), text, mentions,
                                     assets=page_assets(sub_html, sub_url)))
            hosts = linked_hosts(sub_html, sub_url)
            result.page_hosts.append(hosts)
            result.hosts += [h for h in hosts if h not in result.hosts]
        except Exception:
            continue  # one broken subpage should not sink the whole company
    return result


def _origin(url):
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"
