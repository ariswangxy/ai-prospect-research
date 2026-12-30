"""Storage: research runs, chat history, and caches.

SQLite by default (local development); Postgres when DATABASE_URL is set, as on
Vercel, where function instances share no disk. Queries are written once with `?`
placeholders; the few dialect differences (upserts, auto-increment, rowid) are
handled here.

Caches avoid paying twice for the same work:
  - scrape_cache:   domain -> scraped pages (reused by any run for 7 days)
  - research_cache: (domain, criteria hash) -> AI answers (re-scored for free
                    when only the weights change)
  - team_cache:     domain -> people found on its team and profile pages
Contact results live per run in run_contacts; contact_jobs holds progress.
Agent conversations (structured state plus messages) live in sessions, one JSON
document each.
"""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from prospect import config

# (table, columns, primary key). One definition for both databases.
TABLES = {
    "runs": ("id TEXT, created_at {real}, prompt TEXT, icp TEXT, source TEXT, state TEXT, usage TEXT, "
             "researched_on TEXT", "id"),
    "run_companies": ("run_id TEXT, position INTEGER, domain TEXT, data TEXT", "run_id, domain"),
    "messages": ("id {serial}, run_id TEXT, role TEXT, content TEXT, created_at {real}", None),
    "scrape_cache": ("domain TEXT, fetched_at {real}, data TEXT", "domain"),
    "team_cache": ("domain TEXT, fetched_at {real}, data TEXT", "domain"),
    "meta": ("key TEXT, data TEXT", "key"),
    "contact_jobs": ("run_id TEXT, data TEXT", "run_id"),
    "run_contacts": ("run_id TEXT, id TEXT, domain TEXT, position INTEGER, data TEXT, seq {seq}", "run_id, id"),
    "research_cache": ("domain TEXT, criteria_hash TEXT, created_at {real}, data TEXT", "domain, criteria_hash"),
    "visitor_usage": ("day TEXT, visitor TEXT, kind TEXT, n INTEGER", "day, visitor, kind"),
    "sessions": ("id TEXT, updated_at {real}, data TEXT", "id"),
    # Owner-only Hunter results, the monthly request count and automatic passes (prospect/hunter.py).
    "hunter_cache": ("fingerprint TEXT, expires BIGINT, result TEXT", "fingerprint"),
    "hunter_usage": ("period TEXT, n INTEGER", "period"),
    "hunter_auto": ("job TEXT, claimed_at BIGINT", "job"),  # one automatic pass per contact search
    # One piece of work per conversation at a time (a turn, a criteria change), across servers.
    "turn_locks": ("session TEXT, held_until {real}, token TEXT", "session"),
    # --- Company intelligence (engine 4, Phase 1a; prospect/companies.py, prospect/observations.py) ---
    # Company facts only: nothing here names a seller. Seller assessments cite observation ids.
    # One company per canonical domain; merged ones stay, pointing at the company they became.
    "companies": ("id TEXT, name TEXT, website TEXT, status TEXT, merged_into TEXT, parent_id TEXT, "
                  "domain_verified INTEGER, first_seen_at {real}, updated_at {real}, data TEXT", "id"),
    # Other names and domains of a company (kind "name" or "domain"); a value belongs to one company.
    "company_aliases": ("kind TEXT, value TEXT, company_id TEXT, source TEXT, first_seen_at {real}", "kind, value"),
    # Identity matches not certain enough to merge or link: kept apart until confirmed or rejected.
    "identity_matches": ("id TEXT, company_id TEXT, kind TEXT, candidate TEXT, status TEXT, evidence TEXT, "
                         "created_at {real}, resolved_at {real}", "id"),
    # Where a company's facts come from (its website, later job boards and providers), and when checked.
    "sources": ("id TEXT, company_id TEXT, kind TEXT, locator TEXT, status TEXT, refresh_policy TEXT, "
                "last_checked_at {real}, last_changed_at {real}, meta TEXT", "id"),
    # One fact about one company. History: a changed value supersedes the row (valid_until, superseded_by).
    "observations": ("id TEXT, company_id TEXT, category TEXT, attribute TEXT, slot TEXT, value TEXT, "
                     "observed_at {real}, first_seen_at {real}, last_checked_at {real}, last_confirmed_at {real}, "
                     "valid_until {real}, superseded_by TEXT, source_id TEXT, source_url TEXT, evidence TEXT, "
                     "verification TEXT, method TEXT, refresh_policy TEXT", "id"),
    # What was checked for a company, per category: the honest "not found" versus "not checked".
    "coverage_checks": ("company_id TEXT, category TEXT, checked_at {real}, state TEXT, sources_used TEXT, "
                        "reason TEXT", "company_id, category"),
    # Paid data providers (prospect/sources/budget.py): credits reserved and used per provider and UTC
    # month against a hard cap, and one row per call (no payloads, no keys).
    "provider_usage": ("provider TEXT, period TEXT, cap {real}, reserved {real}, used {real}, updated_at {real}",
                       "provider, period"),
    "provider_calls": ("id {serial}, provider TEXT, endpoint TEXT, company_id TEXT, purpose TEXT, period TEXT, "
                       "reserved {real}, charged {real}, outcome TEXT, seconds {real}, at {real}", None),
    # --- Buying signals (engine 8, Phase 2; prospect/signals/) ---
    # Company events: dated, seller-independent, reused by every seller; never deleted. id: the fingerprint.
    # is_baseline: present at the source's first read (a look-back), so later monitoring doesn't alert on it.
    # occurred_at: the event's own date when the source states one; published_at: when the company made
    # it public (a posting or an announcement). They are never mixed (owner, 2026-12-29).
    "events": ("id TEXT, company_id TEXT, type TEXT, subtype TEXT, title TEXT, occurred_at {real}, "
               "published_at {real}, date_meaning TEXT, first_observed_at {real}, last_checked_at {real}, observed_via TEXT, "
               "is_baseline INTEGER, strength INTEGER, credibility TEXT, facts TEXT, method TEXT", "id"),
    # The observations behind an event: primary first, then corroborating (the same role on another board).
    "event_evidence": ("event_id TEXT, observation_id TEXT, role TEXT, source_url TEXT, quote TEXT",
                       "event_id, observation_id"),
    # What the look-back checked, per company, signal type and window: the four signal states.
    "signal_coverage": ("company_id TEXT, signal_type TEXT, window_days INTEGER, checked_at {real}, state TEXT, "
                        "reason TEXT, sources_used TEXT, counts TEXT", "company_id, signal_type, window_days"),
    # PR 2.4: one event read for one seller segment (prospect/signals/relevance.py): seller-specific and inferred,
    # kept apart from the event, which every seller reuses. segment_key: the run (one per segment and criteria);
    # lens_key: what the seller's inputs were, so changed inputs or rules are a new row, never an overwrite.
    "signal_assessments": ("id TEXT, event_id TEXT, company_id TEXT, seller_key TEXT, segment_key TEXT, lens_key TEXT, "
                           "relevance TEXT, temporal TEXT, dimensions TEXT, reasoning TEXT, timing TEXT, tier TEXT, "
                           "grader TEXT, version TEXT, assessed_at {real}", "id"),
}
# Versioned changes to tables that already exist, applied once, in order (meta "schema_version").
# New tables need none: CREATE TABLE IF NOT EXISTS adds them to a database made before them.
MIGRATIONS = [
    (1, ["CREATE INDEX IF NOT EXISTS observations_company ON observations (company_id, category)",
         "CREATE INDEX IF NOT EXISTS aliases_company ON company_aliases (company_id)",
         "CREATE INDEX IF NOT EXISTS identity_company ON identity_matches (company_id)",
         "CREATE INDEX IF NOT EXISTS sources_company ON sources (company_id)"]),
    (2, ["CREATE INDEX IF NOT EXISTS events_company ON events (company_id, type)",
         "CREATE INDEX IF NOT EXISTS observations_slot ON observations (company_id, category, slot)"]),
    # PR 2.2: an events table made by PR 2.1 (its preview) lacks published_at. ("add column", ...) is skipped
    # when the column is there, as in a table made from TABLES.
    (3, [("add column", "events", "published_at", "{real}")]),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]
DIALECT = {
    "sqlite": {"real": "REAL", "serial": "INTEGER PRIMARY KEY AUTOINCREMENT", "seq": "INTEGER"},
    "postgres": {"real": "DOUBLE PRECISION", "serial": "BIGSERIAL PRIMARY KEY", "seq": "BIGSERIAL"},
}


def schema(dialect):
    statements = []
    for table, (columns, key) in TABLES.items():
        cols = columns.format(**DIALECT[dialect])
        statements.append(f"CREATE TABLE IF NOT EXISTS {table} ({cols}{f', PRIMARY KEY ({key})' if key else ''})")
    return statements


class Store:
    def __init__(self, path=None, url=None):
        """path: a SQLite file. url: a Postgres connection string. With neither,
        DATABASE_URL decides (Postgres if set, else the SQLite file in DB_PATH)."""
        self.url = url or (None if path else config.DATABASE_URL)
        self.dialect = "postgres" if self.url else "sqlite"
        self.path = None if self.url else str(path or config.DB_PATH)
        self._lock = threading.RLock()
        self._conn = None
        self._used = 0.0
        self._pruned = None
        with self._db() as db:
            for statement in schema(self.dialect):
                db.execute(statement)
        self.migrate()

    def migrate(self):
        """Apply the migrations newer than the database's schema_version, each once, in order."""
        with self._db() as db:
            row = db.execute("SELECT data FROM meta WHERE key = ?", ("schema_version",)).fetchone()
            version = json.loads(row["data"]) if row else 0
            for number, statements in MIGRATIONS:
                if number > version:
                    for statement in statements:
                        if isinstance(statement, tuple):
                            self._add_column(db, *statement[1:])
                        else:
                            db.execute(statement)
                    db.execute(self._upsert("meta", ("key", "data"), "key"), ("schema_version", json.dumps(number)))
                    version = number
        return version

    def _add_column(self, db, table, column, kind):
        if self.dialect == "sqlite":
            have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
        else:
            have = {r["column_name"] for r in db.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = ?", (table,)).fetchall()}
        if column not in have:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind.format(**DIALECT[self.dialect])}")

    # --- connections ----------------------------------------------------------
    def _connect(self):
        if self.dialect == "sqlite":
            conn = sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
            return conn
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.url, autocommit=False, row_factory=dict_row, connect_timeout=10,
                               prepare_threshold=None)  # no server-side prepares: works through Neon's pooler

    @contextmanager
    def _db(self):
        """One transaction. SQLite opens a connection per use. Postgres reuses one
        connection per process, checks it after idle periods (Neon closes idle
        connections) and drops it after a connection error so the next use reconnects."""
        with self._lock:
            if self.dialect == "sqlite":
                conn = self._connect()
                try:
                    yield _Cursor(conn, "sqlite")
                    conn.commit()
                finally:
                    conn.close()
                return
            import psycopg
            if self._conn is None or self._conn.closed or (time.time() - self._used > 30 and not self._alive()):
                self._conn = self._connect()
            try:
                yield _Cursor(self._conn, "postgres")
                self._conn.commit()
            except Exception as exc:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                if isinstance(exc, psycopg.OperationalError):
                    self._conn = None
                raise
            finally:
                self._used = time.time()

    def _alive(self):
        try:
            self._conn.execute("SELECT 1")
            self._conn.commit()
            return True
        except Exception:
            return False

    def _upsert(self, table, columns, key):
        cols = ", ".join(columns)
        marks = ", ".join("?" for _ in columns)
        if self.dialect == "sqlite":
            return f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({marks})"
        keys = {k.strip() for k in key.split(",")}
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c not in keys)
        return f"INSERT INTO {table} ({cols}) VALUES ({marks}) ON CONFLICT ({key}) DO UPDATE SET {updates}"

    def _insert_ignore(self, table, columns):
        cols, marks = ", ".join(columns), ", ".join("?" for _ in columns)
        if self.dialect == "sqlite":
            return f"INSERT OR IGNORE INTO {table} ({cols}) VALUES ({marks})"
        return f"INSERT INTO {table} ({cols}) VALUES ({marks}) ON CONFLICT DO NOTHING"

    # --- runs -------------------------------------------------------------
    RUN_COLUMNS = ("id", "created_at", "prompt", "icp", "source", "state", "usage", "researched_on")
    COMPANY_COLUMNS = ("run_id", "position", "domain", "data")

    def create_run(self, prompt, icp, companies, source="live", researched_on=None):
        run_id = uuid.uuid4().hex[:12]
        with self._db() as db:
            db.execute(f"INSERT INTO runs ({', '.join(self.RUN_COLUMNS)}) VALUES (?,?,?,?,?,?,?,?)",
                       (run_id, time.time(), prompt, icp.model_dump_json(), source, "running",
                        json.dumps({"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}), researched_on))
            db.executemany(f"INSERT INTO run_companies ({', '.join(self.COMPANY_COLUMNS)}) VALUES (?,?,?,?)",
                           [(run_id, i, c["domain"], json.dumps(c)) for i, c in enumerate(companies)])
        return run_id

    def runs_since(self, timestamp):
        with self._db() as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM runs WHERE created_at >= ?", (timestamp,)).fetchall()]
        return [self.get_run(i) for i in ids]

    def get_run(self, run_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            companies = [json.loads(r["data"]) for r in db.execute(
                "SELECT data FROM run_companies WHERE run_id = ? ORDER BY position", (run_id,)).fetchall()]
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

    def set_run_icp(self, run_id, icp):
        with self._db() as db:
            db.execute("UPDATE runs SET icp = ? WHERE id = ?", (icp.model_dump_json(), run_id))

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

    def scrape_fetched_at(self, key):
        """When a cached page (or a site's homepage record) was fetched, or None."""
        with self._db() as db:
            row = db.execute("SELECT fetched_at FROM scrape_cache WHERE domain = ?", (key,)).fetchone()
        return row["fetched_at"] if row else None

    def put_scrape(self, domain, data, fetched_at=None):
        with self._db() as db:
            db.execute(self._upsert("scrape_cache", ("domain", "fetched_at", "data"), "domain"),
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
            db.execute(self._upsert("research_cache", ("domain", "criteria_hash", "created_at", "data"),
                                    "domain, criteria_hash"),
                       (domain, criteria_hash, time.time(), json.dumps(data)))

    def add_companies(self, run_id, companies):
        with self._db() as db:
            start = db.execute("SELECT COUNT(*) AS n FROM run_companies WHERE run_id = ?", (run_id,)).fetchone()["n"]
            db.executemany(self._insert_ignore("run_companies", self.COMPANY_COLUMNS),
                           [(run_id, start + i, c["domain"], json.dumps(c)) for i, c in enumerate(companies)])

    def get_meta(self, key):
        with self._db() as db:
            row = db.execute("SELECT data FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row["data"]) if row else None

    def put_meta(self, key, data):
        with self._db() as db:
            db.execute(self._upsert("meta", ("key", "data"), "key"), (key, json.dumps(data)))

    # --- agent conversations (prospect/state.py) ----------------------------
    def get_session(self, session_id):
        with self._db() as db:
            row = db.execute("SELECT data FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def put_session(self, session):
        with self._db() as db:
            db.execute(self._upsert("sessions", ("id", "updated_at", "data"), "id"),
                       (session["id"], time.time(), json.dumps(session)))

    def claim_turn(self, session_id, seconds):
        """Hold the conversation for `seconds`, atomically, unless another request holds it.
        Returns a token for release_turn, or None while it is held. A holder that dies lets go
        when its time runs out."""
        token, now = uuid.uuid4().hex, time.time()
        with self._db() as db:
            row = db.execute(
                "INSERT INTO turn_locks (session, held_until, token) VALUES (?, ?, ?) "
                "ON CONFLICT (session) DO UPDATE SET held_until = excluded.held_until, token = excluded.token "
                "WHERE turn_locks.held_until < ? RETURNING token", (session_id, now + seconds, token, now)).fetchone()
        return token if row and row["token"] == token else None

    def release_turn(self, session_id, token):
        with self._db() as db:
            db.execute("DELETE FROM turn_locks WHERE session = ? AND token = ?", (session_id, token))

    def turn_held(self, session_id):
        with self._db() as db:
            row = db.execute("SELECT held_until FROM turn_locks WHERE session = ?", (session_id,)).fetchone()
        return bool(row) and row["held_until"] > time.time()

    # --- visitor allowances -----------------------------------------------
    def take_allowance(self, day, visitor, kind, limit):
        """Use one of `limit` for this visitor today, atomically. False if none are left."""
        if limit <= 0:
            return False
        with self._db() as db:
            row = db.execute(
                "INSERT INTO visitor_usage (day, visitor, kind, n) VALUES (?, ?, ?, 1) "
                "ON CONFLICT (day, visitor, kind) DO UPDATE SET n = visitor_usage.n + 1 "
                "WHERE visitor_usage.n < ? RETURNING n", (day, visitor, kind, limit)).fetchone()
            if row and self._pruned != day:  # first use of a new day: drop older days
                db.execute("DELETE FROM visitor_usage WHERE day < ?", (day,))
                self._pruned = day
        return row is not None

    def refund_allowance(self, day, visitor, kind):
        with self._db() as db:
            db.execute("UPDATE visitor_usage SET n = n - 1 WHERE day = ? AND visitor = ? AND kind = ? AND n > 0",
                       (day, visitor, kind))

    def allowances_used(self, day, visitor):
        with self._db() as db:
            rows = db.execute("SELECT kind, n FROM visitor_usage WHERE day = ? AND visitor = ?", (day, visitor)).fetchall()
        return {r["kind"]: r["n"] for r in rows}

    # --- contacts ---------------------------------------------------------
    def get_team(self, domain):
        with self._db() as db:
            row = db.execute("SELECT * FROM team_cache WHERE domain = ?", (domain,)).fetchone()
        return json.loads(row["data"]) if row and self._fresh(row["fetched_at"]) else None

    def put_team(self, domain, data):
        with self._db() as db:
            db.execute(self._upsert("team_cache", ("domain", "fetched_at", "data"), "domain"),
                       (domain, time.time(), json.dumps(data)))

    def get_contact_job(self, run_id):
        with self._db() as db:
            row = db.execute("SELECT data FROM contact_jobs WHERE run_id = ?", (run_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def put_contact_job(self, run_id, job):
        with self._db() as db:
            db.execute(self._upsert("contact_jobs", ("run_id", "data"), "run_id"), (run_id, json.dumps(job)))

    def replace_contacts(self, run_id, domain, contacts):
        """A company's contacts for this run, replacing any found earlier."""
        with self._db() as db:
            db.execute("DELETE FROM run_contacts WHERE run_id = ? AND domain = ?", (run_id, domain))
            db.executemany("INSERT INTO run_contacts (run_id, id, domain, position, data) VALUES (?,?,?,?,?)",
                           [(run_id, c["id"], domain, i, json.dumps(c)) for i, c in enumerate(contacts)])

    def contacts(self, run_id):
        order = "rowid" if self.dialect == "sqlite" else "seq"  # insertion order
        with self._db() as db:
            rows = db.execute(f"SELECT data FROM run_contacts WHERE run_id = ? ORDER BY {order}", (run_id,)).fetchall()
        return [json.loads(r["data"]) for r in rows]

    # --- company intelligence (engine 4): plain rows; prospect/companies.py and
    # prospect/observations.py own their meaning. JSON columns are given and returned decoded. ---
    _JSON = {"companies": ("data",), "identity_matches": ("evidence",), "sources": ("meta",),
             "observations": ("value", "evidence"), "coverage_checks": ("sources_used",),
             "events": ("facts",), "signal_coverage": ("sources_used", "counts"),
             "signal_assessments": ("dimensions", "timing")}

    def _encode(self, table, row):
        return {k: (json.dumps(v) if k in self._JSON.get(table, ()) and v is not None else v) for k, v in row.items()}

    def _decode(self, table, row):
        row = dict(row)
        for k in self._JSON.get(table, ()):
            if row.get(k) is not None:
                row[k] = json.loads(row[k])
        return row

    def put_row(self, table, row):
        """Insert or replace one row of a company-intelligence table (every column given)."""
        key = TABLES[table][1]
        row = self._encode(table, row)
        with self._db() as db:
            db.execute(self._upsert(table, tuple(row), key), tuple(row.values()))

    def add_row(self, table, row):
        """Insert one row unless its key is taken. True if it was inserted."""
        row = self._encode(table, row)
        with self._db() as db:
            cur = db.execute(self._insert_ignore(table, tuple(row)), tuple(row.values()))
            return (cur.rowcount or 0) > 0

    def update_rows(self, table, where, **fields):
        """Set fields on the rows matching where ({column: value})."""
        if not fields:
            return
        fields = self._encode(table, fields)
        sets = ", ".join(f"{k} = ?" for k in fields)
        cond = " AND ".join(f"{k} = ?" for k in where)
        with self._db() as db:
            db.execute(f"UPDATE {table} SET {sets} WHERE {cond}", (*fields.values(), *where.values()))

    def rows(self, table, where=None, order=None, **match):
        """Rows of a table: match ({column: value}, None matches NULL), plus where: (SQL with ?, params),
        e.g. ("id IN (?, ?)", ["a", "b"])."""
        conds, params = [], []
        for k, v in match.items():
            if v is None:
                conds.append(f"{k} IS NULL")
            else:
                conds.append(f"{k} = ?")
                params.append(v)
        if where:
            conds.append(where[0])
            params.extend(where[1])
        sql = f"SELECT * FROM {table}" + (f" WHERE {' AND '.join(conds)}" if conds else "") + (
            f" ORDER BY {order}" if order else "")
        with self._db() as db:
            return [self._decode(table, r) for r in db.execute(sql, tuple(params)).fetchall()]

    def row(self, table, **match):
        found = self.rows(table, **match)
        return found[0] if found else None


class _Cursor:
    """Runs `?`-style SQL on either database."""

    def __init__(self, conn, dialect):
        self.conn, self.dialect = conn, dialect

    def _sql(self, sql):
        return sql if self.dialect == "sqlite" else sql.replace("?", "%s")

    def execute(self, sql, params=()):
        if self.dialect == "sqlite":
            return self.conn.execute(sql, params)
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), params)
        return cur

    def executemany(self, sql, rows):
        rows = list(rows)
        if not rows:
            return
        if self.dialect == "sqlite":
            self.conn.executemany(sql, rows)
        else:
            self.conn.cursor().executemany(self._sql(sql), rows)
