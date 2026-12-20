from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy.engine import URL


def _clean_postgres_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for key in tuple(environment):
        if key.startswith("PG") or key == "CHATBOT_TEST_DATABASE_URL":
            environment.pop(key, None)
    return environment


def _run_quietly(command: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, env=environment, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = result.stderr.strip() if result.stderr.strip() else "no diagnostic output"
        raise RuntimeError(
            f"Temporary PostgreSQL setup command failed: {Path(command[0]).name}: {detail}"
        )
    return result


def main(test_module: str = "tests/test_postgres_concurrency.py") -> int:
    required = {name: shutil.which(name) for name in ("postgres", "initdb", "pg_ctl", "createdb")}
    missing = [name for name, path in required.items() if path is None]
    if missing:
        print(f"Missing local PostgreSQL tools: {', '.join(missing)}", file=sys.stderr)
        return 2

    assert all(required.values())
    initdb_bin = required["initdb"]
    pg_ctl_bin = required["pg_ctl"]
    createdb_bin = required["createdb"]
    base_environment = _clean_postgres_environment()

    version_output = {
        name: subprocess.run(
            [path, "--version"],
            env=base_environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        for name, path in required.items()
    }
    versions = {
        name: output.split("(PostgreSQL) ", 1)[-1]
        for name, output in version_output.items()
    }
    if len(set(versions.values())) != 1:
        print("Local PostgreSQL utility versions do not match; refusing to create a cluster.", file=sys.stderr)
        return 2

    token = secrets.token_hex(8)
    database_name = f"chatbot_test_{token}"
    username = f"chatbot_test_{token}"
    password = secrets.token_urlsafe(32)

    with tempfile.TemporaryDirectory(prefix="chatbot-pg-test-") as temporary_root:
        root = Path(temporary_root)
        data_directory = root / "data"
        socket_directory = root / "socket"
        socket_directory.mkdir(mode=0o700)
        marker = socket_directory / ".chatbot-disposable-pg-cluster"
        marker.write_text("temporary local test cluster\n", encoding="utf-8")
        marker.chmod(0o600)
        password_file = root / "initdb-password"
        password_file.write_text(password + "\n", encoding="utf-8")
        password_file.chmod(0o600)
        server_log = root / "postgres.log"
        initialized = False
        started = False
        try:
            _run_quietly(
                [
                    initdb_bin,
                    "-D",
                    str(data_directory),
                    "-U",
                    username,
                    "--pwfile",
                    str(password_file),
                    "--auth-local=scram-sha-256",
                    "--auth-host=scram-sha-256",
                    "--no-instructions",
                ],
                base_environment,
            )
            initialized = True
            password_file.unlink(missing_ok=True)

            config_path = data_directory / "postgresql.conf"
            escaped_socket_path = str(socket_directory).replace("'", "''")
            with config_path.open("a", encoding="utf-8") as config:
                config.write(
                    "\nlisten_addresses = ''\n"
                    f"unix_socket_directories = '{escaped_socket_path}'\n"
                    "port = 5432\n"
                )

            _run_quietly(
                [pg_ctl_bin, "-D", str(data_directory), "-l", str(server_log), "-w", "-t", "30", "start"],
                base_environment,
            )
            started = True

            database_environment = base_environment.copy()
            database_environment["PGHOST"] = str(socket_directory)
            database_environment["PGPORT"] = "5432"
            database_environment["PGUSER"] = username
            database_environment["PGPASSWORD"] = password
            _run_quietly([createdb_bin, database_name], database_environment)

            database_url = URL.create(
                "postgresql+psycopg",
                username=username,
                password=password,
                database=database_name,
                query={"host": str(socket_directory), "port": "5432"},
            ).render_as_string(hide_password=False)
            test_environment = base_environment.copy()
            test_environment["CHATBOT_TEST_DATABASE_URL"] = database_url

            print(f"Disposable PostgreSQL version: {versions['postgres']}")
            print("Network listening is disabled; tests use the private temporary Unix socket.")
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", test_module],
                cwd=Path(__file__).resolve().parents[1],
                env=test_environment,
                check=False,
            )
            return result.returncode
        finally:
            if initialized:
                stop = subprocess.run(
                    [pg_ctl_bin, "-D", str(data_directory), "-m", "immediate", "-w", "-t", "30", "stop"],
                    env=base_environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if stop.returncode != 0 and started:
                    raise RuntimeError("Could not stop the temporary PostgreSQL instance cleanly.")


if __name__ == "__main__":
    raise SystemExit(main())
