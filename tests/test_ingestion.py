from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest

import app.ingestion as ingestion
from app.ingestion import (
    EventConflictError,
    IngestionStatus,
    RevisionConflictError,
    ingest_event,
)
from app.schemas import DocumentEvent, UpsertEvent, WithdrawEvent


def make_upsert(
    event_id: str = "e1",
    document_id: str = "d1",
    revision: int = 1,
    net_days: int = 30,
    supplier: str = "Kite Bearings",
    visibility: str = "operations",
) -> UpsertEvent:
    return UpsertEvent(
        event_id=event_id,
        document_id=document_id,
        revision=revision,
        operation="upsert",
        supplier=supplier,
        visibility=visibility,
        excerpt=f"Payment terms: net {net_days} days.",
    )


def test_apply_new_event(db_conn):
    event = make_upsert()

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.APPLIED

    assert db_conn.execute(
        """
        SELECT current_revision
        FROM documents
        WHERE company_id = %s AND document_id = %s
        """,
        ("alder", "d1"),
    ).fetchone() == (1,)

    assert db_conn.execute(
        """
        SELECT original_status
        FROM events
        WHERE company_id = %s AND event_id = %s
        """,
        ("alder", "e1"),
    ).fetchone() == ("applied",)


def test_event_retry(db_conn):
    event = make_upsert()

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.APPLIED

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.RETRY

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)


def test_event_id_conflict(db_conn):
    original = make_upsert(net_days=30)
    conflicting = make_upsert(net_days=90)

    ingest_event(db_conn, "alder", original)

    with pytest.raises(EventConflictError):
        ingest_event(db_conn, "alder", conflicting)

    assert db_conn.execute(
        """
        SELECT excerpt
        FROM document_revisions
        WHERE company_id = %s
          AND document_id = %s
          AND revision = %s
        """,
        ("alder", "d1", 1),
    ).fetchone() == ("Payment terms: net 30 days.",)

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)


def test_duplicate_revision(db_conn):
    original = make_upsert(event_id="e1")
    duplicate = make_upsert(event_id="e2")

    ingest_event(db_conn, "alder", original)

    assert (
        ingest_event(db_conn, "alder", duplicate) == IngestionStatus.DUPLICATE_REVISION
    )

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    assert ingest_event(db_conn, "alder", duplicate) == IngestionStatus.RETRY


def test_historical_revision_conflict(db_conn):
    ingest_event(
        db_conn,
        "alder",
        make_upsert(event_id="e1", revision=1, net_days=30),
    )

    ingest_event(
        db_conn,
        "alder",
        make_upsert(event_id="e2", revision=5, net_days=60),
    )

    conflicting = make_upsert(
        event_id="e3",
        revision=1,
        net_days=90,
    )

    with pytest.raises(RevisionConflictError):
        ingest_event(db_conn, "alder", conflicting)

    assert db_conn.execute("SELECT current_revision FROM documents").fetchone() == (5,)

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)

    assert db_conn.execute(
        """
        SELECT excerpt
        FROM document_revisions
        WHERE revision = 1
        """
    ).fetchone() == ("Payment terms: net 30 days.",)


def test_out_of_order_revisions(db_conn):
    newer = make_upsert(
        event_id="e1",
        revision=5,
        net_days=60,
    )

    older = make_upsert(
        event_id="e2",
        revision=2,
        net_days=30,
    )

    assert ingest_event(db_conn, "alder", newer) == IngestionStatus.APPLIED

    assert ingest_event(db_conn, "alder", older) == IngestionStatus.STALE

    assert db_conn.execute("SELECT current_revision FROM documents").fetchone() == (5,)

    assert db_conn.execute(
        """
        SELECT revision
        FROM document_revisions
        ORDER BY revision
        """
    ).fetchall() == [(2,), (5,)]

    assert db_conn.execute(
        """
        SELECT original_status
        FROM events
        WHERE event_id = 'e2'
        """
    ).fetchone() == ("stale",)

    assert ingest_event(db_conn, "alder", older) == IngestionStatus.RETRY


def test_withdrawal_prevents_stale_resurrection(db_conn):
    ingest_event(
        db_conn,
        "alder",
        make_upsert(event_id="e1", revision=1),
    )

    withdrawal = WithdrawEvent(
        event_id="e2",
        document_id="d1",
        revision=5,
        operation="withdraw",
    )

    assert ingest_event(db_conn, "alder", withdrawal) == IngestionStatus.APPLIED

    stale = make_upsert(event_id="e3", revision=3)

    assert ingest_event(db_conn, "alder", stale) == IngestionStatus.STALE

    row = db_conn.execute(
        """
        SELECT
            d.current_revision,
            r.operation,
            r.supplier,
            r.visibility,
            r.excerpt
        FROM documents d
        JOIN document_revisions r
          ON d.company_id = r.company_id
         AND d.document_id = r.document_id
         AND d.current_revision = r.revision
        """
    ).fetchone()

    assert row == (5, "withdraw", None, None, None)


def test_higher_revision_restores_document(db_conn):
    withdrawal = WithdrawEvent(
        event_id="e1",
        document_id="d1",
        revision=5,
        operation="withdraw",
    )

    assert ingest_event(db_conn, "alder", withdrawal) == IngestionStatus.APPLIED

    restored = make_upsert(
        event_id="e2",
        revision=6,
        net_days=45,
    )

    assert ingest_event(db_conn, "alder", restored) == IngestionStatus.APPLIED

    row = db_conn.execute(
        """
        SELECT d.current_revision, r.operation, r.excerpt
        FROM documents d
        JOIN document_revisions r
          ON d.company_id = r.company_id
         AND d.document_id = r.document_id
         AND d.current_revision = r.revision
        """
    ).fetchone()

    assert row == (
        6,
        "upsert",
        "Payment terms: net 45 days.",
    )


def test_company_isolation(db_conn):
    alder_event = make_upsert(net_days=30)
    birch_event = make_upsert(net_days=90)

    assert ingest_event(db_conn, "alder", alder_event) == IngestionStatus.APPLIED

    assert ingest_event(db_conn, "birch", birch_event) == IngestionStatus.APPLIED

    rows = db_conn.execute(
        """
        SELECT company_id, excerpt
        FROM document_revisions
        ORDER BY company_id
        """
    ).fetchall()

    assert rows == [
        ("alder", "Payment terms: net 30 days."),
        ("birch", "Payment terms: net 90 days."),
    ]

    assert ingest_event(db_conn, "alder", alder_event) == IngestionStatus.RETRY

    assert ingest_event(db_conn, "birch", birch_event) == IngestionStatus.RETRY

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)


def test_atomic_rollback(db_conn, monkeypatch):
    event = make_upsert()

    original_record_event = ingestion.record_event

    def failing_record_event(conn, company_id, event, status):
        original_record_event(conn, company_id, event, status)
        conn.execute("SELECT 1 / 0")

    with monkeypatch.context() as patch:
        patch.setattr(
            ingestion,
            "record_event",
            failing_record_event,
        )

        with pytest.raises(psycopg.errors.DivisionByZero):
            ingest_event(db_conn, "alder", event)

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)

    assert db_conn.execute("SELECT COUNT(*) FROM documents").fetchone() == (0,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (0,)

    print("Database error injected successfully")
    print("Events: 0, Documents: 0, Revisions: 0")

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.APPLIED

    assert ingest_event(db_conn, "alder", event) == IngestionStatus.RETRY

    print("Event safely reapplied after rollback")


def run_concurrent_ingestion(
    database_url: str,
    event_a: DocumentEvent,
    event_b: DocumentEvent,
) -> tuple[str, str]:
    barrier = Barrier(2)

    def worker(event: DocumentEvent) -> str:
        with psycopg.connect(
            database_url,
            autocommit=True,
            connect_timeout=5,
        ) as conn:
            conn.execute("SET statement_timeout = '5s'")

            barrier.wait(timeout=10)

            try:
                return ingest_event(conn, "alder", event).value

            except EventConflictError:
                return "event_conflict"

            except RevisionConflictError:
                return "revision_conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        future_a = executor.submit(worker, event_a)
        future_b = executor.submit(worker, event_b)

        return (
            future_a.result(timeout=15),
            future_b.result(timeout=15),
        )


def test_concurrent_retry(db_conn, test_database_url):
    event = make_upsert()

    statuses = run_concurrent_ingestion(
        test_database_url,
        event,
        event,
    )

    assert sorted(statuses) == sorted(["applied", "retry"])

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    final_state = db_conn.execute("SELECT current_revision FROM documents").fetchone()

    assert final_state == (1,)

    print(f"Concurrent statuses: {statuses}")
    print(f"Final revision: {final_state[0]}")


def test_concurrent_duplicate_revision(db_conn, test_database_url):
    event_a = make_upsert(event_id="e1")
    event_b = make_upsert(event_id="e2")

    statuses = run_concurrent_ingestion(
        test_database_url,
        event_a,
        event_b,
    )

    assert sorted(statuses) == sorted(
        [
            "applied",
            "duplicate_revision",
        ]
    )

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    final_state = db_conn.execute("SELECT current_revision FROM documents").fetchone()

    assert final_state == (1,)

    print(f"Concurrent statuses: {statuses}")
    print(f"Final revision: {final_state[0]}")


def test_concurrent_revision_ordering(db_conn, test_database_url):
    older = make_upsert(
        event_id="e1",
        revision=3,
        net_days=30,
    )

    newer = make_upsert(
        event_id="e2",
        revision=5,
        net_days=60,
    )

    older_status, newer_status = run_concurrent_ingestion(
        test_database_url,
        older,
        newer,
    )

    assert newer_status == "applied"
    assert older_status in ("applied", "stale")

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (2,)

    assert db_conn.execute(
        """
        SELECT revision
        FROM document_revisions
        ORDER BY revision
        """
    ).fetchall() == [(3,), (5,)]

    final_state = db_conn.execute("SELECT current_revision FROM documents").fetchone()

    assert final_state == (5,)

    print(f"Older revision status: {older_status}")
    print(f"Newer revision status: {newer_status}")
    print(f"Final revision: {final_state[0]}")


def test_concurrent_event_id_conflict(db_conn, test_database_url):
    event_a = make_upsert(
        event_id="e1",
        document_id="d1",
        net_days=30,
    )

    event_b = make_upsert(
        event_id="e1",
        document_id="d2",
        net_days=60,
    )

    statuses = run_concurrent_ingestion(
        test_database_url,
        event_a,
        event_b,
    )

    assert sorted(statuses) == sorted(
        [
            "applied",
            "event_conflict",
        ]
    )

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    rows = db_conn.execute("SELECT document_id FROM documents").fetchall()

    assert len(rows) == 1

    expected_document = "d1" if statuses[0] == "applied" else "d2"

    assert rows == [(expected_document,)]

    print(f"Concurrent statuses: {statuses}")
    print(f"Accepted document: {expected_document}")


def test_concurrent_revision_conflict(db_conn, test_database_url):
    event_a = make_upsert(
        event_id="e1",
        revision=1,
        net_days=30,
    )

    event_b = make_upsert(
        event_id="e2",
        revision=1,
        net_days=60,
    )

    statuses = run_concurrent_ingestion(
        test_database_url,
        event_a,
        event_b,
    )

    assert sorted(statuses) == sorted(
        [
            "applied",
            "revision_conflict",
        ]
    )

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (1,)

    assert db_conn.execute("SELECT COUNT(*) FROM document_revisions").fetchone() == (1,)

    expected_excerpt = event_a.excerpt if statuses[0] == "applied" else event_b.excerpt

    final_state = db_conn.execute(
        """
        SELECT d.current_revision, r.excerpt
        FROM documents d
        JOIN document_revisions r
          ON d.company_id = r.company_id
         AND d.document_id = r.document_id
         AND d.current_revision = r.revision
        """
    ).fetchone()

    assert final_state == (1, expected_excerpt)

    print(f"Concurrent statuses: {statuses}")
    print(f"Final state: {final_state}")
