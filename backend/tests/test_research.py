import pytest

from prospect.research import Researcher, TooManyCompanies, prepare_companies, run_view, summarize
from prospect.safety import UnsafeURLError
from prospect.store import Store
from tests.helpers import ICP, FakeClient, acme_research, fake_scrape


def allow(url):
    return url


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def test_prepare_dedupes_and_flags_unsafe_urls():
    def check(url):
        if "intranet" in url:
            raise UnsafeURLError("Domain does not point to a public website")
    companies = prepare_companies(["acme.com", "https://www.acme.com/", "intranet.corp"], url_check=check)
    assert [c["domain"] for c in companies] == ["acme.com", "intranet.corp"]
    assert companies[1]["status"] == "failed"


def test_prepare_caps_companies():
    with pytest.raises(TooManyCompanies):
        prepare_companies([f"site{i}.com" for i in range(21)], url_check=allow)


def test_full_run_end_to_end(store):
    client = FakeClient(acme_research())
    researcher = Researcher(store, client_factory=lambda: client, scrape=fake_scrape)
    companies = prepare_companies(["acme.com", "down.com"], url_check=allow)
    run_id = researcher.start("prompt", ICP, companies, background=False)
    view = run_view(store.get_run(run_id), store)

    acme, down = view["companies"]
    assert acme["score"] == 85 and acme["coverage"] == 85 and acme["fit"] == "High" and acme["favicon"] == "https://acme.com/favicon.ico"
    assert down["fit"] == "Failed" and "403" in down["error"]
    assert all(step["state"] == "done" for step in view["steps"])
    assert view["summary"] == ("I researched 1 company and identified 1 high-fit prospect. "
                               "1 website couldn’t be accessed.")
    assert store.get_run(run_id)["usage"]["input_tokens"] == 3000


def test_second_run_uses_cache_and_skips_the_api(store):
    client = FakeClient(acme_research())
    researcher = Researcher(store, client_factory=lambda: client, scrape=fake_scrape)
    researcher.start("p", ICP, prepare_companies(["acme.com"], url_check=allow), background=False)
    run_id = researcher.start("p", ICP, prepare_companies(["acme.com"], url_check=allow), background=False)
    assert len(client.calls) == 1
    assert store.get_run(run_id)["companies"][0]["cached"] is True


def test_missing_api_key_fails_company_gracefully(store):
    def no_client():
        raise RuntimeError("no key")
    researcher = Researcher(store, client_factory=no_client, scrape=fake_scrape)
    run_id = researcher.start("p", ICP, prepare_companies(["acme.com"], url_check=allow), background=False)
    company = store.get_run(run_id)["companies"][0]
    assert company["status"] == "failed" and "isn't set up" in company["error"]


def test_progress_steps_reflect_real_state(store):
    companies = prepare_companies(["a.com", "b.com"], url_check=allow)
    run_id = store.create_run("p", ICP, companies)
    store.update_company(run_id, "a.com", status="extracting")
    steps = {s["label"]: s["state"] for s in run_view(store.get_run(run_id))["steps"]}
    assert steps["Researching companies (0/2)"] == "active"
    assert steps["Extracting business information"] == "active"
    assert steps["Ranking prospects"] == "pending"


def test_demo_loads_cached_research_and_rescores(store):
    researcher = Researcher(store)
    icp = ICP.model_copy(deep=True)
    icp.criteria[0].weight, icp.criteria[3].weight = 30, 20  # same criteria, new weights
    view = run_view(store.get_run(researcher.start_demo("p", icp)))
    assert view["source"] == "cached_demo" and view["researched_on"] == "2026-12-16"
    brighton = next(c for c in view["companies"] if c["domain"] == "brightonjones.com")
    assert brighton["score"] == 70  # 30 + 20 + 20; HNW unknown
    assert brighton["coverage"] == 70 and brighton["fit"] == "Needs review"


def test_demo_refuses_different_criteria(store):
    icp = ICP.model_copy(deep=True)
    icp.criteria[0].label = "Something new"
    with pytest.raises(ValueError):
        Researcher(store).start_demo("p", icp)


def test_summary_wording():
    companies = [{"fit": "High", "review_status": "complete"}, {"fit": "Low", "review_status": "needs_review"},
                 {"fit": "Low", "review_status": "needs_review"}, {"fit": "Failed", "review_status": "failed"}]
    assert summarize(companies) == ("I researched 3 companies and identified 1 high-fit prospect. "
                                    "2 companies require additional research. 1 website couldn’t be accessed.")


def test_retry_researches_again_without_caches(store):
    client = FakeClient(acme_research())
    researcher = Researcher(store, client_factory=lambda: client, scrape=fake_scrape)
    run_id = researcher.start("p", ICP, prepare_companies(["acme.com"], url_check=allow), background=False)
    researcher.retry(run_id, "acme.com", ICP, background=False)
    assert len(client.calls) == 2
    company = store.get_run(run_id)["companies"][0]
    assert company["status"] == "done" and not company.get("cached")
