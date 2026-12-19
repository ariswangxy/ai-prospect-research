"""Optional Hunter.io work-email lookups, for holders of LIVE_ACCESS_CODE only.

One explicit click makes at most one request:
  - a contact with a published company-domain address: Email Verifier checks that address;
  - a contact without one: Email Finder (Found) asks for an address Hunter saw on a public
    page. Inferred (pattern-built) addresses are never requested or shown.

Results are a private overlay. They live in hunter_cache for 7 days, keyed by the person
(domain, name, published address), so the same person in another run or segment is not
looked up twice. They are never written into runs, sessions or the public contacts.csv.
hunter_usage caps fresh requests per UTC month (HUNTER_MONTHLY_REQUESTS, default 10);
misses and errors count too. This sits outside email_waterfall on purpose: the waterfall
runs for every contact during Find contacts and stores its results in shared runs.
"""
import hashlib
import http.client
import json
import os
import re
import time
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException

LEASE_SECONDS = 60  # a claimed lookup blocks duplicates (double clicks, other workers) this long
CACHE_SECONDS = 7 * 86400
OPTED_OUT = "Opted out of lookups"

# Hunter's documented non-200 answers, as (our status, message). Anything else is a 502.
PROVIDER_ERRORS = {
    202: (503, "Hunter is still verifying this address. Try again in a minute."),
    222: (502, "The mail server did not answer Hunter. Try again later."),
    401: (502, "Hunter rejected the API key. Check HUNTER_API_KEY."),
    402: (429, "Hunter usage limit reached."),
    403: (429, "Hunter is rate limiting requests. Try again in a minute."),
    429: (429, "Hunter usage limit reached."),
}


def enabled(request, store):
    from prospect.access import has_access
    return bool(os.getenv("HUNTER_API_KEY", "").strip() and os.getenv("LIVE_ACCESS_CODE", "").strip()
                and (not os.getenv("VERCEL") or store.dialect == "postgres")
                and has_access(request))


def monthly_cap():
    try:
        return int(os.getenv("HUNTER_MONTHLY_REQUESTS", "10"))
    except ValueError:
        return 0  # a typo blocks lookups rather than lifting the cap


def _lookup(path, params, timeout):
    """One GET to Hunter. Returns its data, or None when the person has asked Hunter not
    to process their data (451). Fixed host, key in a header, no redirects or retries,
    and provider error text is never passed on."""
    conn = http.client.HTTPSConnection("api.hunter.io", timeout=timeout)
    try:
        conn.request("GET", "/v2/" + path + "?" + urlencode(params),
                     headers={"X-API-KEY": os.environ["HUNTER_API_KEY"].strip()})
        res = conn.getresponse()
        if res.status == 451:
            return None
        if res.status in PROVIDER_ERRORS:
            raise HTTPException(*PROVIDER_ERRORS[res.status])
        if res.status != 200:
            raise HTTPException(502, "Hunter could not complete the request.")
        payload = json.loads(res.read(512_000))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except (OSError, http.client.HTTPException, ValueError, KeyError):
        raise HTTPException(502, "Hunter unavailable. Existing contact saved.") from None
    finally:
        conn.close()


def _domain(c):
    return (c.get("domain") or "").lower().removeprefix("www.")


def _identity(c):
    """The person, not the run: the same contact found again reuses the cached answer.
    A changed name or published address is a different lookup."""
    name = " ".join(c["name"].casefold().split())
    fields = ["v1", _domain(c), name, (c.get("email") or "").casefold()]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _address(value, domain):
    return isinstance(value, str) and len(value) <= 254 and bool(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+'-]*@" + re.escape(domain), value, re.I))


def _tokens(name):
    return re.sub(r"[.,]", " ", name.casefold()).split()


def _same_person(name, first, last):
    """First and last names must match exactly; a middle name or initial may differ."""
    want, got = _tokens(name), _tokens(f"{first or ''} {last or ''}")
    return len(want) >= 2 and len(got) >= 2 and want[0] == got[0] and want[-1] == got[-1]


def _source(rows):
    for row in rows if isinstance(rows, list) else []:
        url = row.get("uri") if isinstance(row, dict) else None
        if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
            continue
        try:
            parts = urlsplit(url)
            if parts.scheme in ("http", "https") and parts.hostname and not parts.username:
                return url
        except ValueError:
            continue
    return None


def _fetch(c, domain):
    email = c.get("email")
    if email:
        data = _lookup("email-verifier", {"email": email}, timeout=25)  # Hunter answers within 20s or 202
        if data is None:
            return {"hunter_checked": True, "hunter_result": OPTED_OUT}
        if str(data.get("email")).casefold() != email.casefold():
            raise HTTPException(502, "Hunter returned a different address.")
        status = data.get("status")
        result = {}
    else:
        data = _lookup("email-finder/found", {"domain": domain, "full_name": c["name"], "max_duration": 8},
                       timeout=12)
        if data is None:
            return {"hunter_checked": True, "hunter_result": OPTED_OUT}
        email = data.get("email")
        source = _source(data.get("sources"))
        if not (_address(email, domain) and source and data.get("provenance") == "found"):
            return {"hunter_checked": True, "hunter_result": "No sourced work email found"}
        # Never attach a different person's address, even on the right domain.
        if not _same_person(c["name"], data.get("first_name"), data.get("last_name")):
            return {"hunter_checked": True, "hunter_result": "Found only for a different name"}
        verification = data.get("verification")
        status = verification.get("status") if isinstance(verification, dict) else None
        result = {"email": email, "email_provider": "Hunter", "email_source_url": source}
    if not isinstance(status, str):
        status = "unknown"
    if data.get("accept_all") and status != "invalid":
        status = "accept_all"
    label = {"valid": "Verified", "accept_all": "Catch-all", "invalid": "Invalid"}.get(status, "Unverified")
    if label == "Invalid":
        # Keep a published address, marked Invalid. Never show an invalid new suggestion.
        if c.get("email"):
            return {"email_status": "Invalid", "hunter_checked": True, "hunter_result": "Invalid"}
        return {"hunter_checked": True, "hunter_result": "No valid work email found"}
    return {**result, "email_status": label, "hunter_checked": True, "hunter_result": label}


def enrich(store, c):
    domain = _domain(c)
    if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", domain):
        raise HTTPException(422, "A company domain is required.")
    if c.get("email") and not _address(c["email"], domain):
        raise HTTPException(422, "Only company-domain addresses can be verified.")
    if not c.get("email") and len(c["name"].split()) < 2:
        raise HTTPException(422, "A full name is required.")
    cap = monthly_cap()
    key = _identity(c)
    now = int(time.time())
    month = time.strftime("%Y-%m", time.gmtime(now))
    # Claim the lookup and reserve one request in a single transaction, across workers.
    # Any error below rolls both back.
    with store._db() as db:
        claimed = db.execute(
            "INSERT INTO hunter_cache (fingerprint, expires, result) VALUES (?, ?, NULL) "
            "ON CONFLICT (fingerprint) DO UPDATE SET expires=excluded.expires, result=NULL "
            "WHERE hunter_cache.expires <= ? RETURNING fingerprint", (key, now + LEASE_SECONDS, now)).fetchone()
        if not claimed:
            row = db.execute("SELECT result FROM hunter_cache WHERE fingerprint=?", (key,)).fetchone()
            if row and row["result"]:
                return json.loads(row["result"])
            raise HTTPException(409, "Lookup pending. Try again in a minute.")
        if cap <= 0 or not db.execute(
                "INSERT INTO hunter_usage (period, n) VALUES (?, 1) ON CONFLICT (period) "
                "DO UPDATE SET n=hunter_usage.n+1 WHERE hunter_usage.n < ? RETURNING n",
                (month, cap)).fetchone():
            raise HTTPException(429, "Monthly Hunter request limit reached.")
        db.execute("DELETE FROM hunter_cache WHERE expires <= ?", (now,))
    # The request is counted even if it fails. Until the lease ends, retries get a 409
    # instead of a second paid call.
    result = _fetch(c, domain)
    with store._db() as db:
        db.execute("UPDATE hunter_cache SET result=?, expires=? WHERE fingerprint=? AND expires=?",
                   (json.dumps(result), now + CACHE_SECONDS, key, now + LEASE_SECONDS))
    return result


def private_contacts(store, contacts):
    """The contacts with any unexpired Hunter results laid over them."""
    keys = [_identity(c) for c in contacts]
    found = {}
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        with store._db() as db:
            rows = db.execute(
                f"SELECT fingerprint, result FROM hunter_cache WHERE fingerprint IN ({', '.join('?' * len(chunk))}) "
                "AND expires>? AND result IS NOT NULL", (*chunk, int(time.time()))).fetchall()
        found.update({r["fingerprint"]: json.loads(r["result"]) for r in rows})
    return [{**c, **found.get(k, {})} for c, k in zip(contacts, keys)]
