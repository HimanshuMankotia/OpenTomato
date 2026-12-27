"""Apply versioned SQL files once, serialized even when two deploys start together."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


def migration_files():
    return sorted((Path(__file__).resolve().parents[1] / "migrations").glob("*.sql"))


def migrate():
    from scripts.kitchens import seed

    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext('opentomato-migrate'))")
        c.execute("CREATE TABLE IF NOT EXISTS tomato_schema (version text primary key)")
        for file in migration_files():
            if c.execute(
                "INSERT INTO tomato_schema VALUES(%s) ON CONFLICT DO NOTHING RETURNING version",
                (file.name,),
            ).fetchone():
                c.execute(file.read_text(encoding="utf8"))
                print("Applied", file.name)
        seed(c)


if __name__ == "__main__":
    migrate()
