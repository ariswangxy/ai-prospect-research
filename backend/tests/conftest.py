import os
import tempfile

# Tests never use a real database file or a real API key.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
# Postgres only when a test run asks for it explicitly (TEST_DATABASE_URL); never a URL from .env.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
os.environ["POSTGRES_URL"] = ""
# An empty value (not a missing one) so load_dotenv never fills in the real key from .env.
os.environ["OPENAI_API_KEY"] = ""
