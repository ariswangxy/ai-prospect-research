"""Evidence collection: which pages of a prospect's website research reads, and caching them.

No AI here. Research used to read the homepage plus an "about", a "services" and a "team"
page found by fixed keywords, whatever the criteria asked. Now the pages are chosen for the
segment's criteria:

  - every link on the homepage (and on the owner's docs or developer subdomain) is scored by
    the words of the criteria it matches, weighted by the criterion's weight, plus general
    evidence cues (product, pricing, customers, docs, integrations, industries, about);
  - pages are picked one at a time, preferring criteria no page picked so far covers and
    sections not yet read, so three pages aren't three variants of one section;
  - every page read is cached on its own (see cache_page), so a second segment, a follow-up
    or the agent's read_website reuses it instead of fetching it again.

follow_up_links() picks the few unread pages a "Needs review" company gets a second look at:
only pages whose address or link text matches a criterion the first pass left unknown, so the
follow-up call is only paid for when there's a page worth reading.

Generic: nothing here is about one company, industry or seller.
"""

import re
from urllib.parse import urlparse

from prospect import config
from prospect.safety import domain_of
from prospect.scraper import Page, PoliteFetcher, clean_text, linked_hosts, page_assets, page_title

# Words that say nothing about where evidence is: English filler and words every criterion
# description uses ("the company's website plainly states..."). Product, customer and similar
# words are left to the cues below, or every criterion would match the same pages.
_STOP = set("""
a an and any are as at be been being but by can do does for from has have how if in into is it its
of on or our over per should so than that the their them then there these they this those to too
under up us via was we were what when where which while who whom why will with within without would
your yours you all also more most other some such only own same very just about across after before
between both each few many much must not no nor out new
company companies companys organisation organisations organization organizations business businesses
firm firms brand brands website websites site sites page pages web online state states stated plainly
clearly explicitly mention mentions mentioned shown list lists listed name names named
offer offers offered offering provide provides provided providing use uses used using have having make
makes made build builds built run runs running sell sells selling serve serves serving work works
example examples like including include includes evidence confirm confirms confirmed proof indicate
indicates sign signs signal signals claim claims describe describes described feature featured
product products service services solution solutions platform platforms customer customers client
clients user users people team teams one two three several multiple least major
""".split())

# General evidence cues: what an organisation does, sells, to whom and how. (pattern, bonus, kind)
_CUES = [
    (re.compile(r"pric|plans?$|plans-|subscri"), 2.5, "pricing"),
    (re.compile(r"^(docs?|documentation|developers?|dev|api|apis|sdks?|reference)$"), 2.5, "docs"),
    (re.compile(r"customer|case-?stud|stories|clients?$|testimonial|success"), 2.5, "customers"),
    (re.compile(r"products?$|platform|features?$|how-it-works|technology|solutions?$|services?$|"
                r"offerings?$|what-we-do"), 2.5, "product"),
    (re.compile(r"integrat|partners?$|marketplace|ecosystem|apps$"), 2.0, "integrations"),
    (re.compile(r"industr|use-?cases?$|applications?$|sectors?$|verticals?$"), 2.0, "use cases"),
    (re.compile(r"^(about|about-us|company|who-we-are|our-story|mission)$"), 2.0, "about"),
]
_LOW = re.compile(r"^(careers?|jobs|join-us|hiring|contact|contact-us|support|help|faq|status|press|"
                  r"media|newsroom|events?-calendar|login|signin|sign-in|signup|sign-up|register|"
                  r"account|cart|shop|store|download|downloads)$")
_JOBS = re.compile(r"^(careers?|jobs|join-us|hiring)$")
# A criterion about hiring or staffing (any industry) finds its evidence on jobs pages, which
# are otherwise read last: its terms include the words those links use.
_HIRING = {"hiring", "hire", "hires", "recruit", "recruiting", "vacancy", "vacancies", "opening", "openings",
           "job", "jobs", "career", "careers", "staffing", "staffed"}
_POSTS = re.compile(r"^(blog|blogs|news|articles?|insights|resources|posts?|updates|changelog)$")

BASE = 0.5              # any ordinary page beats none on a small site
SAME_SECTION = 1.5      # less for each page already picked from the same section (/solutions/...)
COVERED = 0.4           # a criterion already covered by a picked page counts this much again
FOLLOW_UP_MIN = 1.0     # follow-up pages must match an unknown criterion this strongly


def _stem(word):
    word = word.lower().strip("'")
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word[:6]


def _words(text):
    return re.findall(r"[a-z][a-z0-9]+", (text or "").lower().replace("&", " and "))


def criterion_terms(criteria):
    """{criterion id: (weight, {stems})} from each criterion's label and description."""
    out = {}
    for c in criteria:
        words = _words(f"{c.label} {c.description}")
        stems = {_stem(w) for w in words if w not in _STOP and len(w) >= 3 and not w.isdigit()}
        if _HIRING & set(words):
            stems |= {_stem(w) for w in ("careers", "jobs", "join", "hiring")}
        out[c.id] = (c.weight, stems - {""})
    return out


def _segments(url):
    return [s for s in urlparse(url).path.lower().split("/") if s]


def _link_stems(url, text):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    sub = host.split(".")[0] if host.count(".") >= 2 else ""
    return {_stem(w) for w in _words(" ".join(_segments(url)) + " " + sub + " " + (text or ""))}


def _cue(url):
    """(bonus, kind) from the address: the best general evidence cue, or a penalty."""
    host = (urlparse(url).hostname or "").lower()
    segs = _segments(url) or ([host.split(".")[0]] if host.count(".") >= 2 else [])
    first = segs[0] if segs else ""
    if _LOW.match(first):
        return -2.0, "page"
    if _POSTS.match(first):
        return (-1.0 if len(segs) == 1 else -2.0), "post"
    best = (0.0, "page")
    for seg in segs[:2]:
        for pattern, bonus, kind in _CUES:
            if pattern.search(seg) and bonus > best[0]:
                best = (bonus, kind)
    return best


def _section(url):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    segs = _segments(url)
    return f"{host}/{segs[0]}" if segs else host


def rank_links(links, criteria, n, read=(), follow_up=False):
    """Up to n links to read, best first: [(url, kind, matched criterion ids)].

    links: [(url, link text)] from the homepage. read: urls already read (skipped).
    follow_up: only links matching one of these criteria, at least FOLLOW_UP_MIN strongly."""
    terms = criterion_terms(criteria)
    seen = {u.rstrip("/") for u in read}
    pool = []
    for url, text in links:
        url = url.rstrip("/")
        if url in seen:
            continue
        seen.add(url)
        stems = _link_stems(url, text)
        hits = {cid: weight for cid, (weight, want) in terms.items() if stems & want}
        bonus, kind = _cue(url)
        if hits and bonus < 0 and _JOBS.match((_segments(url) or [""])[0]) and \
                any(_stem("jobs") in terms[cid][1] for cid in hits):
            bonus = 0.0  # a jobs page is the evidence for a hiring criterion
        depth = max(0, len(_segments(url)) - 1)
        pool.append((url, kind, hits, bonus - 0.4 * depth))

    picked, covered, sections = [], set(), {}
    while pool and len(picked) < n:
        def score(item):
            url, _, hits, base = item
            crit = sum(w / 10 * (COVERED if cid in covered else 1) for cid, w in hits.items())
            return crit, BASE + base + crit - SAME_SECTION * sections.get(_section(url), 0)
        ranked = sorted(pool, key=lambda it: (-score(it)[1], len(it[0])))
        best = ranked[0]
        crit, total = score(best)
        if follow_up and crit < FOLLOW_UP_MIN:
            break
        if not follow_up and total <= 0:
            break
        pool.remove(best)
        picked.append((best[0], best[1] if not best[2] else _kind_for(best), sorted(best[2])))
        covered |= set(best[2])
        sections[_section(best[0])] = sections.get(_section(best[0]), 0) + 1
    return picked


def _kind_for(item):
    return item[1] if item[1] not in ("page", "post") else "criteria"


SPARES = 2  # extra links listed, read only when a chosen page fails or redirects to one already read


def pick_pages(criteria, n=None):
    """The scraper's pick function for these criteria: links -> [(kind, url)], best first, with
    spares (the scraper stops once it has its pages)."""
    n = config.MAX_PAGES - 1 if n is None else n
    return lambda links: [(kind, url) for url, kind, _ in rank_links(links, criteria, n + SPARES)]


def follow_up_links(site, criteria, read, n=None):
    """The unread pages worth a second look for these (unknown) criteria: [(url, kind, ids)]."""
    n = config.FOLLOW_UP_PAGES if n is None else n
    return rank_links(site.get("link_texts") or [], criteria, n, read=read, follow_up=True)


# ---------------------------------------------------------------------------
# Page-level cache
# ---------------------------------------------------------------------------
# The site record (key: domain) keeps the homepage's links, favicon and the pages read so far;
# each page also has its own record (key: domain/path, the same shape read_website uses for a
# single page), so pages are shared between segments, follow-ups and the agent's reading.

def page_key(url):
    domain = domain_of(url)
    path = url.split(urlparse(url).netloc, 1)[-1].strip("/") if "://" in url else ""
    return f"{domain}/{path}" if path else domain


def cached_page(store, url):
    record = store.get_scrape(page_key(url)) if store else None
    pages = (record or {}).get("pages") or []
    return _page(pages[0]) if pages else None


def cache_page(store, page, hosts=()):
    if store and page_key(page.url) != domain_of(page.url):
        store.put_scrape(page_key(page.url), {"favicon": None, "links": [], "hosts": list(hosts),
                                              "pages": [_dict(page)]})


def _dict(page):
    out = {"url": page.url, "kind": page.kind, "title": page.title, "text": page.text}
    if getattr(page, "assets", None) is not None:
        out["assets"] = list(page.assets)
    return out


def _page(record, kind=None):
    """A Page from its stored record (assets only when they were kept)."""
    return Page(record["url"], kind or record["kind"], record["title"], record["text"], assets=record.get("assets"))


def site_record(result):
    """The site record for a fresh scrape (read_website reads the same record)."""
    return {"favicon": result.favicon, "links": result.links, "hosts": result.hosts,
            "link_texts": result.link_texts, "pages": [_dict(p) for p in result.pages]}


class Fetchers:
    """One polite fetcher per origin (robots.txt and crawl delay are per host), made on demand."""

    def __init__(self, factory=PoliteFetcher):
        self.factory, self.by_origin = factory, {}

    def get(self, url):
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self.by_origin:
            self.by_origin[origin] = self.factory(origin)
        return self.by_origin[origin].get(url)


def fetch_pages(wanted, store, fetchers, limit=None):
    """Read [(url, kind, ...)] pages in order, from the cache when there, until `limit` are read:
    (pages, newly fetched count)."""
    pages, fetched = [], 0
    for url, kind, *_ in wanted:
        if limit is not None and len(pages) >= limit:
            break
        page = cached_page(store, url)
        if page is None:
            try:
                html, final = fetchers.get(url)
            except Exception:
                continue  # one broken page shouldn't sink the company
            page = Page(final, kind, page_title(html), clean_text(html), assets=page_assets(html, final))
            cache_page(store, page, linked_hosts(html, final))
            fetched += 1
        if page.text.strip() and page.url.rstrip("/") not in {p.url.rstrip("/") for p in pages}:
            pages.append(Page(page.url, kind, page.title, page.text, assets=page.assets))  # two links may redirect to one page
    return pages, fetched


def collect(url, criteria, store, scrape, fetchers, fresh=False):
    """The homepage plus the pages these criteria call for. Returns (site record, pages) or
    (None, error). Pages already cached, for any segment, aren't fetched again unless fresh."""
    domain = domain_of(url)
    site = None if fresh or not store else store.get_scrape(domain)
    if site is None or "link_texts" not in site:  # never read, or read before pages were chosen by criteria
        home = None if fresh or not store else store.get_scrape(verified_key(domain))
        result = scrape(url, pick=pick_pages(criteria), **({"home": home} if home else {}))
        if not result.ok:
            return None, result.error or "Couldn't read the website"
        site = site_record(result)
        for page, hosts in zip(result.pages[1:], result.page_hosts[1:] or [()] * len(result.pages)):
            cache_page(store, page, hosts)
        if store:
            store.put_scrape(domain, site)
        return site, list(result.pages)
    home = _page(site["pages"][0])
    wanted = rank_links(site.get("link_texts") or [], criteria, config.MAX_PAGES - 1 + SPARES)
    pages, _ = fetch_pages(wanted, store, fetchers, limit=config.MAX_PAGES - 1)
    remember(store, domain, site, pages)
    return site, [home] + pages


def verified_key(domain):
    """Where discovery keeps the homepage its verification read, for research to start from (it is
    not a site record: read_website and the page cache never see it)."""
    return f"verified:{domain}"


def remember(store, domain, site, pages):
    """Add pages to the site record's list of pages read."""
    have = {p["url"].rstrip("/") for p in site["pages"]}
    new = [_dict(p) for p in pages if p.url.rstrip("/") not in have]
    if new and store:
        site["pages"] = site["pages"] + new
        store.put_scrape(domain, site)
