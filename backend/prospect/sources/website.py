"""The company's own website as a provider: the pages research already read, plus the fact pages
(about, careers and its job board, locations, events, resources, news) read through the page cache.
No model call. Facts are rules over page text (prospect/site_facts.py)."""

from prospect import config, site_facts
from prospect.evidence import fetch_pages
from prospect.sources import Lookup


class WebsiteProvider:
    key = "website"
    categories = ("firmographic", "headcount", "hiring", "technology", "business_activity")
    verification = "verified_quote"
    refresh_policy = "page_7d"

    def available(self):
        return True, ""

    def lookup(self, company_id, categories, context):
        """context: {"pages": pages read, "site": the site record, "store": page cache, "fetchers"}."""
        pages = list(context.get("pages") or [])
        site, store, fetchers = context.get("site") or {}, context.get("store"), context.get("fetchers")
        requests = 0
        if fetchers is not None and config.FACT_PAGES > 0:
            wanted = site_facts.fact_links(site.get("link_texts") or [], read=[p.url for p in pages], n=config.FACT_PAGES)
            more, fetched = fetch_pages([(u, k) for u, k in wanted], store, fetchers, limit=config.FACT_PAGES)
            requests += fetched
            pages += more
            boards = [u for u in site_facts.job_board_links([p for p in more if p.kind == "careers"])
                      if u.rstrip("/") not in {p.url.rstrip("/") for p in pages}]
            if boards:
                board, fetched = fetch_pages([(boards[0], "job_board")], store, fetchers, limit=1)
                requests += fetched
                pages += board
        found = [o for o in site_facts.extract(pages) if o["category"] in categories]
        return Lookup(observations=found, pages_read=[p.url for p in pages], requests=requests,
                      locator=company_id, pages=pages)
