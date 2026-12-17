import pytest
import psycopg

from app.ingestion import (
    ingest_event,
    IngestionStatus,
    EventConflictError,
    RevisionConflictError,
)

from app.schemas import UpsertEvent, WithdrawEvent


def make_upsert(
    event_id: str = "e1",
    document_id: str = "d1",
    revision: int = 1,
    net_days: int = 30,
) -> UpsertEvent:
    return UpsertEvent(
        event_id=event_id,
        document_id=document_id,
        revision=revision,
        operation="upsert",
        supplier="Kite Bearings",
        visibility="operations",
        excerpt=f"Payment terms: net {net_days} days.",
    )


def test_apply_new_event(db_conn):
    event = make_upsert()

    status = ingest_event(db_conn, "alder", event)

    assert status == IngestionStatus.APPLIED

    row = db_conn.execute(
        """
        SELECT current_revision
        FROM documents
        WHERE company_id = %s
          AND document_id = %s
        """,
        ("alder", "d1"),
    ).fetchone()

    assert row == (1,)

    row = db_conn.execute(
        """
        SELECT original_status
        FROM events
        WHERE company_id = %s
          AND event_id = %s
        """,
        ("alder", "e1"),
    ).fetchone()

    assert row == ("applied",)


def test_event_retry(db_conn):
    event = make_upsert()

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.APPLIED

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.RETRY

    row = db_conn.execute("SELECT COUNT(*) FROM events").fetchone()

    assert row == (1,)

    row = db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone()

    assert row == (1,)


def test_event_id_conflict(db_conn):
    original = make_upsert(net_days=30)
    conflicting = make_upsert(net_days=90)

    ingest_event(db_conn, "alder", original)

    with pytest.raises(EventConflictError):
        ingest_event(db_conn, "alder", conflicting)

    row = db_conn.execute(
        """
        SELECT excerpt
        FROM document_revisions
        WHERE company_id = %s
          AND document_id = %s
          AND revision = %s
        """,
        ("alder", "d1", 1),
    ).fetchone()

    assert row == ("Payment terms: net 30 days.",)

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)


def test_duplicate_revision(db_conn):
    original = make_upsert(event_id="e1")
    duplicate = make_upsert(event_id="e2")

    ingest_event(db_conn, "alder", original)

    status = ingest_event(db_conn, "alder", duplicate)

    assert status == IngestionStatus.DUPLICATE_REVISION

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)

    assert db_conn.execute(
        "SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    assert ingest_event(db_conn, "alder", duplicate) == IngestionStatus.RETRY
