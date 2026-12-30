"""The company's own newsroom, press releases and news feeds (Phase 2.2): free, polite, first-party.

Discovery, from what fit research already read (no guessing first):
  1. feed links on its pages (<link rel="alternate"> and anchors: /feed, /rss, .rss, atom.xml);
  2. newsroom pages linked from the homepage (news, press, newsroom, media, announcements; a blog
     last), and news, newsroom, press, media, ir and investors subdomains of its own domain;
  3. only when nothing is linked: /news and /press on its own site.
Reading: a newsroom page's own feed link is preferred over its listing; at most NEWSROOM_REQUESTS
requests and NEWSROOM_SECONDS per company. The pages of the few items that could be events are read
for their own publication date and opening sentences.

Dates are strict: an item's publication date comes from the feed's pubDate or Atom published, the
article's own published-time metadata or dateline, or a date printed beside its link on the listing.
An Atom `updated` time is an edit, not a publication date: such an item is undated. Nothing here
decides what an item means or whose event it is (prospect/signals/announcements.py does).
"""

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from prospect import config

ITEMS = 40          # items kept per feed or listing
ARTICLES = 3        # item pages read per company, for the items that could be events
SUMMARY_CHARS = 400
BODY_CHARS = 1200
_NEWS_PATH = re.compile(r"^(?:(?:latest-|company-|corporate-|in-the-)?news(?:room)?(?:-(?:and|&)-(?:events|media|press|"
                        r"insights|updates))?|press(?:room|-releases?|-center|-centre|-room|-and-media|-media)?|"
                        r"media(?:-center|-centre|-room|-relations)?|announcements|newsroom|updates|press-kit)$", re.I)
_NEWS_TEXT = re.compile(r"^\s*(?:latest\s+|company\s+|our\s+|corporate\s+)?(?:news(?:room)?|press|press releases?|"
                        r"press room|press center|media|media center|media room|announcements|in the news|"
                        r"news (?:&|and) (?:events|media|press|insights|updates)|press (?:&|and) media)\s*$", re.I)
_BLOG = re.compile(r"^(?:blog|insights|stories)$", re.I)
_NEWS_HOST = re.compile(r"^(?:\w*news\w*|\w*press\w*|newsroom|media|ir|investors?)$", re.I)  # news., nvidianews., ir.
_FEED = re.compile(r"(?:/feed/?$|/rss/?$|/rss\.xml$|/atom(?:\.xml)?$|\.rss$|/feed\.xml$|/index\.xml$|"
                   r"/news/feed|/press/feed|/rss/news)", re.I)
_NOT_FEED = re.compile(r"comments/feed|/wp-json|oembed|sitemap", re.I)

MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                          "nov", "dec"))}
_MONTH = r"(?P<mon>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|" \
         r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
DATE_PATTERNS = (
    re.compile(rf"\b{_MONTH}\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>20\d\d)\b", re.I),
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH},?\s+(?P<year>20\d\d)\b", re.I),
    re.compile(r"\b(?P<year>20\d\d)-(?P<month>\d\d)-(?P<day>\d\d)\b"),
)


def text_date(text):
    """The one calendar date written in a short text (YYYY-MM-DD), or None when none or more than one."""
    found = set()
    for rx in DATE_PATTERNS:
        for m in rx.finditer(text or ""):
            d = _ymd(m)
            if d:
                found.add(d)
    return found.pop() if len(found) == 1 else None


def first_date(text):
    """The first calendar date in a text, with its match: (YYYY-MM-DD, match) or (None, None)."""
    best = None
    for rx in DATE_PATTERNS:
        for m in rx.finditer(text or ""):
            d = _ymd(m)
            if d and (best is None or m.start() < best[1].start()):
                best = (d, m)
    return best or (None, None)


def _ymd(m):
    g = m.groupdict()
    try:
        month = int(g["month"]) if g.get("month") else MONTHS[g["mon"][:3].lower()]
        return datetime(int(g["year"]), month, int(g["day"])).strftime("%Y-%m-%d")
    except (ValueError, KeyError, TypeError):
        return None


def iso_day(value):
    """An RFC 822 or ISO 8601 timestamp as its UTC day, or None."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            m = re.match(r"(20\d\d)-(\d\d)-(\d\d)", value)
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
    if dt.tzinfo:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%d")


# --- discovery ----------------------------------------------------------------------------------------
def _own(url, domain):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def candidates(domain, link_texts=(), pages=()):
    """{"feeds": [url], "newsrooms": [url], "blogs": [url]} from what fit research read, in order."""
    feeds, rooms, blogs = [], [], []

    def add(bucket, url):
        url = url.split("#")[0].rstrip("/")
        if url and url not in bucket:
            bucket.append(url)

    for page in pages or ():
        for asset in getattr(page, "assets", None) or []:
            if not _own(asset, domain) or _NOT_FEED.search(asset):
                continue
            if _FEED.search(asset.split("?")[0]):
                add(feeds, asset)
            host = (urlparse(asset).hostname or "").lower().removeprefix("www.")
            path = [x for x in urlparse(asset).path.split("/") if x]
            if re.search(r"\.(?:js|css|png|svg|jpe?g|gif|webp|pdf|ico|woff2?)$", asset.split("?")[0], re.I):
                continue
            if host != domain and _NEWS_HOST.match(host.split(".")[0]):
                # a news subdomain, or one of its articles: its root (and its news section) is the newsroom
                add(rooms, f"https://{host}" + (f"/{path[0]}" if path and _NEWS_PATH.match(path[0]) else ""))
            elif host == domain and path and len(path) <= 2 and _NEWS_PATH.match(path[-1]):
                add(rooms, asset.split("?")[0])
            elif host == domain and len(path) >= 2 and _NEWS_PATH.match(path[0]):
                add(rooms, f"https://{urlparse(asset).netloc}/{path[0]}")  # an article: its section
    for url, text in link_texts or ():
        if not _own(url, domain):
            continue
        segs = [s for s in urlparse(url).path.split("/") if s]
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if _FEED.search(url) and not _NOT_FEED.search(url):
            add(feeds, url)
        elif (segs and _NEWS_PATH.match(segs[-1]) and len(segs) <= 2) or (text and _NEWS_TEXT.match(text)) or (
                host != domain and _NEWS_HOST.match(host.split(".")[0]) and not segs):
            add(rooms, url)
        elif segs and len(segs) == 1 and _BLOG.match(segs[0]):
            add(blogs, url)
    rooms.sort(key=lambda u: (0 if re.search(r"press|newsroom", u, re.I) else 1, len(u)))
    return {"feeds": feeds[:3], "newsrooms": rooms[:3], "blogs": blogs[:1]}


def guesses(site_url):
    """Common first-party paths, tried only when the site links no newsroom or feed: the feed path most
    publishing tools serve, then the usual newsroom paths."""
    base = site_url.rstrip("/")
    return [f"{base}/feed", f"{base}/news", f"{base}/newsroom", f"{base}/press"]


# --- parsing ------------------------------------------------------------------------------------------
def _tag(el):
    return el.tag.rsplit("}", 1)[-1].lower()


def _child(el, *names):
    for c in el:
        if _tag(c) in names:
            return c
    return None


def _clean(html_or_text, limit):
    text = BeautifulSoup(html_or_text or "", "html.parser").get_text(" ")
    return " ".join(text.split())[:limit]


def parse_feed(xml_text, feed_url):
    """Items of an RSS 2.0 or Atom feed: [{title, url, published, published_field, summary, source}]."""
    if isinstance(xml_text, bytes):
        xml_text = xml_text.decode("utf-8", errors="replace")
    xml_text = (xml_text or "").lstrip("\ufeff \t\r\n")  # whitespace before the declaration is common
    if "<!DOCTYPE" in xml_text[:500] or "<!ENTITY" in xml_text:
        return []  # no document types or entities in a news feed (and no entity expansion)
    try:
        root = ET.fromstring(xml_text.encode())
    except ET.ParseError:
        return []
    out = []
    for el in root.iter():
        kind = _tag(el)
        if kind not in ("item", "entry"):
            continue
        title = " ".join((getattr(_child(el, "title"), "text", None) or "").split())
        link = _child(el, "link")
        url = (link.get("href") if link is not None and link.get("href") else getattr(link, "text", None)) or ""
        published, field = None, None
        for name in ("pubdate", "published", "issued", "date"):
            node = _child(el, name)
            if node is not None and (node.text or "").strip():
                published, field = iso_day(node.text), name
                break
        if published is None and _child(el, "updated") is not None:
            field = "updated (an edit time, not a publication date)"
        summary = _child(el, "description", "summary", "content", "encoded")
        if title:
            out.append({"title": title, "url": urljoin(feed_url, url.strip()), "published": published,
                        "published_field": field, "summary": _clean(getattr(summary, "text", "") or "", SUMMARY_CHARS),
                        "source": "feed", "listing_url": feed_url})
        if len(out) >= ITEMS:
            break
    return out


def feed_links(html, base_url):
    soup = BeautifulSoup(html or "", "html.parser")
    out = []
    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        if "alternate" in rel and re.search(r"rss|atom", link.get("type") or "", re.I):
            url = urljoin(base_url + "/", link["href"])
            if not _NOT_FEED.search(url) and url not in out:
                out.append(url)
    return out


def _jsonld(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (ValueError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            obj = stack.pop(0)
            if isinstance(obj, dict):
                yield obj
                for k in ("@graph", "itemListElement", "item", "mainEntity", "hasPart"):
                    v = obj.get(k)
                    stack.extend(v if isinstance(v, list) else [v] if isinstance(v, dict) else [])


_GENERIC = re.compile(r"^\s*(?:read|learn|see|view|find out)?\s*(?:more|article|story|release|the release|full story|"
                      r"details|press release)?\s*[›»→>]*\s*$", re.I)


def _strip_dates(text):
    for rx in DATE_PATTERNS:
        text = rx.sub(" ", text)
    return " ".join(re.sub(r"^\s*(?:press release|news|announcement)\s*[:|–—-]\s*", "", " ".join(text.split()),
                           flags=re.I).split())


def _item_href(x, page_url):
    return urljoin(page_url + "/", x.get("href", "")).split("#")[0].rstrip("/")


def _other_items(block, url, page_url):
    """True when the block links another item (a different page), so it isn't this item's own block."""
    return any(_item_href(x, page_url) != url and len(x.get_text(" ").split()) >= 2
               for x in block.find_all("a", href=True))


def _anchor_title(a, text):
    """A link's headline: a heading inside it, its label, or its text without dates."""
    heading = a.find(["h1", "h2", "h3", "h4", "h5"])
    if heading is not None and len(heading.get_text(" ").split()) >= 3:
        return _strip_dates(heading.get_text(" "))[:300]
    label = re.sub(r"^\s*(?:read|view|open)(?: the)? (?:article|story|release|more)\s*[-–—:]\s*", "",
                   a.get("aria-label") or a.get("title") or "", flags=re.I)
    if 4 <= len(label.split()) <= 60 and len(text.split()) > 30:
        text = label
    text = _strip_dates(text)
    words = text.split()
    return " ".join(words[:30]) if len(words) > 30 else text


def _card_title(a, url):
    """The headline of a "Read more" link's card: a heading in its own block, else the block's text."""
    block = a
    for _ in range(3):
        block = block.parent
        if block is None or block.name in ("body", "html", "main"):
            return None
        if _other_items(block, url, url.rsplit("/", 1)[0]):
            return None
        heading = block.find(["h1", "h2", "h3", "h4", "h5"])
        if heading is not None and len(heading.get_text(" ").split()) >= 4:
            return _strip_dates(heading.get_text(" "))[:300]
        text = _strip_dates(re.sub(r"\b(?:read|learn|view) more\b|\bview article\b", " ", block.get_text(" "), flags=re.I))
        if 4 <= len(text.split()) <= 40:
            return text[:300]
    return None


_ARTICLE_TYPES = {"newsarticle", "article", "blogposting", "pressrelease", "reportagenewsarticle"}


def parse_listing(html, page_url, domain):
    """Dated items on a newsroom page. A date is taken only from the item's own element: a <time>
    inside it, or exactly one date printed in its smallest block. Items without one stay undated."""
    soup = BeautifulSoup(html or "", "html.parser")
    out, seen = [], set()
    for obj in _jsonld(soup):
        types = obj.get("@type")
        types = {t.lower() for t in (types if isinstance(types, list) else [types]) if isinstance(t, str)}
        if types & _ARTICLE_TYPES and obj.get("headline") and obj.get("url"):
            url = urljoin(page_url, obj["url"])
            if url not in seen:
                seen.add(url)
                out.append({"title": " ".join(str(obj["headline"]).split())[:300], "url": url,
                            "published": iso_day(obj.get("datePublished")),
                            "published_field": "datePublished" if obj.get("datePublished") else None,
                            "summary": _clean(obj.get("description") or "", SUMMARY_CHARS), "source": "newsroom",
                            "listing_url": page_url})
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer"]):
        tag.decompose()
    for a in soup.find_all("a", href=True):
        url = urljoin(page_url + "/", a["href"]).split("#")[0].rstrip("/")
        if url in seen or not _own(url, domain) or url.rstrip("/") == page_url.rstrip("/") or \
                urlparse(url).path.count("/") < 1:
            continue
        text = " ".join(a.get_text(" ").split())
        own_date = text_date(text)  # one date only: two in a link are ambiguous
        title = _anchor_title(a, text)  # a card: the link holds its headline (and maybe its date)
        if _GENERIC.match(title):
            title = _card_title(a, url)  # "Read more": the headline is in the item's own block
        if not title or not 4 <= len(title.split()) <= 30:
            continue
        published, block = own_date, a
        field = "printed in the item's link" if own_date else None
        for _ in range(0 if published else 4):  # the item's own block: the smallest ancestor holding a date
            block = block.parent
            if block is None or block.name in ("body", "html", "main"):
                break
            if _other_items(block, url, page_url):
                break  # a block holding another item: a date in it may be that item's
            t = block.find("time")
            if t is not None and (t.get("datetime") or t.get_text(strip=True)):
                published = iso_day(t.get("datetime")) or text_date(t.get_text(" "))
                field = "time" if published else None
            if published is None:
                published = text_date(block.get_text(" ")[:400].replace(title, " "))
                field = "printed beside the item" if published else None
            if published:
                break
        if published is None:  # a CMS that writes the publication day into the link: /2026/12/03/slug
            m = re.search(r"/(20\d\d)/(\d\d)/(\d\d)/", urlparse(url).path + "/")
            if m:
                try:
                    published = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
                    field = "the item's URL path"
                except ValueError:
                    published = None
        seen.add(url)
        out.append({"title": title[:300], "url": url, "published": published, "published_field": field,
                    "summary": "", "source": "newsroom", "listing_url": page_url})
        if len(out) >= ITEMS:
            break
    return out


_MON = _MONTH.replace("(?P<mon>", "(?:")
_DATELINE = re.compile(r"^[A-Z][A-Za-z .,'-]{2,60}[,(–—-]\s*(?:" + _MON + r"\s+\d{1,2},?\s+20\d\d|\d{1,2}\s+"
                       + _MON + r",?\s+20\d\d)", re.I)


# A dateline after a subheading: the city in capitals, an optional state, then the date.
_DATELINE_ANY = re.compile(r"\b[A-Z][A-Z.'-]+(?:\s+[A-Z][A-Z.'-]+){0,3}\s*,\s*(?:[A-Z][A-Za-z.]{1,15}(?:\s+[A-Z][A-Za-z.]{1,15})?"
                           r"\s*,?\s*)?[(–—-]?\s*(?:" + _MON + r"\s+\d{1,2},?\s+20\d\d|\d{1,2}\s+" + _MON
                           + r",?\s+20\d\d)")


def dateline(text):
    """The release's own dateline date near the start of its text ("AUSTIN, Texas, Dec. 2, 2026 --"), or None."""
    text = (text or "")[:400]
    m = _DATELINE.search(text[:200]) or _DATELINE_ANY.search(text)
    return text_date(m.group(0)) if m else None


def settle(item):
    """The item's publication date, strictly: a press release's dateline is its announcement date and
    wins over page metadata or a listing; any other date it disagrees with is kept as other_date."""
    line = dateline(item.get("body") or "")
    if line and line != item.get("published"):
        if item.get("published"):
            item["other_date"] = {"date": item["published"], "field": item.get("published_field")}
        item["published"], item["published_field"] = line, "the release's dateline"
    return item


def parse_article(html, url):
    """{title, published, published_field, body}: the item's own page."""
    soup = BeautifulSoup(html or "", "html.parser")
    published, field = None, None
    for name in ("article:published_time", "og:published_time", "datePublished", "publish-date", "date"):
        meta = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name}) or \
            soup.find("meta", attrs={"itemprop": name})
        if meta is not None and iso_day(meta.get("content")):
            published, field = iso_day(meta.get("content")), name
            break
    if published is None:
        for obj in _jsonld(soup):
            if obj.get("datePublished") and iso_day(obj.get("datePublished")):
                published, field = iso_day(obj["datePublished"]), "datePublished"
                break
    title_el = soup.find("h1") or soup.find("title")
    title = " ".join(title_el.get_text(" ").split())[:300] if title_el is not None else ""
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    paras = [" ".join(p.get_text(" ").split()) for p in soup.find_all("p")]
    paras = [p for p in paras if len(p.split()) >= 8]
    body = " ".join(paras)[:BODY_CHARS]
    if published is None and paras:
        m = _DATELINE.search(paras[0][:160])
        if m:
            published, field = text_date(m.group(0)), "dateline"
    if published is None:
        t = soup.find("time")
        if t is not None and (iso_day(t.get("datetime")) or text_date(t.get_text(" "))):
            published, field = iso_day(t.get("datetime")) or text_date(t.get_text(" ")), "time"
    return {"title": title, "published": published, "published_field": field, "body": body, "url": url}


# --- reading ------------------------------------------------------------------------------------------
def read(domain, site_url, link_texts, pages, fetchers, pick=None, now=None, requests=None, seconds=None):
    """Read the company's newsroom and feeds. pick(items) chooses the items whose pages to read (the
    ones that could be events). Returns {"items", "read", "feeds", "newsrooms", "requests", "seconds",
    "notes", "dated", "oldest", "newest", "timed_out"}."""
    budget = config.NEWSROOM_REQUESTS if requests is None else requests
    deadline = time.monotonic() + (config.NEWSROOM_SECONDS if seconds is None else seconds)
    started = time.monotonic()
    out = {"items": [], "read": [], "feeds": [], "newsrooms": [], "requests": 0, "notes": [], "timed_out": False}
    found = candidates(domain, link_texts, pages)

    def get(url, kinds):
        if out["requests"] >= budget or time.monotonic() > deadline:
            out["timed_out"] = out["timed_out"] or time.monotonic() > deadline
            return None
        out["requests"] += 1
        try:
            text, final = fetchers.get_kind(url, kinds) if hasattr(fetchers, "get_kind") else _get(fetchers, url, kinds)
            return text, final
        except Exception as exc:  # noqa: BLE001 - a missing or blocked page is a note, not a failure
            out["notes"].append(f"{url}: {type(exc).__name__}")
            return None

    items = []

    def take_feed(url):
        got = get(url, ("xml", "rss", "atom"))
        if not got:
            return False
        parsed = parse_feed(got[0], got[1])
        out["read"].append(got[1])
        if parsed:
            out["feeds"].append(got[1])
            items.extend(parsed)
        return bool(parsed)

    rooms = found["newsrooms"] or ([] if found["feeds"] else found["blogs"])
    done = False
    if not found["feeds"] and not rooms:
        out["notes"].append("no newsroom or feed linked: tried the common paths")
        guessed = guesses(site_url)
        done = take_feed(guessed[0])
        rooms = [] if done else guessed[1:]
    for url in found["feeds"][:1]:  # a feed the site links: the most reliable dates
        done = take_feed(url) or done
    for url in rooms[:3]:
        if done and items:
            break
        got = get(url, ("html",))
        if not got:
            continue
        html, final = got
        out["read"].append(final)
        own_feeds = [f for f in feed_links(html, final) if _own(f, domain)]
        listed = parse_listing(html, final, domain)
        if listed:
            out["newsrooms"].append(final)
        if own_feeds and take_feed(own_feeds[0]):
            done = True
            continue
        items.extend(listed)
        done = done or any(i["published"] for i in listed)
    if not items and found["blogs"] and not done:  # a blog only when nothing else
        for url in found["blogs"]:
            got = get(url, ("html",))
            if got:
                out["read"].append(got[1])
                own_feeds = [f for f in feed_links(got[0], got[1]) if _own(f, domain)]
                if not (own_feeds and take_feed(own_feeds[0])):
                    items.extend(parse_listing(got[0], got[1], domain))
    unique, seen = [], set()
    for i in items:
        key = i["url"] or i["title"]
        if key not in seen:
            seen.add(key)
            unique.append(i)
    for item in (pick(unique) if pick else [])[:ARTICLES]:
        got = get(item["url"], ("html",))
        if not got:
            continue
        art = parse_article(got[0], got[1])
        item["body"] = art["body"]
        item["article_title"] = art["title"]
        if art["published"]:
            if item.get("published") and item["published"] != art["published"]:
                item["listing_published"] = item["published"]
            item["published"], item["published_field"] = art["published"], f"article {art['published_field']}"
        settle(item)
    out["items"] = unique
    dated = sorted(i["published"] for i in unique if i["published"])
    out.update(dated=len(dated), oldest=dated[0] if dated else None, newest=dated[-1] if dated else None,
               seconds=round(time.monotonic() - started, 2))
    return out


def _get(fetchers, url, kinds):
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in fetchers.by_origin:
        fetchers.by_origin[origin] = fetchers.factory(origin)
    return fetchers.by_origin[origin].get(url, kinds=kinds)
