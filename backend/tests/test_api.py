from fastapi.testclient import TestClient

from api import app
from prospect.icp import DEFAULT_ICP

client = TestClient(app)
DEMO_PROMPT = client.get("/api/config").json()["demo"]["prompt"]


def test_config_reports_demo_and_no_key():
    data = client.get("/api/config").json()
    assert data["openai_enabled"] is False and data["max_companies"] == 20
    assert len(data["demo"]["domains"]) == 8


def test_demo_flow_without_api_key():
    icp = client.post("/api/icp", json={"prompt": DEMO_PROMPT, "use_demo": True}).json()
    assert icp["source"] == "cached_demo"
    run_id = client.post("/api/runs", json={"prompt": DEMO_PROMPT, "icp": icp["icp"], "use_demo": True}).json()["run_id"]
    view = client.get(f"/api/runs/{run_id}").json()
    assert view["source"] == "cached_demo" and view["state"] == "done"
    assert view["summary"].startswith("I researched 7 companies and identified 2 high-fit prospects.")

    reply = client.post(f"/api/runs/{run_id}/chat", json={"message": "Export the top 10 prospects."}).json()
    assert reply["actions"][0]["type"] == "export"
    csv_text = client.get(reply["actions"][0]["url"]).text
    assert csv_text.startswith("Company,Website") and csv_text.count("\n") == 8
    assert len(client.get(f"/api/runs/{run_id}").json()["messages"]) == 2


def test_live_features_explain_missing_key():
    r = client.post("/api/icp", json={"prompt": "I sell to dentists"})
    assert r.status_code == 400 and "isn't set up" in r.json()["detail"] and "API" not in r.json()["detail"]
    r = client.post("/api/runs", json={"prompt": "p", "icp": DEFAULT_ICP.model_dump(), "urls": ["acme.com"]})
    assert r.status_code == 400
    run_id = client.post("/api/runs", json={"prompt": "p", "icp": DEFAULT_ICP.model_dump(), "use_demo": True}).json()["run_id"]
    r = client.post(f"/api/runs/{run_id}/companies/savantwealth.com/retry")
    assert r.status_code == 400 and "API" not in r.json()["detail"]
    assert client.post(f"/api/runs/{run_id}/companies/nope.com/retry").status_code == 404


def test_weights_must_total_100():
    bad = DEFAULT_ICP.model_dump()
    bad["criteria"][0]["weight"] = 90
    r = client.post("/api/runs", json={"prompt": "p", "icp": bad, "use_demo": True})
    assert r.status_code == 422 and "100" in r.json()["detail"]


def test_unknown_run_404():
    assert client.get("/api/runs/nope").status_code == 404
