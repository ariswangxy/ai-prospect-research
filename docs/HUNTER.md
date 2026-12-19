# Optional Hunter work-email lookup

Holders of `LIVE_ACCESS_CODE` can ask Hunter.io for a contact's work email, one contact at a
time and only when they click. Everyone with the code has the same rights: treat it as the
owner's password. Visitors never see the feature or its results.

## Setup

Set these on the backend service (Vercel → Project Settings → Environment Variables, or `backend/.env`):

| Variable | Required | Purpose |
|---|---|---|
| `HUNTER_API_KEY` | yes | Your Hunter API key. Server-side only: never a `NEXT_PUBLIC_` variable, never in the repo. Remove it to hide the feature and its cached results |
| `LIVE_ACCESS_CODE` | yes | A long random code. Only requests that send it (`X-Access-Code`) can use Hunter |
| `DATABASE_URL` | yes on Vercel | Shared Postgres (Neon). On Vercel the feature stays off without it, because a per-instance SQLite file could not hold the cache or the monthly count |
| `HUNTER_MONTHLY_REQUESTS` | no (default 10) | Fresh Hunter requests per UTC calendar month, per database. Misses and errors count. `0` (or a value that isn't a number) blocks fresh requests; cached results still show |

Redeploy after changing them. Use a dedicated key on a free Hunter plan if you want no paid
usage at all. The counter is this app's own, not Hunter's invoice: other apps, other databases
and the Hunter dashboard aren't counted.

## Using it

In a live run (never the sample), open People and select a contact. The Work email section has
one action:

- **Verify with Hunter**, for a published address at the company's own domain. Calls
  [Email Verifier](https://hunter.io/api-documentation/v2#email-verifier) with the address only.
- **Find email with Hunter**, when nothing is published. Calls
  [Email Finder (Found)](https://hunter.io/api-documentation/v2#email-finder), which returns only
  addresses Hunter has seen on a public page, never ones inferred from a name pattern. Sends the
  name and company domain.

Each click makes at most one request. Opening People, opening a contact, reloading, exporting and
Find contacts make none, and nothing retries automatically.

**What counts as a result.** A found address is used only if it is at the company's domain, its
provenance is `found`, it has an http(s) source link, and Hunter's first and last name match the
contact's (a middle name may differ). Otherwise the panel says what happened ("No sourced work
email found", "Found only for a different name") and no address is shown.

**Statuses.** Hunter's `valid` → *Verified*; `accept_all` → *Catch-all*; `invalid` → *Invalid*
(a published address is kept but marked *Invalid*; an invalid found address is never shown);
anything else → *Unverified*. Verified is Hunter's assessment, not a delivery guarantee. A found
address keeps its source link and shows *Hunter* as its provider; a verified published address
keeps the page it was published on, with "Hunter · Catch-all" (etc.) beneath.

**Caching and duplicates.** Results are cached for 7 days per person (company domain, name and
published address), so the same person in another segment or run is not looked up again. A lookup
claims its slot and its monthly count in one transaction, so a double click or two servers at
once make one request; the other gets "Lookup pending" or the cached answer. A failed request
holds the slot for 60 seconds, so retrying immediately cannot spend twice. Expired rows are
deleted on later lookups.

**Errors.** Plain messages, never Hunter's own text: monthly limit reached (ours or Hunter's),
Hunter rate limiting, a rejected key, Hunter still verifying (try again in a minute), Hunter
unavailable. If the person has asked Hunter not to process their data (451), that is recorded
and shown, and not asked again.

**Privacy.** Results are an owner-only overlay. They are never written into runs, sessions, the
agent's context, the public `contacts.csv` or anything a shared link shows. The owner's Export CSV
in People uses `GET /api/runs/{id}/hunter.csv` (code required, `Cache-Control: no-store`) and adds a
*Hunter check* column.

## Endpoints

All need the code and return 403 otherwise, and for the sample run.

| Endpoint | Purpose |
|---|---|
| `GET /api/config` → `hunter_enabled` | Whether this request may use Hunter |
| `GET /api/runs/{id}/hunter` | The run's contacts with cached Hunter results laid over them (no Hunter call) |
| `POST /api/runs/{id}/hunter/{contact_id}` | One lookup for one stored contact; the server takes name, domain and email from the run, never from the request |
| `GET /api/runs/{id}/hunter.csv?ids=…` | The People CSV with Hunter results and a *Hunter check* column |

## Testing without spending

- `cd backend && pytest tests/test_hunter.py`: transport mocked (no network). Covers the finder and
  verifier rules, statuses, caching and expiry, per-person reuse, the monthly cap across parallel
  workers, double clicks, provider errors, authorization, the sample, and both CSVs. Set
  `TEST_DATABASE_URL` to run them on Postgres too.
- `e2e/hunter_ui.py`: the browser flow against `MOCK_HUNTER=1 e2e/mock_backend.py`, where Hunter
  is faked (cap 2): an owner finds and verifies, reloads and exports; a visitor opening the same
  link sees nothing of it; on a phone a cached person is reused and the cap shows its message.

To try the real thing once deployed: open `https://…/#access=CODE`, run a live search, Find
contacts, open a contact without a published email and click **Find email with Hunter**. That is
one Hunter request (a credit only if an address is found). Leave `HUNTER_MONTHLY_REQUESTS` low.
