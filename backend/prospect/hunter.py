"""Optional, explicit email enrichment. Never insert private emails into shared runs."""
import hashlib
import http.client
import json
import os
import re
import time
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException


def enabled(request, store):
    from prospect.access import has_access
    return bool(os.getenv("HUNTER_API_KEY", "").strip() and os.getenv("LIVE_ACCESS_CODE", "").strip()
                and (not os.getenv("VERCEL") or store.dialect == "postgres")
                and has_access(request))


def _lookup(path, params):
    # Fixed host, no redirects, retries, query-string credentials or raw error logging.
    conn = http.client.HTTPSConnection("api.hunter.io", timeout=12)
    try:
        conn.request("GET", "/v2/" + path + "?" + urlencode(params),
                     headers={"X-API-KEY": os.environ["HUNTER_API_KEY"].strip()})
        res = conn.getresponse()
        if res.status in (402, 429):
            raise HTTPException(429, "Hunter usage limit reached.")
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


def _identity(run_id, c):
    fields = [run_id, c["id"], c["name"], c["domain"], c.get("email")]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _address(value, domain):
    return isinstance(value, str) and len(value) <= 254 and bool(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+'-]*@" + re.escape(domain), value, re.I))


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
        data = _lookup("email-verifier", {"email": email})
        if str(data.get("email")).casefold() != email.casefold():
            raise HTTPException(502, "Hunter returned a different address.")
        status = data.get("status")
        result = {}
    else:
        data = _lookup("email-finder/found", {"domain": domain, "full_name": c["name"], "max_duration": 8})
        email = data.get("email")
        source = _source(data.get("sources"))
        if not (_address(email, domain) and source and data.get("provenance") == "found"):
            return {"hunter_checked": True, "hunter_result": "No sourced work email found"}
        # Never attach a different person's address, even on the right domain.
        name = " ".join(str(data.get(k) or "").strip() for k in ("first_name", "last_name"))
        if name.casefold().split() != c["name"].casefold().split():
            return {"hunter_checked": True, "hunter_result": "Name mismatch"}
        verification = data.get("verification")
        status = verification.get("status") if isinstance(verification, dict) else None
        result = {"email": email, "email_provider": "Hunter", "email_source_url": source}
    if not isinstance(status, str):
        status = "unknown"
    if data.get("accept_all") and status != "invalid":
        status = "accept_all"
    label = {"valid": "Verified", "accept_all": "Catch-all", "invalid": "Invalid"}.get(status, "Unverified")
    if label == "Invalid":
        # Keep an original published address with a warning. Suppress invalid new suggestions.
        result = {"email_status": "Invalid"} if c.get("email") else {}
    else:
        result["email_status"] = label
    return {**result, "hunter_checked": True, "hunter_result": label}


def enrich(store, run_id, c):
    domain = c["domain"].lower().removeprefix("www.")
    if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", domain):
        raise HTTPException(422, "A company domain is required.")
    if c.get("email") and not _address(c["email"], domain):
        raise HTTPException(422, "Only company-domain addresses can be verified.")
    if not c.get("email") and len(c["name"].split()) < 2:
        raise HTTPException(422, "A full name is required.")
    try:
        cap = int(os.getenv("HUNTER_MONTHLY_REQUESTS", "10"))
    except ValueError:
        cap = 0
    key = _identity(run_id, c)
    now = int(time.time())
    month = time.strftime("%Y-%m", time.gmtime(now))
    # Claim the lookup and reserve one API request in a single transaction, across workers.
    with store._db() as db:
        claimed = db.execute(
            "INSERT INTO hunter_cache (fingerprint, run_id, expires, result) VALUES (?, ?, ?, NULL) "
            "ON CONFLICT (fingerprint) DO UPDATE SET expires=excluded.expires, result=NULL "
            "WHERE hunter_cache.expires <= ? RETURNING fingerprint", (key, run_id, now+60, now)).fetchone()
        if not claimed:
            row = db.execute("SELECT result FROM hunter_cache WHERE fingerprint=?", (key,)).fetchone()
            if row and row["result"]:
                return json.loads(row["result"])
            raise HTTPException(409, "Lookup pending. Retry in a minute.")
        if cap <= 0 or not db.execute(
                "INSERT INTO hunter_usage (period, n) VALUES (?, 1) ON CONFLICT (period) "
                "DO UPDATE SET n=hunter_usage.n+1 WHERE hunter_usage.n < ? RETURNING n",
                (month, cap)).fetchone():
            raise HTTPException(429, "Monthly Hunter request limit reached.")
        db.execute("DELETE FROM hunter_cache WHERE expires <= ?", (now,))
    # Even unsuccessful provider calls count. A short lease prevents duplicate retries.
    result = _fetch(c, domain)
    with store._db() as db:
        db.execute("UPDATE hunter_cache SET result=?, expires=? WHERE fingerprint=? AND expires=?",
                   (json.dumps(result), now+7*86400, key, now+60))
    return result


def private_contacts(store, run_id, contacts):
    with store._db() as db:
        rows = db.execute("SELECT fingerprint, result FROM hunter_cache WHERE run_id=? "
                          "AND expires>? AND result IS NOT NULL", (run_id, int(time.time()))).fetchall()
    found = {r["fingerprint"]: json.loads(r["result"]) for r in rows}
    return [{**c, **found.get(_identity(run_id, c), {})} for c in contacts]
