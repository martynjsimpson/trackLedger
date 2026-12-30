"""Runs the whole backend test suite in parts, side by side, each with its own database.

Usage, from backend/: uv run python ../scripts/test-backend-in-parts.py <report directory> [parts]

TRACKLEDGER_TEST_DATABASE_URL names the server and a database that exists. The parts use new databases
beside it, so they cannot disturb each other. Every test file goes into exactly one part.
"""

import os
import subprocess
import sys
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

reports = Path(sys.argv[1]).resolve()
count = int(sys.argv[2]) if len(sys.argv) > 2 else 4
url = make_url(os.environ["TRACKLEDGER_TEST_DATABASE_URL"])

# Largest first, each to the part with the least so far. Size stands in for time.
parts: list[list[Path]] = [[] for _ in range(count)]
for file in sorted(Path("tests").rglob("test_*.py"), key=lambda f: (-f.stat().st_size, f)):
    min(parts, key=lambda part: sum(f.stat().st_size for f in part)).append(file)
if not all(parts):
    sys.exit("There are fewer test files than parts.")

running = []
plain = url.set(drivername="postgresql").render_as_string(hide_password=False)
with psycopg.connect(plain, autocommit=True) as connection:
    for number, files in enumerate(parts):
        database = f"{url.database}_part{number}"
        connection.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        connection.execute(f'CREATE DATABASE "{database}"')
        log = reports / f"part{number}.log"
        environment = {
            **os.environ,
            "TRACKLEDGER_TEST_DATABASE_URL": url.set(database=database).render_as_string(
                hide_password=False
            ),
            "COVERAGE_FILE": str(reports / f".coverage.part{number}"),
        }
        command = [
            sys.executable, "-m", "pytest", "-v", "--cov", "--cov-report=",
            "-o", f"cache_dir={reports / f'cache{number}'}",
            f"--junitxml={reports / f'part{number}.xml'}", *map(str, files),
        ]  # fmt: skip
        with log.open("w") as output:
            process = subprocess.Popen(
                command, env=environment, stdout=output, stderr=subprocess.STDOUT
            )
        running.append((number, log, process))

failed = False
for number, log, process in running:
    code = process.wait()
    failed |= code != 0
    lines = log.read_text().splitlines()
    print(f"Part {number + 1} of {count}: {'passed' if code == 0 else f'FAILED ({code})'}")
    print("\n".join(lines if code else lines[-3:]), flush=True)

subprocess.run([sys.executable, "-m", "coverage", "combine", "-q", str(reports)], check=True)
subprocess.run([sys.executable, "-m", "coverage", "report"], check=True)
sys.exit(failed)
