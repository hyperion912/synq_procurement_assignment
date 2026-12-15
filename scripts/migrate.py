from pathlib import Path

import psycopg

from app.config import settings


MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

MIGRATION_LOCK_ID = 1001


def migrate() -> None:
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))

    with psycopg.connect(
        settings.migration_database_url,
        autocommit=True,
    ) as conn:
        with conn.transaction():
            conn.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                (MIGRATION_LOCK_ID,),
            )

            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
            """)
        # TODO 2:
        # Find all migration files in sorted order.
        for migration_file in migration_files:
            version = migration_file.name

            with conn.transaction():
                conn.execute(
                    "SELECT pg_advisory_xact_lock(%s)",
                    (MIGRATION_LOCK_ID,),
                )

                existing = conn.execute(
                    """
                    SELECT version
                    FROM schema_migrations
                    WHERE version = %s
                    """,
                    (version,),
                ).fetchone()

                if existing is not None:
                    print(f"Skipping migration: {version}")
                    continue

                print(f"Applying migration: {version}")

                sql = migration_file.read_bytes()

                conn.execute(sql)

                conn.execute(
                    """
                    INSERT INTO schema_migrations (version)
                    VALUES (%s)
                    """,
                    (version,),
                )

            print(f"Applied migration: {version}")


if __name__ == "__main__":
    migrate()
