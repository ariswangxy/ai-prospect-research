import os
import tempfile

# Tests never use a real database file or a real API key.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
# An empty value (not a missing one) so load_dotenv never fills in the real key from .env.
os.environ["OPENAI_API_KEY"] = ""
