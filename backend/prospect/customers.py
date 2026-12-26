"""Customer evidence on a seller's own pages: which organisations it names, and how.

A seller shows its customers in ways a page's plain text loses or buries:
  - logos: images whose alt text, title or label names an organisation, often under a heading
    ("Trusted by 3,000 firms", "Deployed with our partners") or with wording of their own
    ("Logo of X, an Acme partner"). The page text keeps none of it;
  - testimonials, attributed "Name, Title at Company";
  - case studies and success stories: links whose address or text says so, and posts about an
    organisation the page names.

page_mentions(soup, url, text) lists them without any AI, for read_website to show next to the
page and for save_seller to check customer records against. A mention only says where a name
appears. A logo or a link is never proof that the organisation is a customer: save_seller keeps
"customer" only when a quoted passage or a testimonial says so, and keeps the rest as partners or
as names shown without a stated relationship.

match() tells whether a company found later is one of the organisations the seller named. Nothing
here knows about any particular company or industry.
"""

import re
from urllib.parse import urljoin, urlparse

MAX_MENTIONS = 40          # per page
MAX_NAME_WORDS = 6

# Images that aren't an organisation's logo: decoration, people, icons, the site's own furniture.
_NOT_A_NAME = re.compile(
    r"\b(icon|illustration|arrow|photo|image|picture|avatar|headshot|portrait|background|banner|screenshot|"
    r"hero|graphic|placeholder|thumbnail|play|video|button|chevron|close|menu|badge|award|rating|star|"
    r"diagram|chart|map|flag|homepage|home)s?\b", re.I)
# "Go to Acme use case", "Read Acme's story": an image linking to a customer's story.
_STORY_LABEL = re.compile(r"^(go to|read|see|view|open|watch)\s+|\s*('s)?\s+(use case|case study|customer story|"
                          r"success story|story)$", re.I)
# "Yolanda O.": a person's first name and initial, not an organisation.
_PERSON = re.compile(r"^[A-Z][a-z]+(?: [A-Z][a-z]+)*(?: [A-Z]\.?)+$")
_GENERIC_LINK = re.compile(r"^(read|learn|see|view|find out|discover|explore)( more| the story| story| case study)?\W*$|^more$",
                           re.I)
MAX_STORIES = 15
_MINOR = {"&", "and", "of", "the", "for", "de", "la", "y", "et", "und"}
_SOCIAL = {"facebook", "instagram", "linkedin", "twitter", "x", "youtube", "tiktok", "reddit", "github",
           "discord", "slack", "wechat", "weibo", "medium", "threads", "pinterest", "whatsapp", "telegram",
           "app store", "google play", "apple", "android"}
_LOGO_WORDS = re.compile(r"^(the\s+)?(logo|logotype|wordmark|brand\s*mark)\s+(of|for)\s+|^(logo|logotype)\s*[:\-–]\s*"
                         r"|\s*[\-–:|]?\s*\b(logo|logotype|wordmark|brand\s*mark)\b\.?$", re.I)
# A placeholder alt such as "Partner 3" or "Customer logo 12" names nobody.
_NUMBERED = re.compile(r"^\D{0,30}?\s*\d{1,3}$")
# Words that say an organisation is a partner, in a few languages (generic, not about anyone).
PARTNER_WORDS = re.compile(r"partner|合作伙伴|合作夥伴|パートナー|partenaire|socio|parceir|partnerschaft", re.I)
# Headings over a logo wall that say how those organisations relate to the site: they back it
# ("Backed by", "Our investors") or wrote about it ("As seen in", "Press"). Neither is a buyer.
INVESTOR_WORDS = re.compile(r"\binvest(or|ors|ed)\b|\bbacked\b|\bbackers?\b|\bfunded\b|\bfunding\b|"
                            r"投资|投資|investisseur|inversor|investidor|investoren|geldgeber", re.I)
PRESS_WORDS = re.compile(r"\bpress\b|\bas seen\b|\bfeatured\b|\bin the news\b|\bnews\b|\bmedia\b|"
                         r"\bcoverage\b|报道|媒体|presse|prensa|imprensa", re.I)

# Job titles in a testimonial's attribution ("Head of Marketing at Acme").
_ROLE = (r"(?:chief|head|vp|svp|evp|vice president|director|manager|lead|founder|co-founder|cofounder|owner|"
         r"president|officer|partner|principal|ceo|cto|cfo|cmo|coo|cro|cio|ciso|cpo|engineer|architect|"
         r"marketer|strategist|specialist|advisor|adviser|planner|operator|administrator|dean|chef|"
         r"general manager|gm)\b")
_ROLE_RE = re.compile(_ROLE, re.I)
_ORG = r"(?P<org>[A-Z0-9][\w&.'’()\- ]{0,48}?)"
_ATTRIBUTION = [
    # "Head of Marketing at Acme", "CEO @ Acme" (the person's name on the line before)
    re.compile(r"^(?:[-–—]\s*)?(?P<title>[^,|•·]{2,60}?)\s+(?:at|@)\s+" + _ORG + r"\.?$"),
    # "Jane Doe, Head of Marketing, Acme" or "— Jane Doe, CEO at Acme"
    re.compile(r"^(?:[-–—]\s*)?(?P<person>[A-Z][\w'’.\-]+(?:\s+[A-Z][\w'’.\-]+){0,3}),\s*(?P<title>[^,|]{2,60}?)"
               r"(?:,\s*|\s+(?:at|@)\s+)" + _ORG + r"\.?$"),
]
# A line that is a person's name: two to four capitalised words ("Jane Doe").
_NAME_LINE = re.compile(r"^[A-Z][\w'’.\-]+(?:\s+[A-Z][\w'’.\-]+){1,3}$")
# "Previously VP at Acme": a past role (a team member's former employer), not a testimonial.
_PAST = re.compile(r"^(?:[-–—]\s*)?(?:[A-Z][\w'’.\-]+(?:\s+[A-Z][\w'’.\-]+){0,3},\s*)?"
                   r"(previously|formerly|former|ex-|ex |prior|past|alumn|before)", re.I)
# Pages and links that tell customers' stories.
STORY_PATH = re.compile(r"customer|case-?stud|success|client-?stor|testimonial|/stories?(/|$)|/clients?(/|$)|"
                        r"/references?(/|$)|/results?(/|$)", re.I)
STORY_TEXT = re.compile(r"case stud|success stor|customer stor|client stor|read (the )?story|testimonial", re.I)
_POST_PATH = re.compile(r"/(blog|news|stories|insights|resources|press)/", re.I)


def _fold(text):
    return " ".join(re.findall(r"[a-z0-9\u00c0-\u024f\u3040-\u30ff\u3400-\u9fff]+", (text or "").lower()))


SUFFIXES = {"inc", "ltd", "llc", "co", "corp", "corporation", "company", "the", "plc", "gmbh", "sa", "ag",
            "limited", "group", "holdings", "technologies", "technology", "labs", "hq"}


def key(name):
    """A name reduced for comparison: 'Acme, Inc.' and 'ACME' -> 'acme'."""
    words = [w for w in _fold(name).split() if w not in SUFFIXES]
    return "".join(words) or "".join(_fold(name).split())


def contains(text, name):
    """The text names the organisation as whole words, ignoring case and punctuation: 'Rox' in
    'Rox doubles pipeline' or the address 'rox-doubles-pipeline', never in 'approximately'. A
    two-script name counts by either part."""
    folded = _fold(text)
    for part in {_fold(name), " ".join(_LATIN.findall(_fold(name)))} - {""}:
        if len(part.replace(" ", "")) >= 2 and re.search(r"(?<![^\W_])" + re.escape(part) + r"(?![^\W_])", folded):
            return True
    return False


def clean_name(label):
    """The organisation an image label names, or None: 'Logo of Acme, an X partner.' -> 'Acme'."""
    text = " ".join((label or "").split()).strip(" .")
    if not text:
        return None
    for _ in range(2):
        text = _LOGO_WORDS.sub("", text).strip(" .,-–:|")
    name = re.split(r",| - | – | \| ", text, maxsplit=1)[0].strip(" .")
    if not name or len(name) > 60 or len(name.split()) > MAX_NAME_WORDS or _NOT_A_NAME.search(name):
        return None
    if _NUMBERED.match(name) or (set(re.split(r"\W+", name.lower())) & _SOCIAL and len(name.split()) <= 3) or not re.search(r"[^\W\d_]", name) or _PERSON.match(name):
        return None
    if sum(w[:1].islower() for w in name.split()[1:] if w.lower() not in _MINOR) >= 2:
        return None  # "Short-term temporary workers": a phrase, not a name
    return name


def _context(el):
    """The heading above an element: 'Trusted by 3,000 firms'."""
    heading = el.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
    return " ".join(heading.get_text(" ", strip=True).split())[:100] if heading else None


def _in_furniture(el):
    return any(p.name in ("nav", "header", "footer") for p in el.parents)


def _linked_host(el, base_url):
    a = el.find_parent("a", href=True)
    if not a:
        return None
    url = urljoin(base_url + "/", a["href"])
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    own = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    return host if url.startswith("http") and host and host != own and not host.endswith("." + own) else None


def _own_names(base_url, soup):
    from prospect.website import site_root
    host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    root = site_root(host) or host
    names = {key(root.split(".")[0]), key(root)} if root else set()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    first = re.split(r"[|\-–—:·]", title)[0].strip()
    if first and len(first.split()) <= 3:
        names.add(key(first))
    return names - {""}


def _own(name, own, label=""):
    """The site's own name ('Acme', 'Acme.com', its 'Acme logomark'), not another organisation's."""
    if key(name) in own:
        return True
    words = _fold(name).split()
    return len(words) >= 2 and key(words[0]) in own and _fold(label or name).split()[-1] in _OWN_MARKS


_OWN_MARKS = {"logo", "logomark", "logotype", "wordmark", "mark", "icon", "symbol"}


def relation_heading(context):
    """What a logo wall's heading says the organisations are: 'investor', 'press', 'partner' or None."""
    if not context:
        return None
    if INVESTOR_WORDS.search(context):
        return "investor"
    if PRESS_WORDS.search(context):
        return "press"
    return "partner" if PARTNER_WORDS.search(context) else None


def says_partner(label, name):
    """The label calls the organisation a partner outside its own name: 'Logo of Acme, an X partner.'
    does; 'Northgate Partners' (a name) doesn't."""
    rest = re.sub(re.escape(name), " ", label or "", count=1, flags=re.I)
    return bool(PARTNER_WORDS.search(rest))


def logos(soup, base_url):
    """Organisations named by images (alt, title, aria-label; an SVG's title), outside the menus."""
    own, out, seen = _own_names(base_url, soup), [], set()
    for el in soup.find_all(["img", "svg", "picture", "div", "span", "a"]):
        if el.name in ("div", "span", "a") and el.get("role") != "img":
            continue
        if _in_furniture(el):
            continue
        if el.name == "svg":
            label = el.get("aria-label") or (el.title.get_text(" ", strip=True) if el.find("title") else None)
        else:
            label = el.get("alt") or el.get("aria-label") or el.get("title")
        a = el.find_parent("a", href=True)
        story = bool(a and STORY_PATH.search(urlparse(urljoin(base_url + "/", a["href"])).path))
        name = clean_name(_STORY_LABEL.sub("", _STORY_LABEL.sub("", label or "")) if story else label)
        if not name or _own(name, own, label) or (name.lower(), (label or "").lower()) in seen:
            continue
        seen.add((name.lower(), (label or "").lower()))
        context = _context(el)
        text = " ".join(label.split())
        if story:
            out.append({"kind": "story", "name": name, "text": text,
                        "url": urljoin(base_url + "/", a["href"]).split("#")[0].split("?")[0].rstrip("/")})
            continue
        heading = relation_heading(context)
        out.append({"kind": "logo", "name": name, "text": text, "context": context,
                    "says_partner": says_partner(text, name),
                    "under_partners": heading == "partner",
                    **({"heading_says": heading} if heading in ("investor", "press") else {}),
                    **({"domain": host} if (host := _linked_host(el, base_url)) else {})})
    return out


def testimonials(text):
    """Attributions in the page text: 'Head of Marketing at Acme' after a person's name."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    out = []
    for i, line in enumerate(lines):
        if len(line) > 120 or _PAST.match(line):
            continue
        for pattern in _ATTRIBUTION:
            m = pattern.match(line)
            if not m or not _ROLE_RE.search(m.group("title")):
                continue
            org = m.group("org").strip(" .")
            if not org or len(org.split()) > MAX_NAME_WORDS or _ROLE_RE.fullmatch(org.lower()):
                break
            person = m.groupdict().get("person") or (lines[i - 1] if i and _NAME_LINE.match(lines[i - 1]) else None)
            out.append({"kind": "testimonial", "name": org,
                        "text": f"{person + ', ' if person else ''}{m.group('title').strip()} at {org}"})
            break
    return out


def stories(soup, base_url, names=()):
    """Links to customers' stories: by address or wording, or posts whose address names an
    organisation the page shows (a blog post about a customer it names)."""
    names = [n for n in names if len(key(n)) >= 3]
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url + "/", a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if not url.startswith("http") or url in seen or url.rstrip("/") == base_url.rstrip("/"):
            continue
        path, text = urlparse(url).path, " ".join(a.get_text(" ", strip=True).split())[:120]
        slug = path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
        names_one = next((n for n in names if contains(slug, n)), None) if _POST_PATH.search(path) else None
        if STORY_PATH.search(path) or STORY_TEXT.search(text) or names_one:
            seen.add(url)
            if not text or _GENERIC_LINK.match(text):  # "Read more": the address says what it is about
                text = path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
            out.append({"kind": "story", "name": names_one, "text": text, "url": url})
    return out[:MAX_STORIES]


def page_mentions(soup, base_url, text_of):
    """(the page's text, its mentions): logos and story links are read from the markup before
    text_of(soup) strips menus and images away, testimonials from the text after. A story link
    whose address names an organisation a testimonial names is about it. MAX_MENTIONS at most."""
    from prospect import config
    found = logos(soup, base_url)
    links = stories(soup, base_url, names_in(found))
    full = text_of(soup)
    said = testimonials(full)
    for link in links:
        if not link.get("name"):
            slug = urlparse(link["url"]).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
            link["name"] = next((n for n in names_in(said) if len(key(n)) >= 3 and contains(slug, n)), None)
    out, seen = [], set()
    for m in found + said + links:
        mark = (m["kind"], m.get("url") or m["text"])
        if mark not in seen and not (m["kind"] == "story" and m.get("name") and _own(m["name"], _own_names(base_url, soup))):
            seen.add(mark)
            out.append(m)
    return full[: config.MAX_CHARS_PER_PAGE], out[:MAX_MENTIONS]


def shown(mention):
    """A mention as the model sees it, in one line."""
    if mention["kind"] == "logo":
        line = f"logo “{mention['text']}”"
        if mention.get("context"):
            line += f" under “{mention['context']}”"
        return line
    if mention["kind"] == "testimonial":
        return f"testimonial by {mention['text']}"
    return f"story link “{mention['text']}” {mention['url']}"


def names_in(mentions):
    return [m["name"] for m in mentions if m.get("name")]


# ---------------------------------------------------------------------------
# Matching a company against the organisations a seller named
# ---------------------------------------------------------------------------

_LATIN = re.compile(r"[a-z0-9\u00c0-\u024f]+")


def variants(name):
    """The keys a name can go by: the whole name, and, for a name written in two scripts
    ('小米 Xiaomi'), each script's part on its own."""
    folded = _fold(name)
    latin = " ".join(_LATIN.findall(folded))
    other = " ".join(w for w in folded.split() if not _LATIN.fullmatch(w))
    return {k for k in (key(name), key(latin), key(other)) if len(k) >= 2}


def match(name, domain, customers):
    """The seller's customer record this company is, or None: the same name (ignoring case,
    punctuation, suffixes such as Inc, and the other script of a two-script name), the domain
    the seller's logo links to, or a domain whose name is that name (acme.com for Acme)."""
    from prospect.website import same_owner, site_name
    keys, site = variants(name or ""), key(site_name(domain or ""))
    for c in customers or []:
        theirs = variants(c.get("name") or "")
        if not theirs:
            continue
        if c.get("domain") and domain and same_owner(c["domain"], domain):
            return c
        if keys & theirs or (len(site) >= 3 and site in theirs):
            return c
    return None
