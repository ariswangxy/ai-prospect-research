"""Offline only. Every test intercepts the transport before provider access."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from prospect import hunter
from prospect.store import Store

CONTACT = dict(id="a1", domain="demo.example", name="Ada Stone", company="Demo",
               title="Director", persona_fit="Decision-maker", email=None, email_status="Unavailable")
PUBLISHED = {**CONTACT, "id": "b2", "name": "Bo Lin", "email": "bo@demo.example", "email_status": "Published",
             "email_source_url": "https://demo.example/team", "email_provider": "Company website"}
FOUND = dict(first_name="Ada", last_name="Stone", provenance="found", email="ada@demo.example",
             verification={"status": "valid"}, sources=[{"uri": "https://demo.example/team"}])
OWNER = {"X-Access-Code": "owner"}


class HunterTests(TestCase):
    def new_store(self):
        return Store(path=self.path)

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = folder + "/store.db"
        self.store = self.new_store()
        self.enterContext(patch.dict(os.environ, {"HUNTER_API_KEY": "dummy", "LIVE_ACCESS_CODE": "owner",
                                                  "HUNTER_MONTHLY_REQUESTS": "10", "VERCEL": ""}))
        self.conn = self.enterContext(patch.object(hunter.http.client, "HTTPSConnection")).return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.respond(FOUND)

    def respond(self, data):
        self.response.read.return_value = json.dumps({"data": data}).encode()

    def check(self, **changes):
        return hunter.enrich(self.store, {**CONTACT, **changes})

    def status_of(self, **changes):
        with self.assertRaises(HTTPException) as exc:
            self.check(**changes)
        return exc.exception

    # --- finder and verifier --------------------------------------------------
    def test_sourced_finder_and_cache(self):
        result = self.check()
        self.assertEqual(result["email_status"], "Verified")
        self.assertEqual(result["email_provider"], "Hunter")
        self.assertEqual(result["email_source_url"], "https://demo.example/team")
        self.assertEqual(self.check(), result)
        self.conn.request.assert_called_once()
        args = self.conn.request.call_args
        self.assertIn("/email-finder/found?", args.args[1])
        self.assertNotIn("dummy", args.args[1])
        self.assertEqual(args.kwargs["headers"]["X-API-KEY"], "dummy")

    def test_reject_untrusted_results(self):
        for bad in [dict(provenance="inferred"), dict(email="ada@other.example"),
                                 dict(first_name="Ann"), dict(last_name="Stoner"), dict(sources=[]),
                                 dict(sources=[{"uri": "javascript:alert(1)"}]), dict(email=None)]:
            self.respond({**FOUND, **bad})
            with self.store._db() as db:
                db.execute("DELETE FROM hunter_cache")  # a fresh lookup each time
            result = self.check()
            self.assertNotIn("email", result)
            self.assertTrue(result["hunter_checked"])

    def test_middle_name_may_differ(self):
        self.assertEqual(self.check(name="Ada B. Stone")["email"], FOUND["email"])

    def test_accept_all_never_verified(self):
        self.respond({**FOUND, "accept_all": True})
        self.assertEqual(self.check()["email_status"], "Catch-all")

    def test_no_verification(self):
        self.respond({**FOUND, "verification": None})
        self.assertEqual(self.check()["email_status"], "Unverified")

    def test_invalid_suggestion_is_never_shown(self):
        self.respond({**FOUND, "verification": {"status": "invalid"}})
        result = self.check()
        self.assertNotIn("email", result)
        self.assertNotIn("email_status", result)
        self.assertEqual(result["hunter_result"], "No valid work email found")

    def test_existing_address_checked_only(self):
        self.respond(dict(status="valid", email=PUBLISHED["email"]))
        result = hunter.enrich(self.store, PUBLISHED)
        self.assertEqual(result["email_status"], "Verified")
        self.assertNotIn("email_source_url", result)  # the published source and provider stay
        self.assertNotIn("email_provider", result)
        self.assertIn("/email-verifier?", self.conn.request.call_args.args[1])
        self.assertEqual(self.conn.request.call_args.args[1].count("demo.example"), 1)  # only the address

    def test_invalid_address(self):
        self.respond(dict(status="invalid", email=PUBLISHED["email"]))
        result = hunter.enrich(self.store, PUBLISHED)
        self.assertEqual((result["hunter_result"], result["email_status"]), ("Invalid", "Invalid"))

    def test_wrong_domain_blocks_verification(self):
        self.status_of(email="ada@somewhere.example")
        self.status_of(name="Ada")  # no full name
        self.status_of(domain="not a domain")
        self.conn.request.assert_not_called()

    # --- caching ----------------------------------------------------------------
    def test_cache_is_private_and_keyed_by_person(self):
        self.store.replace_contacts("r", CONTACT["domain"], [CONTACT])
        self.check()
        self.assertIsNone(self.store.contacts("r")[0]["email"])  # the shared run is untouched
        self.assertEqual(hunter.private_contacts(self.store, [CONTACT])[0]["email"], FOUND["email"])
        # The same person in another run or segment reuses the answer, with no new request.
        again = {**CONTACT, "id": "x9"}
        self.assertEqual(self.check(id="x9")["email"], FOUND["email"])
        self.assertEqual(hunter.private_contacts(self.store, [again])[0]["email"], FOUND["email"])
        self.conn.request.assert_called_once()
        changed = {**CONTACT, "name": "New Name"}
        self.assertEqual(hunter.private_contacts(self.store, [changed]), [changed])
        published = {**CONTACT, "email": "ada@demo.example", "email_status": "Published"}
        self.assertEqual(hunter.private_contacts(self.store, [published]), [published])

    def test_cache_expires_after_seven_days(self):
        self.check()
        later = hunter.time.time() + hunter.CACHE_SECONDS + 1
        with patch.object(hunter.time, "time", return_value=later):
            self.assertEqual(hunter.private_contacts(self.store, [CONTACT]), [CONTACT])
            self.check()
        self.assertEqual(self.conn.request.call_count, 2)

    def test_opted_out_is_cached(self):
        self.response.status = 451
        self.assertEqual(self.check()["hunter_result"], hunter.OPTED_OUT)
        self.assertEqual(self.check()["hunter_result"], hunter.OPTED_OUT)
        self.conn.request.assert_called_once()

    # --- limits and concurrency ------------------------------------------------
    def test_cap_across_independent_workers(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "1"
        stores = [self.new_store() for _ in range(6)]
        def attempt(i):
            try:
                hunter.enrich(stores[i], {**CONTACT, "name": f"Ada Stone{i}"})
                return 200
            except HTTPException as e:
                return e.status_code
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(6))), [200] + [429]*5)
        self.conn.request.assert_called_once()

    def test_double_click_makes_one_request(self):
        stores = [self.new_store() for _ in range(6)]
        def attempt(i):
            try:
                return hunter.enrich(stores[i], CONTACT).get("email")
            except HTTPException as e:
                return e.status_code
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(attempt, range(6)))
        self.assertTrue(set(results) <= {FOUND["email"], 409}, results)
        self.assertIn(FOUND["email"], results)
        self.conn.request.assert_called_once()

    def test_monthly_cap_resets_next_month(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "1"
        self.check()
        self.assertEqual(self.status_of(id="b", name="Bea Stone").status_code, 429)
        next_month = hunter.time.time() + 32 * 86400
        with patch.object(hunter.time, "time", return_value=next_month):
            self.respond({**FOUND, "first_name": "Bea", "email": "bea@demo.example"})
            self.assertEqual(self.check(id="b", name="Bea Stone")["email"], "bea@demo.example")

    def test_provider_failure_keeps_budget_and_hides_errors(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "1"
        self.conn.request.side_effect = TimeoutError("secret provider message")
        for kwargs, status in [({}, 502), ({}, 409), ({"name": "Other Person"}, 429)]:
            exc = self.status_of(**kwargs)
            self.assertEqual(exc.status_code, status)
            self.assertNotIn("secret", exc.detail)
        self.conn.request.assert_called_once()

    def test_retry_after_lease_ends(self):
        self.conn.request.side_effect = TimeoutError()
        self.assertEqual(self.status_of().status_code, 502)
        self.conn.request.side_effect = None
        later = hunter.time.time() + hunter.LEASE_SECONDS + 1
        with patch.object(hunter.time, "time", return_value=later):
            self.assertEqual(self.check()["email"], FOUND["email"])
        self.assertEqual(self.conn.request.call_count, 2)

    def test_provider_statuses(self):
        cases = {202: 503, 222: 502, 401: 502, 402: 429, 403: 429, 429: 429, 500: 502}
        for i, (provider, ours) in enumerate(cases.items()):
            self.response.status = provider
            self.response.read.return_value = b'{"errors":[{"details":"secret provider message"}]}'
            exc = self.status_of(name=f"Person Number{i}")
            self.assertEqual(exc.status_code, ours, provider)
            self.assertNotIn("secret", exc.detail)

    def test_bad_cap_fails_closed(self):
        for value in ["bad", "0"]:
            os.environ["HUNTER_MONTHLY_REQUESTS"] = value
            self.assertEqual(self.status_of().status_code, 429)
        self.conn.request.assert_not_called()

    def test_vercel_needs_shared_postgres(self):
        from types import SimpleNamespace
        request = SimpleNamespace(headers={"x-access-code": "owner"}, client=None)
        self.assertTrue(hunter.enabled(request, self.store))
        with patch.dict(os.environ, {"VERCEL": "1"}):  # SQLite on Vercel is per instance
            self.assertEqual(hunter.enabled(request, self.store), self.store.dialect == "postgres")

    # --- endpoints ----------------------------------------------------------------
    def client(self, source="live"):
        import api
        from fastapi.testclient import TestClient
        self.enterContext(patch.object(api, "store", self.store))
        view = {"contacts": [CONTACT, PUBLISHED], "source": source, "icp": {"summary": "Test"}}
        self.enterContext(patch.object(api, "_get_view", return_value=view))
        return TestClient(api.app)

    def test_config_flag_only_for_owner(self):
        client = self.client()
        self.assertTrue(client.get("/api/config", headers=OWNER).json()["hunter_enabled"])
        self.assertFalse(client.get("/api/config").json()["hunter_enabled"])
        self.assertFalse(client.get("/api/config", headers={"X-Access-Code": "wrong"}).json()["hunter_enabled"])
        with patch.dict(os.environ, {"HUNTER_API_KEY": ""}):
            self.assertFalse(client.get("/api/config", headers=OWNER).json()["hunter_enabled"])

    def test_protected_endpoints(self):
        client = self.client()
        for path in ["hunter", "hunter.csv"]:
            self.assertEqual(client.get("/api/runs/r/" + path).status_code, 403)
        for headers in [{}, {"X-Access-Code": "wrong"}]:
            self.assertEqual(client.post("/api/runs/r/hunter/a1", headers=headers).status_code, 403)
        for key in ["LIVE_ACCESS_CODE", "HUNTER_API_KEY"]:
            with patch.dict(os.environ, {key: ""}):
                self.assertEqual(client.get("/api/runs/r/hunter", headers=OWNER).status_code, 403)
        self.conn.request.assert_not_called()

    def test_demo_blocked(self):
        client = self.client("cached_demo")
        self.assertEqual(client.post("/api/runs/r/hunter/a1", headers=OWNER).status_code, 403)
        self.conn.request.assert_not_called()

    def test_private_csv_and_reload(self):
        client = self.client()
        post = client.post("/api/runs/r/hunter/a1", headers=OWNER)
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()["email"], FOUND["email"])
        self.assertIn("no-store", post.headers["cache-control"])
        self.assertEqual(client.get("/api/runs/r/hunter", headers=OWNER).json()[0]["email"], FOUND["email"])
        public = client.get("/api/runs/r/contacts.csv").text
        self.assertNotIn(FOUND["email"], public)
        self.assertNotIn("Hunter", public)
        self.assertNotIn(FOUND["email"], client.get("/api/runs/r/hunter.csv?ids=b2", headers=OWNER).text)
        csv = client.get("/api/runs/r/hunter.csv?ids=a1", headers=OWNER)
        self.assertIn("no-store", csv.headers["cache-control"])
        header, row = csv.text.splitlines()[:2]
        self.assertTrue(header.endswith(",Hunter check"))
        self.assertIn(FOUND["email"], row)
        self.assertIn("Verified,https://demo.example/team,Hunter", row)
        self.assertTrue(row.endswith(",Verified"))
        self.conn.request.assert_called_once()

    def test_failure_returns_plain_error(self):
        client = self.client()
        self.response.status = 429
        res = client.post("/api/runs/r/hunter/a1", headers=OWNER)
        self.assertEqual((res.status_code, res.json()["detail"]), (429, "Hunter usage limit reached."))
        self.assertEqual(client.get("/api/runs/r/hunter", headers=OWNER).json()[0]["email"], None)

    def test_unknown_id_cannot_supply_lookup_values(self):
        client = self.client()
        res = client.post("/api/runs/r/hunter/unknown", json=CONTACT, headers=OWNER)
        self.assertEqual(res.status_code, 404)
        self.conn.request.assert_not_called()


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "set TEST_DATABASE_URL to run against Postgres")
class HunterPostgresTests(HunterTests):
    """The same tests on Postgres, as on Vercel: separate connections act as separate workers."""

    def new_store(self):
        return Store(url=os.environ["TEST_DATABASE_URL"])

    def setUp(self):
        super().setUp()
        with self.store._db() as db:
            db.execute("DELETE FROM hunter_cache")
            db.execute("DELETE FROM hunter_usage")
