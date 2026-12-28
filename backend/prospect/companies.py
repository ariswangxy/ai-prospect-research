"""Company identity (engine 4): one record per company, its verified domain, its other names and
domains, and the matches that aren't certain enough to act on.

Rules (D-022):
  - The canonical id is the website's host without "www." (what research already keys on). A
    domain is "verified" once the site's own title or text names the company.
  - A host that redirects to another site is recorded as an alias domain of that site's company,
    because the site itself said so. A name is an alias only when the company's own page names it.
  - Nothing is merged on a name alone. The same name on another domain, a subdomain of a known
    company's domain, or a parent company named in text are kept as identity matches (pending) until
    confirmed. Confirming a "same company" match merges the records: the merged one stays, pointing
    at the survivor (status merged, merged_into), and its aliases and facts move.
  - A subsidiary stays its own company. It gets parent_id only when its page names the parent and
    links to the parent's site; otherwise the parent is a pending match.

Generic: nothing here is about one company, industry or seller.
"""

import hashlib
import re
import time

from prospect.safety import domain_of

# Suffixes registered under a second level ("acme.co.uk"): a company's domain is the label before.
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "ac", "edu", "ltd", "plc", "nhs", "ne", "or", "go"}
_CORPORATE = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|llc|l\.l\.c|ltd|limited|plc|gmbh|ag|sa|"
                        r"s\.a|bv|b\.v|nv|pty|pte|holdings?|group|the)\b\.?", re.I)


def canonical(url_or_domain):
    """'https://WWW.Acme.com/about' -> 'acme.com'. '' for nothing usable."""
    value = (url_or_domain or "").strip()
    if not value:
        return ""
    return domain_of(value if "://" in value else f"https://{value}").rstrip(".")


def registrable(domain):
    """The registrable part of a host: 'shop.acme.com' -> 'acme.com', 'a.acme.co.uk' -> 'acme.co.uk'."""
    labels = canonical(domain).split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def normal_name(name):
    """A name for matching: lower case, without corporate words and punctuation."""
    text = _CORPORATE.sub(" ", (name or "").lower().replace("&", " and "))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _now(now):
    return time.time() if now is None else now


def _match_id(company_id, kind, candidate):
    return hashlib.sha256(f"{company_id}|{kind}|{candidate}".encode()).hexdigest()[:16]


def get(store, company_id):
    """The company, following merges to the survivor, or None."""
    seen = set()
    row = store.row("companies", id=company_id)
    while row and row["status"] == "merged" and row["merged_into"] and row["id"] not in seen:
        seen.add(row["id"])
        row = store.row("companies", id=row["merged_into"])
    return row


def lookup(store, url_or_domain):
    """The company a domain belongs to (its own, or as an alias), or None."""
    domain = canonical(url_or_domain)
    if not domain:
        return None
    alias = store.row("company_aliases", kind="domain", value=domain)
    return get(store, alias["company_id"] if alias else domain)


def resolve(store, url_or_domain, name=None, final_url=None, name_verified=False, source="research", now=None):
    """The company for a domain, created if new: its id. Duplicates are prevented by the canonical
    domain and the alias table; uncertain matches are recorded, never merged.
    final_url: where the site's homepage ended up (redirects). name_verified: the site's own page
    names the company (prospect.discovery.name_on_page)."""
    now = _now(now)
    asked = canonical(url_or_domain)
    landed = canonical(final_url) if final_url else asked
    if not asked:
        raise ValueError("no domain")
    company = lookup(store, landed)
    if company is None:
        company = {"id": landed, "name": name, "website": f"https://{landed}", "status": "active",
                   "merged_into": None, "parent_id": None, "domain_verified": 1 if name_verified else 0,
                   "first_seen_at": now, "updated_at": now, "data": {}}
        store.put_row("companies", company)
        _note_lookalikes(store, company, now)
    if landed != asked and not lookup(store, asked):
        # The site itself sent the request there: the asked domain is the same company's.
        store.add_row("company_aliases", {"kind": "domain", "value": asked, "company_id": company["id"],
                                          "source": "redirect", "first_seen_at": now})
    changes = {}
    if name and not company["name"]:
        changes["name"] = name  # shown; an alias only once the site names it
    if name and name_verified and normal_name(name):
        if not company["domain_verified"]:
            changes["domain_verified"] = 1
        store.add_row("company_aliases", {"kind": "name", "value": normal_name(name), "company_id": company["id"],
                                          "source": source, "first_seen_at": now})
        _note_same_name(store, company["id"], normal_name(name), now)
    if changes:
        store.update_rows("companies", {"id": company["id"]}, **changes, updated_at=now)
    return company["id"]


def _note_lookalikes(store, company, now):
    """A new company whose domain is a subdomain of a known company's, or the reverse: pending."""
    base = registrable(company["id"])
    for other in store.rows("companies", where=("(id = ? OR id LIKE ?)", [base, f"%.{base}"]), status="active"):
        if other["id"] != company["id"] and registrable(other["id"]) == base:
            add_match(store, company["id"], "subdomain_of_known", other["id"],
                      {"reason": f"{company['id']} and {other['id']} share the domain {base}"}, now)


def _note_same_name(store, company_id, name, now):
    """Another company with this name: a pending match (names are never enough to merge)."""
    alias = store.row("company_aliases", kind="name", value=name)
    if alias and alias["company_id"] != company_id and get(store, alias["company_id"]):
        other = get(store, alias["company_id"])["id"]
        if other != company_id:
            add_match(store, company_id, "same_name_other_domain", other,
                      {"reason": f"both are named '{name}'"}, now)


def add_match(store, company_id, kind, candidate, evidence, now=None):
    """Record an uncertain identity match (pending) once."""
    store.add_row("identity_matches", {"id": _match_id(company_id, kind, candidate), "company_id": company_id,
                                       "kind": kind, "candidate": candidate, "status": "pending",
                                       "evidence": evidence, "created_at": _now(now), "resolved_at": None})


def matches(store, company_id=None, status="pending"):
    kw = {"status": status} if status else {}
    if company_id:
        kw["company_id"] = company_id
    return store.rows("identity_matches", order="created_at", **kw)


def reject_match(store, match_id, now=None):
    store.update_rows("identity_matches", {"id": match_id}, status="rejected", resolved_at=_now(now))


def confirm_match(store, match_id, parent_domain=None, now=None):
    """Act on a match someone confirmed: merge for a same-company match; for a named parent, link the
    parent's domain (parent_domain, which the confirmer supplies)."""
    m = store.row("identity_matches", id=match_id)
    if not m:
        raise KeyError(match_id)
    if m["kind"] == "parent_named":
        if not parent_domain:
            raise ValueError("a parent needs its domain")
        set_parent(store, m["company_id"], parent_domain, m["evidence"], now)
    else:
        merge(store, m["company_id"], m["candidate"], now)
    store.update_rows("identity_matches", {"id": match_id}, status="confirmed", resolved_at=_now(now))


def merge(store, from_id, into_id, now=None):
    """from_id becomes part of into_id: its domain an alias, its aliases, sources and facts moved.
    The merged record stays (status merged, merged_into) so old references still resolve."""
    now = _now(now)
    a, b = get(store, from_id), get(store, into_id)
    if not a or not b or a["id"] == b["id"]:
        return b["id"] if b else None
    for table in ("company_aliases", "sources", "observations", "identity_matches"):
        store.update_rows(table, {"company_id": a["id"]}, company_id=b["id"])
    store.add_row("company_aliases", {"kind": "domain", "value": a["id"], "company_id": b["id"],
                                      "source": "merge", "first_seen_at": now})
    store.update_rows("companies", {"id": a["id"]}, status="merged", merged_into=b["id"], updated_at=now)
    store.update_rows("companies", {"id": b["id"]}, updated_at=now)
    return b["id"]


def set_parent(store, child_id, parent_domain, evidence=None, now=None):
    """Link a subsidiary to its parent company (kept as two companies)."""
    now = _now(now)
    parent = resolve(store, parent_domain, source="parent", now=now)
    store.update_rows("companies", {"id": get(store, child_id)["id"]}, parent_id=parent, updated_at=now)
    return parent


def note_parent(store, company_id, parent_name, linked_domains, quote, source_url, now=None):
    """A page names a parent company ("a subsidiary of X"). Linked when one of the page's links goes to
    a site whose domain carries the parent's name; otherwise a pending match."""
    name = normal_name(parent_name)
    words = [w for w in name.split() if len(w) > 2]
    own = registrable(company_id).split(".")[0]
    company = get(store, company_id) or {}
    if not words or all(w in own for w in words) or name == normal_name(company.get("name")):
        return None  # its own name ("part of the Acme family" on acme.com): no parent
    for domain in linked_domains:
        label = registrable(domain).split(".")[0]
        if words and all(w in label for w in words[:2]) and registrable(domain) != registrable(company_id):
            return set_parent(store, company_id, registrable(domain), {"quote": quote, "source_url": source_url}, now)
    add_match(store, company_id, "parent_named", parent_name,
              {"quote": quote, "source_url": source_url, "reason": "the parent's site isn't linked from the page"}, now)
    return None
