"""Run migration/session integration tests on a disposable local PostgreSQL cluster."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.run_postgres_concurrency_tests import main


if __name__ == "__main__":
    raise SystemExit(main("tests/test_postgres_migrations.py"))
