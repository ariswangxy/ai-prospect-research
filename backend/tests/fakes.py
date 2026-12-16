"""A tiny fake of requests.Session so scraper tests never touch the internet."""

import requests


class FakeResponse:
    def __init__(self, url, text="", status_code=200, content_type="text/html"):
        self.url = url
        self.text = text
        self.status_code = status_code
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


class FakeSession:
    """Serves pages from a dict of {url: html}. Unknown URLs return 404."""

    def __init__(self, pages, robots_txt=None):
        self.pages = pages
        self.robots_txt = robots_txt
        self.headers = {}
        self.requested = []

    def get(self, url, timeout=None):
        self.requested.append(url)
        if url.endswith("/robots.txt"):
            if self.robots_txt is None:
                return FakeResponse(url, status_code=404)
            return FakeResponse(url, self.robots_txt, content_type="text/plain")
        if url in self.pages:
            return FakeResponse(url, self.pages[url])
        return FakeResponse(url, status_code=404)
