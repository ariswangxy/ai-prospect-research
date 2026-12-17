"""Reading a website for the agent, and telling whose website it is.

read_website() goes through the polite scraper (robots.txt, public addresses only,
crawl delay) and the scrape cache. A bare domain gives the main pages plus a list of
the site's other pages, so the agent can choose what to read next; a page URL gives
that one page. Its other pages are listed product, pricing, docs and customer pages first,
since those say what an organisation sells and to whom.

A site with almost no readable text (built with JavaScript, or just a logo) is often the
corporate front of an organisation whose products are described elsewhere: on a platform,
developer or docs subdomain, or under the same name with another ending (.ai, .com...).
read_website tries those same-name sites before giving up, and lists the other ones that
exist; only when none is readable does it point the agent to web search.

The rest are small, generic checks used by the policy: which websites and company
names the user wrote, and whether a domain belongs to a company they named.
"""

import re
import socket
from urllib.parse import urlparse

from prospect.safety import domain_of, normalize_url
from prospect.scraper import PoliteFetcher, clean_text, page_title, scrape_company

PAGE_CHARS = 3000      # text per page handed to the model
PAGES_PER_SITE = 4
LINKS_SHOWN = 30
THIN_TEXT = 400        # less readable text than this: the site needs a browser
RELATED_TRIES = 3      # same-name sites read, at most, when a site is thin

# Subdomains and endings where organisations commonly describe their products when the
# main site is a JavaScript shell. Generic: nothing here is about one company or industry.
RELATED_PREFIXES = ("platform", "developers", "developer", "docs", "open", "app")
RELATED_ENDINGS = ("ai", "com", "io", "co")
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}  # acme.co.uk, acme.com.cn

# Pages that say what an organisation sells, how, and to whom: listed first in other_pages.
_PRODUCT_WORDS = re.compile(
    r"product|pricing|price|plan|model|solution|service|platform|feature|api|docs|documentation|guide"
    r"|use-?case|customer|case-?stud|partner|industr|enterprise|about|company|application|integration", re.I)
_LOW_WORDS = re.compile(r"blog/|news/|press/|careers?|jobs|legal|privacy|terms|cookie|login|signin|sign-in"
                        r"|signup|sign-up|register|account|console|status|ticket", re.I)


def read_website(url, store=None, scrape=scrape_company, fetcher_factory=PoliteFetcher, resolve=None):
    """The tool output for one website or page. Never raises: errors come back as
    {"error": ...} so the agent can explain or try something else."""
    url = normalize_url(url or "")
    domain = domain_of(url)
    if not domain:
        return {"error": "Not a website address"}
    path = url.split(domain, 1)[1].strip("/") if domain in url else ""
    if path:
        return _read_page(url, domain, path, store, fetcher_factory)
    resolve = resolve or _dns
    cached = _site(domain, store, scrape)
    if "error" in cached:
        return {"domain": domain, "error": cached["error"]}
    out = _site_view(domain, cached)
    if not _thin(out):
        return out
    tried, found = [], [h for h in related_hosts(domain) if _resolves(h, resolve)]
    for host in found[:RELATED_TRIES]:
        tried.append(host)
        other = _site(host, store, scrape)
        if "error" in other:
            continue
        view = _site_view(host, other)
        if not _thin(view):
            rest = [h for h in found if h not in tried and not _same_site(h, view["pages"])]
            return {**view, "note": f"{domain} has almost no readable text (probably built with JavaScript), "
                                    f"so this is {host}, a site with the same name.",
                    **({"related_sites": rest} if rest else {})}
    return {"domain": domain, "pages": out["pages"],
            "note": "Almost no readable text: the site is probably built with JavaScript"
                    + (f", and its same-name sites ({', '.join(tried)}) weren't readable either" if tried else "")
                    + ". Use web_search to learn what this organisation offers."}


def _site(domain, store, scrape):
    """The cached scrape of a site's main pages and links, reading it if needed."""
    cached = store.get_scrape(domain) if store else None
    if cached is None or "links" not in cached:  # research caches pages only; read again for the links
        try:
            result = scrape(f"https://{domain}")
        except Exception as exc:
            return {"error": str(exc) or type(exc).__name__}
        if not result.ok:
            return {"error": result.error or "Couldn't read the site"}
        cached = {"favicon": result.favicon, "links": result.links,
                  "pages": [{"url": p.url, "kind": p.kind, "title": p.title, "text": p.text} for p in result.pages]}
        if store:
            store.put_scrape(domain, cached)
            final = domain_of(cached["pages"][0]["url"]) if cached["pages"] else domain
            if final and final != domain and store.get_scrape(final) is None:
                store.put_scrape(final, cached)  # redirected (acme.ai -> platform.acme.ai): quotes check either way
    return cached


def _site_view(domain, cached):
    pages = [{"url": p["url"], "title": p["title"], "text": p["text"][:PAGE_CHARS]}
             for p in cached["pages"][:PAGES_PER_SITE]]
    read = {p["url"].rstrip("/") for p in pages}
    others = rank_pages([u for u in cached.get("links", []) if u.rstrip("/") not in read])[:LINKS_SHOWN]
    return {"domain": domain, "pages": pages, "other_pages": others}


def _thin(view):
    return sum(len(p["text"]) for p in view["pages"]) < THIN_TEXT


def _same_site(host, pages):
    return any(domain_of(p["url"]) == host for p in pages)


def rank_pages(urls):
    """Product, pricing, docs, customer and company pages first; blog posts, legal and
    sign-in pages last; otherwise in the site's own order."""
    def rank(url):
        path = urlparse(url).path.lower()
        return 2 if _LOW_WORDS.search(path) else 0 if _PRODUCT_WORDS.search(path) else 1
    return sorted(urls, key=rank)


def related_hosts(domain):
    """Same-name sites to try when a site has no readable text: platform.acme.com,
    docs.acme.com..., then acme.ai, acme.io... Never another organisation's name."""
    labels = (domain or "").lower().removeprefix("www.").split(".")
    if len(labels) < 2:
        return []
    size = 3 if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2 else 2
    root, name = ".".join(labels[-size:]), labels[-size]
    hosts = [f"{p}.{root}" for p in RELATED_PREFIXES] + [f"{name}.{e}" for e in RELATED_ENDINGS]
    return [h for h in dict.fromkeys(hosts) if h != domain]


def _resolves(host, resolve):
    try:
        return bool(resolve(host))
    except Exception:
        return False


def _dns(host):
    """The host has an address (no request is sent to it)."""
    socket.getaddrinfo(host, 443)
    return True


def _read_page(url, domain, path, store, fetcher_factory):
    key = f"{domain}/{path}"
    cached = store.get_scrape(key) if store else None
    if cached is None:
        try:
            html, final = fetcher_factory(f"https://{domain}").get(url)
        except Exception as exc:
            return {"url": url, "error": str(exc) or type(exc).__name__}
        cached = {"favicon": None, "links": [],
                  "pages": [{"url": final, "kind": "page", "title": page_title(html), "text": clean_text(html)}]}
        if store:
            store.put_scrape(key, cached)
    page = cached["pages"][0]
    return {"url": page["url"], "title": page["title"], "text": page["text"][:PAGE_CHARS]}


def page_texts(url, store):
    """Cached text of a page or site the agent read, for checking quotes. [] if never read."""
    url = normalize_url(url or "")
    domain = domain_of(url)
    if not domain or not store:
        return []
    path = url.split(domain, 1)[1].strip("/") if domain in url else ""
    cached = store.get_scrape(f"{domain}/{path}" if path else domain) or {}
    return [p["text"] for p in cached.get("pages", [])]


_DOMAIN = re.compile(r"\b((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,24})(?:/\S*)?", re.I)


def mentioned_domains(texts):
    """Websites written in the user's messages."""
    found = set()
    for text in texts:
        for m in _DOMAIN.finditer(text or ""):
            d = domain_of(normalize_url(m.group(0)))
            if d and "." in d:
                found.add(d)
    return found


def _words(texts):
    return re.findall(r"[a-z0-9]+", " ".join(t or "" for t in texts).lower())


def name_matches(domain, texts):
    """The domain's name is a word, or two adjacent words, the user wrote:
    acme.ai for 'Acme' or 'Ac Me'. Names under 4 letters are too ambiguous to count."""
    labels = (domain or "").lower().removeprefix("www.").split(".")
    name = labels[-2] if len(labels) >= 2 else ""
    if len(name) < 4:
        return False
    words = _words(texts)
    return name in words or name in {a + b for a, b in zip(words, words[1:])}


SUFFIXES = {"inc", "ltd", "llc", "co", "corp", "corporation", "company", "the", "ai", "plc", "gmbh", "sa",
            "limited", "technologies", "technology", "tech", "labs", "group", "holdings", "com", "io"}


def company_named(company, texts):
    """The user named this company: its distinctive words all appear in what they wrote."""
    words = [w for w in re.findall(r"[a-z0-9]+", (company or "").lower()) if w not in SUFFIXES]
    text = set(_words(texts))
    return bool(words) and all(w in text for w in words)


def said(quote, texts):
    """The quote is the user's own words (ignoring case, spacing and punctuation)."""
    norm = lambda t: " ".join(re.findall(r"[a-z0-9]+", (t or "").lower()))  # noqa: E731
    q = norm(quote)
    return bool(q) and any(q in norm(t) for t in texts)
