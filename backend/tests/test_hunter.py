"""Offline only. Every test intercepts the transport before provider access."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from prospect import hunter
from prospect.store import Store

CONTACT = dict(id="a1", domain="demo.example", name="Ada Stone", company="Demo",
               title="Director", persona_fit="Decision-maker", email=None, email_status="Unavailable")
FOUND = dict(first_name="Ada", last_name="Stone", provenance="found", email="ada@demo.example",
             verification={"status": "valid"}, sources=[{"uri": "https://demo.example/team"}])


class HunterTests(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = folder + "/store.db"
        self.store = Store(path=self.path)
        self.enterContext(patch.dict(os.environ, {"HUNTER_API_KEY": "dummy", "LIVE_ACCESS_CODE": "owner",
                                                  "HUNTER_MONTHLY_REQUESTS": "10", "VERCEL": ""}))
        self.conn = self.enterContext(patch.object(hunter.http.client, "HTTPSConnection")).return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.respond(FOUND)

    def respond(self, data):
        self.response.read.return_value = json.dumps({"data": data}).encode()

    def check(self, **changes):
        return hunter.enrich(self.store, "r", {**CONTACT, **changes})

    def test_sourced_finder_and_cache(self):
        result = self.check()
        self.assertEqual(result["email_status"], "Verified")
        self.assertEqual(self.check(), result)
        self.conn.request.assert_called_once()
        args = self.conn.request.call_args
        self.assertIn("/email-finder/found?", args.args[1])
        self.assertNotIn("dummy", args.args[1])
        self.assertEqual(args.kwargs["headers"]["X-API-KEY"], "dummy")

    def test_reject_untrusted_results(self):
        for i, bad in enumerate([dict(provenance="inferred"), dict(email="ada@other.example"),
                                 dict(first_name="Ann"), dict(sources=[]),
                                 dict(sources=[{"uri": "javascript:alert(1)"}]), dict(email=None)]):
            self.respond({**FOUND, **bad})
            self.assertNotIn("email", self.check(id=str(i)))

    def test_accept_all_never_verified(self):
        self.respond({**FOUND, "accept_all": True})
        self.assertEqual(self.check()["email_status"], "Catch-all")

    def test_no_verification(self):
        self.respond({**FOUND, "verification": None})
        self.assertEqual(self.check()["email_status"], "Unverified")

    def test_existing_address_checked_only(self):
        self.respond(dict(status="valid", email=FOUND["email"]))
        self.assertEqual(self.check(email=FOUND["email"])["email_status"], "Verified")
        self.assertIn("/email-verifier?", self.conn.request.call_args.args[1])

    def test_invalid_address(self):
        self.respond(dict(status="invalid", email=FOUND["email"]))
        self.assertEqual(self.check(email=FOUND["email"])["hunter_result"], "Invalid")

    def test_wrong_domain_blocks_verification(self):
        with self.assertRaises(HTTPException):
            self.check(email="ada@somewhere.example")
        self.conn.request.assert_not_called()

    def test_cache_is_private_per_run_and_identity(self):
        self.store.replace_contacts("r", CONTACT["domain"], [CONTACT])
        self.check()
        self.assertIsNone(self.store.contacts("r")[0]["email"])
        self.assertEqual(hunter.private_contacts(self.store, "r", [CONTACT])[0]["email"], FOUND["email"])
        self.assertEqual(hunter.private_contacts(self.store, "s", [CONTACT]), [CONTACT])
        changed = {**CONTACT, "name": "New Name"}
        self.assertEqual(hunter.private_contacts(self.store, "r", [changed]), [changed])

    def test_cap_across_independent_workers(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "1"
        stores = [Store(path=self.path) for _ in range(6)]
        def attempt(i):
            try:
                hunter.enrich(stores[i], str(i), CONTACT)
                return 200
            except HTTPException as e:
                return e.status_code
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(6))), [200] + [429]*5)
        self.conn.request.assert_called_once()

    def test_provider_failure_keeps_budget_and_hides_errors(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "1"
        self.conn.request.side_effect = TimeoutError("secret provider message")
        for kwargs, status in [({}, 502), ({}, 409), ({"id": "other"}, 429)]:
            with self.assertRaises(HTTPException) as exc:
                self.check(**kwargs)
            self.assertEqual(exc.exception.status_code, status)
            self.assertNotIn("secret", exc.exception.detail)
        self.conn.request.assert_called_once()

    def test_bad_cap_fails_closed(self):
        os.environ["HUNTER_MONTHLY_REQUESTS"] = "bad"
        with self.assertRaises(HTTPException):
            self.check()
        self.conn.request.assert_not_called()

    def client(self, source="live"):
        import api
        from fastapi.testclient import TestClient
        self.enterContext(patch.object(api, "store", self.store))
        view = {"contacts": [CONTACT], "source": source, "icp": {"summary": "Test"}}
        self.enterContext(patch.object(api, "_get_view", return_value=view))
        return TestClient(api.app)

    def test_protected_endpoints(self):
        client = self.client()
        for path in ["hunter", "hunter.csv"]:
            self.assertEqual(client.get("/api/runs/r/" + path).status_code, 403)
        for headers in [{}, {"X-Access-Code": "wrong"}]:
            self.assertEqual(client.post("/api/runs/r/hunter/a1", headers=headers).status_code, 403)
        for key in ["LIVE_ACCESS_CODE", "HUNTER_API_KEY"]:
            with patch.dict(os.environ, {key: ""}):
                self.assertEqual(client.get("/api/runs/r/hunter", headers={"X-Access-Code": "owner"}).status_code, 403)
        self.conn.request.assert_not_called()

    def test_demo_blocked(self):
        client = self.client("cached_demo")
        self.assertEqual(client.post("/api/runs/r/hunter/a1", headers={"X-Access-Code": "owner"}).status_code, 403)
        self.conn.request.assert_not_called()

    def test_private_csv_and_reload(self):
        client = self.client()
        owner = {"X-Access-Code": "owner"}
        post = client.post("/api/runs/r/hunter/a1", headers=owner)
        self.assertEqual(post.status_code, 200)
        self.assertEqual(post.json()["email"], FOUND["email"])
        self.assertIn("no-store", post.headers["cache-control"])
        self.assertEqual(client.get("/api/runs/r/hunter", headers=owner).json()[0]["email"], FOUND["email"])
        self.assertNotIn(FOUND["email"], client.get("/api/runs/r/contacts.csv").text)
        self.assertNotIn(FOUND["email"], client.get("/api/runs/r/hunter.csv?ids=b", headers=owner).text)
        csv = client.get("/api/runs/r/hunter.csv?ids=a1", headers=owner)
        self.assertIn("no-store", csv.headers["cache-control"])
        self.assertIn(FOUND["email"], csv.text)
        self.conn.request.assert_called_once()

    def test_unknown_id_cannot_supply_lookup_values(self):
        client = self.client()
        res = client.post("/api/runs/r/hunter/unknown", json=CONTACT, headers={"X-Access-Code": "owner"})
        self.assertEqual(res.status_code, 404)
        self.conn.request.assert_not_called()
