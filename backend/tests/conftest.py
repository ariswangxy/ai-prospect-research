import os
import tempfile

# Tests never use a real database file or a real API key.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
# Postgres only when a test run asks for it explicitly (TEST_DATABASE_URL); never a URL from .env.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
os.environ["POSTGRES_URL"] = ""
# Job-board guessing would reach real ATS APIs: off in tests (tests/test_job_boards.py uses fixtures).
os.environ["JOB_BOARDS"] = "0"
# Newsroom reading would reach real company sites after fit: off in tests (tests/test_announcements.py
# uses fixtures).
os.environ["NEWSROOM"] = "0"
# An empty value (not a missing one) so load_dotenv never fills in the real key from .env.
os.environ["OPENAI_API_KEY"] = ""
# Paid data providers: never a real key in tests (their tests use recorded or fake responses).
os.environ["THEIRSTACK_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """No test looks up real hosts: a thin site's same-name sites 'don't exist' unless a
    test passes its own resolver."""
    monkeypatch.setattr("prospect.website._dns", lambda host: False)


@pytest.fixture(autouse=True)
def fresh_hosts():
    """Every test starts with no site's robots.txt or last request remembered."""
    from prospect.scraper import forget_hosts
    forget_hosts()
    yield
    forget_hosts()
