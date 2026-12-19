# Optional Hunter work email lookup

Only holders of LIVE_ACCESS_CODE can use this feature. Everyone with the
code has the same privileges. Keep it private. Use a dedicated Hunter key
with a free account if you want to avoid paid usage.

## Setup

Set HUNTER_API_KEY and LIVE_ACCESS_CODE on the server. On Vercel, set
DATABASE_URL to shared Postgres. Redeploy after changing the environment.
Never put credentials in NEXT_PUBLIC variables or source control.
HUNTER_MONTHLY_REQUESTS defaults to 10 attempts per UTC calendar month
per database. Zero blocks fresh requests. Remove HUNTER_API_KEY to hide
the feature and disable access to cached results. Requests include errors
and misses. The counter is independent of OpenAI limits and is not a
measurement of the provider's invoice. Other applications, databases and
Hunter dashboard usage are outside this counter.

## Usage

In a real run open People and select a contact. The work email section
offers a single explicit action. For an existing company-domain email,
Verify with Hunter sends only the address. Otherwise Find email with
Hunter sends the name and domain to the found-only endpoint. Each click
makes at most one external request. Opening People, loading a session,
exporting and running Find contacts make no Hunter calls. There is no
automatic paid retry. A failed request leaves a 60-second duplicate guard.

Finder results require matching names and employer domain, found
provenance and a source link. Only valid provider results are shown as
Verified. This is a provider assessment, not a delivery guarantee.
Catch-all and unverified addresses remain distinct. Avoid invalid addresses.
Strict matching can miss aliases, non-Latin transliterations and alternative
domains. Shared names can still lead to false matches. Review the source.

Owner-only overlays are scoped to the run and contact. They expire after
seven days and expired rows are purged on subsequent fresh lookups.
Reopening a session retrieves valid cached results. The People export button
includes the private results for owners. Shared chat, ordinary session data
and the public contacts.csv endpoint keep their original published data.

## Validation

From backend run the existing test suite including tests/test_hunter.py.
For UI testing, use a local private mock and real-run fixtures, with no live
provider calls. Check an owner, a visitor, a sample run, multiple segments,
reload and a filtered CSV. Never use a real credential in fixtures.
