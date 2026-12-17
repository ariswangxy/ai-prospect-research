"""Reading a website for the agent, and telling whose website it is.

read_website() goes through the polite scraper (robots.txt, public addresses only,
crawl delay) and the scrape cache. A bare domain gives the main pages plus a list of
the site's other pages, so the agent can choose what to read next; a page URL gives
that one page. A site with almost no readable text (built with JavaScript) says so,
so the agent can turn to web search instead.

The rest are small, generic checks used by the policy: which websites and company
names the user wrote, and whether a domain belongs to a company they named.
"""

import re

from prospect.safety import domain_of, normalize_url
from prospect.scraper import PoliteFetcher, clean_text, page_title, scrape_company

PAGE_CHARS = 3000      # text per page handed to the model
PAGES_PER_SITE = 4
LINKS_SHOWN = 30
THIN_TEXT = 400        # less readable text than this: the site needs a browser


def read_website(url, store=None, scrape=scrape_company, fetcher_factory=PoliteFetcher):
    """The tool output for one website or page. Never raises: errors come back as
    {"error": ...} so the agent can explain or try something else."""
    url = normalize_url(url or "")
    domain = domain_of(url)
    if not domain:
        return {"error": "Not a website address"}
    path = url.split(domain, 1)[1].strip("/") if domain in url else ""
    if path:
        return _read_page(url, domain, path, store, fetcher_factory)
    cached = store.get_scrape(domain) if store else None
    if cached is None or "links" not in cached:  # research caches pages only; read again for the links
        try:
            result = scrape(f"https://{domain}")
        except Exception as exc:
            return {"domain": domain, "error": str(exc) or type(exc).__name__}
        if not result.ok:
            return {"domain": domain, "error": result.error or "Couldn't read the site"}
        cached = {"favicon": result.favicon, "links": result.links,
                  "pages": [{"url": p.url, "kind": p.kind, "title": p.title, "text": p.text} for p in result.pages]}
        if store:
            store.put_scrape(domain, cached)
    pages = [{"url": p["url"], "title": p["title"], "text": p["text"][:PAGE_CHARS]}
             for p in cached["pages"][:PAGES_PER_SITE]]
    if sum(len(p["text"]) for p in pages) < THIN_TEXT:
        return {"domain": domain, "pages": pages,
                "note": "Almost no readable text: the site is probably built with JavaScript. "
                        "Use web_search to learn what this organisation offers."}
    read = {p["url"].rstrip("/") for p in pages}
    others = [u for u in cached.get("links", []) if u.rstrip("/") not in read][:LINKS_SHOWN]
    return {"domain": domain, "pages": pages, "other_pages": others}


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
