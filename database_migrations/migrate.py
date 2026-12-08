import argparse
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
import os


MIGRATIONS_DIR = Path(__file__).resolve().parent


def connect():
    load_dotenv()
    url = os.getenv("DATABASE_URL")

    if not url:
        sys.exit("DATABASE_URL is not set in .env")

    options = {} if "sslmode=" in url else {"sslmode": "prefer"}
    return psycopg.connect(url, autocommit=True, connect_timeout=15, **options)


def applied_versions(conn) -> set[str]:
    exists = conn.execute(
        "select to_regclass('public.schema_migrations') is not null"
    ).fetchone()[0]

    if not exists:
        return set()

    return {row[0] for row in conn.execute("select version from schema_migrations")}


def main():
    parser = argparse.ArgumentParser(description="Apply database migrations.")
    parser.add_argument("--status", action="store_true", help="only show status")
    args = parser.parse_args()

    files = sorted(MIGRATIONS_DIR.glob("*.sql"))

    with connect() as conn:
        done = applied_versions(conn)
        pending = [path for path in files if path.stem not in done]

        for path in files:
            print(f"  [{'applied' if path.stem in done else 'pending'}] {path.name}")

        if args.status or not pending:
            print("Nothing to apply." if not pending else f"{len(pending)} pending.")
            return

        for path in pending:
            print(f"Applying {path.name} ...")
            conn.execute(path.read_text(encoding="utf-8"))

            conn.execute(
                "insert into schema_migrations (version) values (%s) "
                "on conflict (version) do nothing",
                (path.stem,),
            )

        print(f"Applied {len(pending)} migration(s).")


if __name__ == "__main__":
    main()
