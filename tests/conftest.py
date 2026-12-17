from app.auth import Identity, Role
import app.main as main
from fastapi.testclient import TestClient
import os
import subprocess
import sys

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import settings


@pytest.fixture(scope="session")
def test_database_url():
    config = conninfo_to_dict(settings.migration_database_url)

    if config.get("host") not in ("localhost", "127.0.0.1"):
        raise RuntimeError("Integration tests require local PostgreSQL")

    if config.get("hostaddr") not in (None, "127.0.0.1", "::1"):
        raise RuntimeError("Integration tests require local PostgreSQL")

    url = make_conninfo(
        settings.migration_database_url,
        dbname="synq_procurement_test",
    )

    # Run our existing versioned migrations on the test database.
    subprocess.run(
        [sys.executable, "-m", "scripts.migrate"],
        env={
            **os.environ,
            "MIGRATION_DATABASE_URL": url,
        },
        check=True,
    )

    return url


@pytest.fixture
def db_conn(test_database_url):
    with psycopg.connect(
        test_database_url,
        autocommit=True,
    ) as conn:
        row = conn.execute("SELECT current_database()").fetchone()

        if row != ("synq_procurement_test",):
            raise RuntimeError("Unsafe test database")

        conn.execute(
            """
            TRUNCATE TABLE
                events,
                documents,
                document_revisions
            """
        )

        yield conn


@pytest.fixture
def api_client(db_conn, test_database_url, monkeypatch):
    monkeypatch.setattr(
        settings,
        "database_url",
        test_database_url,
    )

    identities = {
        f"{company}-{role.value}": Identity(
            name=f"{company}-{role.value}",
            company_id=company,
            role=role,
        )
        for company in ("alder", "birch")
        for role in (
            Role.FEED,
            Role.OPERATIONS,
            Role.FINANCE,
        )
    }

    monkeypatch.setattr(
        main,
        "load_identities",
        lambda: identities,
    )

    with TestClient(main.app) as client:
        yield client
