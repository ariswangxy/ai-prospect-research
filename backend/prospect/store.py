"""SQLite storage: research runs, chat history, and caches.

Caches avoid paying twice for the same work:
  - scrape_cache:   domain -> scraped pages (reused by any run for 7 days)
  - research_cache: (domain, criteria hash) -> AI answers (re-scored for free
                    when only the weights change)
  - team_cache:     domain -> people found on its team and profile pages
Contact results live per run in run_contacts; contact_jobs holds progress.
"""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from prospect import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, created_at REAL, prompt TEXT, icp TEXT,
    source TEXT, state TEXT, usage TEXT, researched_on TEXT
);
CREATE TABLE IF NOT EXISTS run_companies (
    run_id TEXT, position INTEGER, domain TEXT, data TEXT,
    PRIMARY KEY (run_id, domain)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, role TEXT, content TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS scrape_cache (domain TEXT PRIMARY KEY, fetched_at REAL, data TEXT);
CREATE TABLE IF NOT EXISTS team_cache (domain TEXT PRIMARY KEY, fetched_at REAL, data TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS contact_jobs (run_id TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS run_contacts (
    run_id TEXT, id TEXT, domain TEXT, position INTEGER, data TEXT, PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS research_cache (
    domain TEXT, criteria_hash TEXT, created_at REAL, data TEXT,
    PRIMARY KEY (domain, criteria_hash)
);
"""


class Store:
    def __init__(self, path=None):
        self.path = str(path or config.DB_PATH)
        self._lock = threading.Lock()
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        with self._lock:
            conn = sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    # --- runs -------------------------------------------------------------
    def create_run(self, prompt, icp, companies, source="live", researched_on=None):
        run_id = uuid.uuid4().hex[:12]
        with self._db() as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)",
                       (run_id, time.time(), prompt, icp.model_dump_json(), source, "running",
                        json.dumps({"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}), researched_on))
            db.executemany("INSERT INTO run_companies VALUES (?,?,?,?)",
                           [(run_id, i, c["domain"], json.dumps(c)) for i, c in enumerate(companies)])
        return run_id

    def get_run(self, run_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            companies = [json.loads(r["data"]) for r in db.execute(
                "SELECT data FROM run_companies WHERE run_id = ? ORDER BY position", (run_id,))]
        run = dict(row)
        run["usage"] = json.loads(run["usage"])
        run["companies"] = companies
        return run

    def update_company(self, run_id, domain, **fields):
        with self._db() as db:
            row = db.execute("SELECT data FROM run_companies WHERE run_id = ? AND domain = ?", (run_id, domain)).fetchone()
            data = json.loads(row["data"])
            data.update(fields)
            db.execute("UPDATE run_companies SET data = ? WHERE run_id = ? AND domain = ?",
                       (json.dumps(data), run_id, domain))

    def add_usage(self, run_id, usage):
        with self._db() as db:
            current = json.loads(db.execute("SELECT usage FROM runs WHERE id = ?", (run_id,)).fetchone()["usage"])
            for key, value in usage.items():
                current[key] = current.get(key, 0) + value
            db.execute("UPDATE runs SET usage = ? WHERE id = ?", (json.dumps(current), run_id))

    def set_run_state(self, run_id, state):
        with self._db() as db:
            db.execute("UPDATE runs SET state = ? WHERE id = ?", (state, run_id))

    # --- chat -------------------------------------------------------------
    def add_message(self, run_id, role, content):
        with self._db() as db:
            db.execute("INSERT INTO messages (run_id, role, content, created_at) VALUES (?,?,?,?)",
                       (run_id, role, json.dumps(content), time.time()))

    def messages(self, run_id):
        with self._db() as db:
            rows = db.execute("SELECT role, content FROM messages WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
        return [{"role": r["role"], **json.loads(r["content"])} for r in rows]

    # --- caches -----------------------------------------------------------
    def _fresh(self, timestamp):
        return time.time() - timestamp < config.CACHE_TTL_DAYS * 86400

    def get_scrape(self, domain, allow_stale=False):
        with self._db() as db:
            row = db.execute("SELECT * FROM scrape_cache WHERE domain = ?", (domain,)).fetchone()
        if row and (allow_stale or self._fresh(row["fetched_at"])):
            return json.loads(row["data"])
        return None

    def put_scrape(self, domain, data, fetched_at=None):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO scrape_cache VALUES (?,?,?)",
                       (domain, fetched_at or time.time(), json.dumps(data)))

    def get_research(self, domain, criteria_hash):
        with self._db() as db:
            row = db.execute("SELECT * FROM research_cache WHERE domain = ? AND criteria_hash = ?",
                             (domain, criteria_hash)).fetchone()
        if row and self._fresh(row["created_at"]):
            return json.loads(row["data"])
        return None

    def put_research(self, domain, criteria_hash, data):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO research_cache VALUES (?,?,?,?)",
                       (domain, criteria_hash, time.time(), json.dumps(data)))

    def add_companies(self, run_id, companies):
        with self._db() as db:
            start = db.execute("SELECT COUNT(*) FROM run_companies WHERE run_id = ?", (run_id,)).fetchone()[0]
            db.executemany("INSERT OR IGNORE INTO run_companies VALUES (?,?,?,?)",
                           [(run_id, start + i, c["domain"], json.dumps(c)) for i, c in enumerate(companies)])

    def get_meta(self, key):
        with self._db() as db:
            row = db.execute("SELECT data FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row["data"]) if row else None

    def put_meta(self, key, data):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(data)))

    # --- contacts ---------------------------------------------------------
    def get_team(self, domain):
        with self._db() as db:
            row = db.execute("SELECT * FROM team_cache WHERE domain = ?", (domain,)).fetchone()
        return json.loads(row["data"]) if row and self._fresh(row["fetched_at"]) else None

    def put_team(self, domain, data):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO team_cache VALUES (?,?,?)", (domain, time.time(), json.dumps(data)))

    def get_contact_job(self, run_id):
        with self._db() as db:
            row = db.execute("SELECT data FROM contact_jobs WHERE run_id = ?", (run_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def put_contact_job(self, run_id, job):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO contact_jobs VALUES (?,?)", (run_id, json.dumps(job)))

    def replace_contacts(self, run_id, domain, contacts):
        """A company's contacts for this run, replacing any found earlier."""
        with self._db() as db:
            db.execute("DELETE FROM run_contacts WHERE run_id = ? AND domain = ?", (run_id, domain))
            db.executemany("INSERT OR REPLACE INTO run_contacts VALUES (?,?,?,?,?)",
                           [(run_id, c["id"], domain, i, json.dumps(c)) for i, c in enumerate(contacts)])

    def contacts(self, run_id):
        with self._db() as db:
            rows = db.execute("SELECT data FROM run_contacts WHERE run_id = ? ORDER BY rowid", (run_id,)).fetchall()
        return [json.loads(r["data"]) for r in rows]
