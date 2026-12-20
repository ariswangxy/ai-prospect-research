# Optional Hunter work-email lookup

Holders of `LIVE_ACCESS_CODE` get Hunter.io work-email lookups: automatically after their own
contact searches, for people with no published address, and on click in the contact panel.
Everyone with the code has the same rights: treat it as the owner's password. Visitors never see
the feature or its results.

## Setup

Set these on the backend service (Vercel → Project Settings → Environment Variables, or `backend/.env`):

| Variable | Required | Purpose |
|---|---|---|
| `HUNTER_API_KEY` | yes | Your Hunter API key. Server-side only: never a `NEXT_PUBLIC_` variable, never in the repo. Remove it to hide the feature and its cached results |
| `LIVE_ACCESS_CODE` | yes | A long random code. Only requests that send it (`X-Access-Code`) can use Hunter |
| `DATABASE_URL` | yes on Vercel | Shared Postgres (Neon). On Vercel the feature stays off without it, because a per-instance SQLite file could not hold the cache or the monthly count |
| `HUNTER_MONTHLY_REQUESTS` | no (default 10) | Fresh Hunter requests per UTC calendar month, per database, automatic and manual together. Misses and errors count. `0` (or a value that isn't a number) blocks fresh requests; cached results still show |
| `HUNTER_AUTO_ENRICH` | no (default on) | `0`/`off` turns the automatic pass off; the contact panel's buttons still work |
| `HUNTER_AUTO_MAX_PER_SEARCH` | no (default 5) | Lookups one automatic pass may start, so one search can't use the whole month. The rest stay available on click |

Redeploy after changing them. Use a dedicated key on a free Hunter plan if you want no paid
usage at all. The counter is this app's own, not Hunter's invoice: other apps, other databases
and the Hunter dashboard aren't counted.

## Automatic lookups after a contact search

When a contact search an owner started finishes, by message (*"Find their CTOs"*) or with the
**Find contacts** button, and once the reply is in, the browser asks for one automatic pass
(`POST /api/runs/{id}/hunter/auto`):

- **Who:** that search's contacts with no published address, a full name and no cached answer.
  Decision-makers first, then influencers, each by relevance; at most `HUNTER_AUTO_MAX_PER_SEARCH`.
- **What:** Email Finder (Found) only, through the same lookup as a click: the 7-day cache, the
  claim against duplicates, the monthly count and every rule below apply. Published addresses are
  never verified or replaced automatically; that stays a click. No AI calls.
- **Once:** one pass per search, recorded in `hunter_auto`, so a reload or a second tab can't
  repeat it. Opening a session, switching segments and reloading never start one.
- **Stops** at the monthly limit or Hunter's first failure, and never retries on its own. Reaching
  the limit is not a failure: those contacts show *Unavailable · Monthly limit reached*, apart
  from *Not found* (Hunter answered, no sourced address). After a failure the contact panel says
  why ("Automatic lookup failed: …") and keeps **Find email with Hunter**.
- **Retry skipped** (People, owners only) runs the same pass over every contact in the segment
  Hunter has no answer for yet: skipped for the limit, a failure or the per-search cap. Answers
  already cached, found or not, are never requested again. The per-pass cap
  (`HUNTER_AUTO_MAX_PER_SEARCH`) and the monthly limit apply; it shows while the limit has room.
- **Shows** progress ("Finding work emails with Hunter · 2 of 4") in the conversation and above
  the People table, each address in the table as it arrives, and then a summary ("Hunter found 2
  work emails (1 verified). 1 person has no address Hunter could source."). The summary is a note
  in this browser only: the agent, the saved conversation and shared links never get it. The
  agent's own reply and the search's summary keep counting published addresses only.

## Lookups on click

In a live run (never the sample), open People and select a contact. The Work email section has
one action:

- **Verify with Hunter**, for a published address at the company's own domain. Calls
  [Email Verifier](https://hunter.io/api-documentation/v2#email-verifier) with the address only.
- **Find email with Hunter**, when nothing is published. Calls
  [Email Finder (Found)](https://hunter.io/api-documentation/v2#email-finder), which returns only
  addresses Hunter has seen on a public page, never ones inferred from a name pattern. Sends the
  name and company domain.

Each click makes at most one request. Opening People, opening a contact, reloading and exporting
make none, and nothing retries automatically.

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
*Hunter check* column ("Not checked: monthly limit reached" for people the limit skipped).

## Companies counts and CSV

The Companies table has **Contacts** and **Emails** (contacts with a work email; an *Invalid*
address doesn't count). Each count opens People at that company; Emails also selects *Has email*.
Emails shows "—" before contacts are looked for, or while Hunter hasn't run for any of the
company's contacts, and a spinner while a lookup for one of them runs. Visitors' counts come from
published addresses only: Hunter results never change what they see.

People filters by *All*, *Has email* or *Verified*. **Export CSV** offers *Contacts with emails*
(default), *Verified emails only* and *All contacts*, of the people shown, with empty options
disabled. It reads stored results only. Columns: name, job title, company, domain, work email,
email status, LinkedIn, role fit, company fit score, source, email source, then relevance, reason,
seniority, department, email provider, research date and segment (and *Hunter check* for owners).

## Endpoints

All need the code and return 403 otherwise, and for the sample run.

| Endpoint | Purpose |
|---|---|
| `GET /api/config` → `hunter_enabled` | Whether this request may use Hunter |
| `GET /api/runs/{id}/hunter` | The run's contacts with cached Hunter results laid over them (no Hunter call); others Hunter could look up carry `hunter_skipped`: `limit` or `unchecked` |
| `POST /api/runs/{id}/hunter/{contact_id}` | One lookup for one stored contact; the server takes name, domain and email from the run, never from the request |
| `POST /api/runs/{id}/hunter/auto` | The automatic pass for the run's finished contact search, streamed as NDJSON (`start`, `result`, `skipped`, `error`, `done`). 409 while the search runs |
| `POST /api/runs/{id}/hunter/retry` | Retry skipped: the same pass over every contact with no cached answer, streamed the same way |
| `GET /api/runs/{id}/hunter.csv?ids=…` | The People CSV with Hunter results and a *Hunter check* column |

## Testing without spending

- `cd backend && pytest tests/test_hunter.py`: transport mocked (no network). Covers the finder and
  verifier rules, statuses, caching and expiry, per-person reuse, the monthly cap across parallel
  workers, double clicks, provider errors, authorization, the sample, both CSVs, and the automatic
  pass (order, who is skipped, once per search, the per-search and monthly limits, stopping on a
  failure, manual retry, the endpoint). Set `TEST_DATABASE_URL` to run them on Postgres too.
- `e2e/hunter_ui.py`: the browser flow against `MOCK_HUNTER=1 e2e/mock_backend.py`, where Hunter
  is faked: a chat search and a button search look up the missing email on their own, with
  progress and a summary; verifying stays a click; a reload starts nothing; the owner's export has
  it and a visitor opening the same link sees none of it; a failed lookup is retried by hand; on a
  phone the monthly limit stops the pass and says so.

To try the real thing once deployed: open `https://…/#access=CODE`, run a live search and Find
contacts. Up to `HUNTER_AUTO_MAX_PER_SEARCH` people without a published address are looked up
(a credit each only if an address is found); the summary says what happened. Leave
`HUNTER_MONTHLY_REQUESTS` low, or set `HUNTER_AUTO_MAX_PER_SEARCH=1` for a first try.
