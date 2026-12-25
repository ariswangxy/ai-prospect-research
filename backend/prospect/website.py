"""Reading a website for the agent, and telling whose website it is.

read_website() goes through the polite scraper (robots.txt, public addresses only,
crawl delay) and the scrape cache. A bare domain gives the main pages plus a list of
the site's other pages, so the agent can choose what to read next; a page URL gives
that one page. Its other pages are listed product, pricing, docs and customer pages first,
since those say what an organisation sells and to whom.

A site with almost no readable text (built with JavaScript, or just a logo) is often the
corporate front of an organisation whose products are described elsewhere: on a platform,
developer or docs subdomain, or under the same name with another ending (.ai, .com...).
read_website tries those same-name sites before giving up; only when none is readable does
it point the agent to web search.

Whose site is it? A subdomain belongs to the owner of its registered site (docs.acme.com
to acme.com), but a hosting service's customers are separate (acme.github.io isn't
github.io's). The same name with another ending (acme.ai for acme.com) proves nothing:
it counts only when a site already shown to be the owner's links or redirects to it.
read_website reports such links ("acme.ai<acme.com": acme.ai belongs to whoever owns
acme.com) and owned_sites() follows them from the seller's website; quotes are verified
only on those sites. A redirect to a site with another name (an acquirer, a parking page)
is refused: that is another organisation's site.

Customers: a seller's logos, testimonials and case studies say who actually buys from it, but its
page text loses the logos and buries the rest. Each page read keeps the mentions
prospect/customers.py finds in its markup, and read_website shows them apart from the text
("customer_evidence"). A site's main read includes its best customers or case-study page, and
story pages are listed first in other_pages, ahead of product pages: a post about a company the
site names is a story, though blog posts are otherwise listed last.

The rest are small, generic checks used by the policy: which websites and company
names the user wrote, and whether a domain belongs to a company they named.
"""

import re
import socket
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlparse

from prospect.safety import domain_of, normalize_url
from prospect.customers import STORY_PATH, contains, key, names_in, shown
from prospect.scraper import PoliteFetcher, linked_hosts, page_title, read_html, scrape_company

PAGE_CHARS = 3000      # text per page handed to the model
PAGES_PER_SITE = 4
LINKS_SHOWN = 30
MENTIONS_SHOWN = 40    # customer evidence lines handed to the model, all pages together
THIN_TEXT = 400        # less readable text than this: the site needs a browser
RELATED_TRIES = 3      # same-name sites read, at most, when a site is thin
RESOLVE_SECONDS = 3    # all the same-name existence checks together, at most

# Subdomains and endings where organisations commonly describe their products when the
# main site is a JavaScript shell. Generic: nothing here is about one company or industry.
RELATED_PREFIXES = ("platform", "developers", "developer", "docs", "open", "app")
RELATED_ENDINGS = ("ai", "com", "io", "co")
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}  # acme.co.uk, acme.com.cn
# Hosting services that give each customer a subdomain: acme.github.io is Acme's site, and
# neither github.io nor bigcorp.github.io is.
SHARED_HOSTS = {
    "github.io", "gitlab.io", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "web.app",
    "firebaseapp.com", "herokuapp.com", "onrender.com", "fly.dev", "replit.app", "glitch.me",
    "azurewebsites.net", "azurestaticapps.net", "appspot.com", "cloudfront.net", "amazonaws.com",
    "blogspot.com", "wordpress.com", "wixsite.com", "weebly.com", "squarespace.com", "webflow.io",
    "framer.website", "framer.app", "myshopify.com", "notion.site", "substack.com", "carrd.co",
    "readthedocs.io", "gitbook.io", "hubspotpagebuilder.com", "godaddysites.com", "square.site",
}

# Pages that say what an organisation sells, how, and to whom: listed first in other_pages.
_PRODUCT_WORDS = re.compile(
    r"product|pricing|price|plan|model|solution|service|platform|feature|api|docs|documentation|guide"
    r"|use-?case|customer|case-?stud|partner|industr|enterprise|about|company|application|integration", re.I)
_LOW_WORDS = re.compile(r"blog/|news/|press/|careers?|jobs|legal|privacy|terms|cookie|login|signin|sign-in"
                        r"|signup|sign-up|register|account|console|status|ticket", re.I)


def read_website(url, store=None, scrape=scrape_company, fetcher_factory=PoliteFetcher, resolve=None):
    """The tool output for one website or page. Never raises: errors come back as
    {"error": ...} so the agent can explain or try something else. "owner_links" lists the
    same-name sites the pages read link or redirect to ("acme.ai<acme.com"), for owned_sites();
    the caller keeps them and doesn't show them to the model."""
    url = normalize_url(url or "")
    domain = domain_of(url)
    if not domain:
        return {"error": "Not a website address"}
    path = url.split(domain, 1)[1].strip("/") if domain in url else ""
    if path:
        return _read_page(url, domain, path, store, fetcher_factory)
    cached = _site(domain, store, scrape, fetcher_factory)
    if "error" in cached:
        return {"domain": domain, "error": cached["error"]}
    out, links = _site_view(domain, cached), site_links_out(domain, cached)
    if not _thin(out):
        return {**out, "owner_links": links}
    tried, found = [], existing_hosts(related_hosts(domain), resolve or _dns)
    for host in found:
        if len(tried) >= RELATED_TRIES:
            break
        if not _shown_own(host, domain, links):
            continue  # same name, another ending, and nothing read links to it: maybe another organisation
        tried.append(host)
        other = _site(host, store, scrape, fetcher_factory)
        if "error" in other:
            continue
        links += [x for x in site_links_out(host, other) if x not in links]
        view = _site_view(host, other)
        if not _thin(view):
            rest = [h for h in found if h not in tried and not _same_site(h, view["pages"])
                    and _shown_own(h, domain, links)]
            return {**view, "note": f"{domain} has almost no readable text (probably built with JavaScript), "
                                    f"so this is {host}, a site of the same organisation.",
                    **({"related_sites": rest} if rest else {}), "owner_links": links}
    return {"domain": domain, "pages": out["pages"], "owner_links": links,
            "note": "Almost no readable text: the site is probably built with JavaScript"
                    + (f", and its same-organisation sites ({', '.join(tried)}) weren't readable either"
                       if tried else "")
                    + ". Use web_search to learn what this organisation offers."}


def _site(domain, store, scrape, fetcher_factory=PoliteFetcher):
    """The cached scrape of a site's main pages and links, reading it if needed."""
    cached = store.get_scrape(domain) if store else None
    if cached is None or "hosts" not in cached or "mentions" not in cached:
        # research caches pages only; older reads lack links out, or the customers they name
        try:
            result = scrape(f"https://{domain}")
        except Exception as exc:
            return {"error": str(exc) or type(exc).__name__}
        if not result.ok:
            return {"error": result.error or "Couldn't read the site"}
        final = domain_of(result.pages[0].url) or domain
        if not _same_org_or_name(final, domain):
            return {"error": f"{domain} redirects to {final}, another organisation's site, so it wasn't read."}
        cached = {"favicon": result.favicon, "links": result.links, "hosts": result.hosts,
                  "link_texts": result.link_texts,
                  "pages": [{"url": p.url, "kind": p.kind, "title": p.title, "text": p.text,
                             "mentions": list(getattr(p, "mentions", None) or [])}
                            for p in result.pages if same_owner(domain_of(p.url), final)],
                  "mentions": True}
        _add_customers_page(cached, final, fetcher_factory)
        if store:
            store.put_scrape(domain, cached)
            if final != domain and store.get_scrape(final) is None:
                store.put_scrape(final, cached)  # redirected (acme.ai -> platform.acme.ai): quotes check either way
    return cached


def _story_links(cached):
    """The site's links to customers' stories and case studies, an index page (/customers) first."""
    pages = cached.get("pages") or []
    names = names_in(m for p in pages for m in p.get("mentions") or [])
    urls = [u for u in cached.get("links") or [] if _story(u, names)]
    urls += [m["url"] for p in pages for m in p.get("mentions") or []
             if m["kind"] == "story" and m.get("url") and m["url"] not in urls]
    read = {p["url"].rstrip("/") for p in pages}
    return sorted((u for u in urls if u.rstrip("/") not in read), key=lambda u: urlparse(u).path.count("/"))


def _add_customers_page(cached, final, fetcher_factory):
    """Read the best customers or case-study page along with the main pages, when the pages
    read include none: it is where a seller says who buys from it. One more polite request."""
    pages = cached["pages"]
    if not pages or any(_story(p["url"], ()) for p in pages[1:]):
        return
    for url in _story_links(cached)[:2]:
        if not same_owner(domain_of(url), final):
            continue
        try:
            html, got = fetcher_factory(f"https://{domain_of(url)}").get(url)
        except Exception:
            continue
        text, mentions = read_html(html, got)
        if text.strip():
            pages.insert(1, {"url": got, "kind": "customers", "title": page_title(html), "text": text,
                             "mentions": mentions})
            return


def _story(url, names):
    """A page about customers: its address says so, or it is a post about an organisation the site names."""
    path = urlparse(url).path
    if STORY_PATH.search(path):
        return True
    slug = path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
    return bool(re.search(r"/(blog|news|stories|insights|resources)/", path)) and any(
        len(key(n)) >= 3 and contains(slug, n) for n in names)


def _same_org_or_name(a, b):
    return same_owner(a, b) or (bool(site_name(a)) and site_name(a) == site_name(b))


def _site_view(domain, cached):
    chosen = _shown_pages(cached["pages"])
    pages = [{"url": p["url"], "title": p["title"], "text": p["text"][:PAGE_CHARS]} for p in chosen]
    read = {p["url"].rstrip("/") for p in pages}
    names = names_in(m for p in cached["pages"] for m in p.get("mentions") or [])
    others = rank_pages([u for u in cached.get("links", []) if u.rstrip("/") not in read], names)[:LINKS_SHOWN]
    view = {"domain": domain}
    if evidence := customer_evidence(chosen):  # ahead of the pages: a long page can't push it out
        view["customer_evidence"] = evidence
    return {**view, "pages": pages, "other_pages": others}


def _shown_pages(pages):
    """The pages shown, at most PAGES_PER_SITE: the homepage and a customers page first; a team
    page, which says nothing about whom the organisation sells to, last."""
    order = sorted(range(len(pages)), key=lambda i: (i > 0, pages[i].get("kind") == "team"))
    return [pages[i] for i in order][:PAGES_PER_SITE]


def customer_evidence(pages):
    """The organisations the pages name in logos, testimonials and story links, one line each,
    with the page: what the text alone doesn't show. Logos first, then testimonials, then stories."""
    rank = {"logo": 0, "testimonial": 1, "story": 2}
    lines = [(rank[m["kind"]], f"{shown(m)} (on {p['url']})")
             for p in pages for m in p.get("mentions") or []]
    return [line for _, line in sorted(lines, key=lambda x: x[0])][:MENTIONS_SHOWN]


def _thin(view):
    return sum(len(p["text"]) for p in view["pages"]) < THIN_TEXT


def _same_site(host, pages):
    return any(domain_of(p["url"]) == host for p in pages)


def rank_pages(urls, names=()):
    """Customers' stories and case studies first (a post about an organisation the site names
    included); then product, pricing, docs and company pages; blog posts, legal and sign-in
    pages last; otherwise in the site's own order."""
    def rank(url):
        path = urlparse(url).path.lower()
        if _story(url, names):
            return -1
        return 2 if _LOW_WORDS.search(path) else 0 if _PRODUCT_WORDS.search(path) else 1
    return sorted(urls, key=rank)


# ---------------------------------------------------------------------------
# Whose site it is
# ---------------------------------------------------------------------------

def _labels(domain):
    return (domain or "").lower().strip(".").removeprefix("www.").split(".")


def site_root(domain):
    """What the domain's owner registered: acme.com for docs.acme.com, acme.co.uk, and
    acme.github.io for a hosting service's customer (not github.io). '' if not a domain."""
    labels = _labels(domain)
    if len(labels) < 2 or not all(labels):
        return ""
    size = 3 if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2 else 2
    if ".".join(labels[-size:]) in SHARED_HOSTS:
        size += 1
    return ".".join(labels[-size:])


def site_name(domain):
    """acme, for acme.com, docs.acme.ai, acme.co.uk and acme.github.io."""
    return site_root(domain).split(".")[0]


def same_owner(a, b):
    """The same registered site or subdomains of it (docs.acme.com and acme.com); never
    acme.com and acme.ai, nor two customers of one hosting service."""
    root = site_root(a)
    return bool(root) and root == site_root(b)


def site_links_out(domain, cached):
    """The same-name sites this site links or redirects to, as 'acme.ai<acme.com': acme.ai
    belongs to whoever owns acme.com. Links from a site to it (anyone can link) prove nothing."""
    root, name = site_root(domain), site_name(domain)
    final = domain_of(cached["pages"][0]["url"]) if cached.get("pages") else domain
    hosts = [final] + list(cached.get("hosts") or [])
    return list(dict.fromkeys(f"{site_root(h)}<{root}" for h in hosts
                              if site_root(h) and site_root(h) != root and site_name(h) == name))


def owned_sites(website, links):
    """The registered sites shown to belong to the owner of `website`: its own, and every
    same-name site one of those links or redirects to (links as from site_links_out)."""
    own = {site_root(website)} - {""}
    pairs = [link.split("<", 1) for link in links or [] if "<" in link]
    while new := {child for child, owner in pairs if owner in own} - own:
        own |= new
    return own


def _shown_own(host, domain, links):
    return same_owner(host, domain) or site_root(host) in owned_sites(domain, links)


def related_hosts(domain):
    """Same-name sites to try when a site has no readable text: platform.acme.com, docs.acme.com...
    (the same owner), then acme.ai, acme.io... (the same name only: read just when a site of the
    owner links to it). Never another organisation's name, and none for a subdomain or a hosting
    service's customer (acme.github.io), whose neighbours belong to someone else."""
    host = ".".join(_labels(domain))
    root = site_root(host)
    if not root or host != root or root.split(".", 1)[1] in SHARED_HOSTS:
        return []
    name = root.split(".")[0]
    hosts = [f"{p}.{root}" for p in RELATED_PREFIXES] + [f"{name}.{e}" for e in RELATED_ENDINGS]
    return [h for h in dict.fromkeys(hosts) if h != host]


def existing_hosts(hosts, resolve, seconds=RESOLVE_SECONDS):
    """The hosts that have an address, in order, all looked up at once: a host with no answer
    within `seconds` counts as missing, so a slow DNS server can't hold the turn up."""
    if not hosts:
        return []
    pool = ThreadPoolExecutor(max_workers=len(hosts))
    futures = [(pool.submit(_resolves, h, resolve), h) for h in hosts]
    done, _ = wait([f for f, _ in futures], timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    return [h for f, h in futures if f in done and f.result()]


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
        if not _same_org_or_name(domain_of(final), domain):
            return {"url": url, "error": f"{url} redirects to {domain_of(final)}, another organisation's site, "
                                         "so it wasn't read."}
        text, mentions = read_html(html, final)
        cached = {"favicon": None, "links": [], "hosts": linked_hosts(html, final),
                  "pages": [{"url": final, "kind": "page", "title": page_title(html), "text": text,
                             "mentions": mentions}]}
        if store:
            store.put_scrape(key, cached)
    page = cached["pages"][0]
    out = {"url": page["url"], "title": page["title"]}
    if evidence := customer_evidence([page]):
        out["customer_evidence"] = evidence
    return {**out, "text": page["text"][:PAGE_CHARS], "owner_links": site_links_out(domain, cached)}


def _cached_pages(url, store):
    """The cached pages of a page or site the agent read: a page read on its own, else the site's
    main read, whose subpages (about, services, the customers page) are stored with the site."""
    url = normalize_url(url or "")
    domain = domain_of(url)
    if not domain or not store:
        return []
    path = url.split(domain, 1)[1].strip("/") if domain in url else ""
    pages = (store.get_scrape(f"{domain}/{path}" if path else domain) or {}).get("pages", [])
    if path and not pages:
        site = store.get_scrape(domain) or {}
        pages = [p for p in site.get("pages", []) if p["url"].rstrip("/").endswith(path)]
    return pages


def page_mentions(url, store):
    """The mentions (prospect/customers.py) on a page or site the agent read, for checking
    customer records. [] if never read."""
    return [m for p in _cached_pages(url, store) for m in p.get("mentions") or []]


def page_texts(url, store):
    """Cached text of a page or site the agent read, for checking quotes. [] if never read."""
    return [p["text"] for p in _cached_pages(url, store)]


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
