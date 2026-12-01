import os
import sys
from pathlib import Path

# Set test settings and import path before loading the application modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-that-is-long-enough-123456"
os.environ["OPENAI_API_KEY"] = "test-only-key"
os.environ["AI_CHAT_RATE_LIMIT_PER_MINUTE"] = "10"
