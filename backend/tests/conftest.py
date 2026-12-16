import os
import tempfile

# Tests never use a real database file or a real API key.
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("OPENAI_API_KEY", None)
