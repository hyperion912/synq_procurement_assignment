from enum import StrEnum

import psycopg
from psycopg.types.json import Jsonb

from app.schemas import DocumentEvent, UpsertEvent


class IngestionStatus(StrEnum):
    APPLIED = "applied"
    STALE = "stale"
    RETRY = "retry"
    DUPLICATE_REVISION = "duplicate_revision"


class EventConflictError(Exception):
    pass


class RevisionConflictError(Exception):
    pass


def lock_company(
    conn: psycopg.Connection,
    company_id: str,
) -> None:
    row = conn.execute(
        """
        SELECT id
        FROM companies
        WHERE id = %s
        FOR UPDATE
        """,
        (company_id,),
    ).fetchone()

    if row is None:
        raise RuntimeError("Unknown company")


def check_existing_event(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
) -> IngestionStatus | None:

    row = conn.execute(
        """
        SELECT payload
        FROM events
        WHERE company_id = %s AND event_id = %s
        """,
        (company_id, event.event_id),
    ).fetchone()

    if row is None:
        return None

    stored_payload = row[0]

    if stored_payload == event.model_dump(mode="json"):
        return IngestionStatus.RETRY

    raise EventConflictError("Event ID already used with different payload")


def get_business_fields(
    event: DocumentEvent,
) -> tuple[str, str | None, str | None, str | None]:

    if isinstance(event, UpsertEvent):
        return (
            event.operation,
            event.supplier,
            event.visibility,
            event.excerpt,
        )

    return (
        event.operation,
        None,
        None,
        None,
    )


def check_existing_revision(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
) -> IngestionStatus | None:

    stored_tuple = conn.execute(
        """
    SELECT operation, supplier, visibility, excerpt
    FROM document_revisions
    WHERE company_id = %s
      AND document_id = %s
      AND revision = %s
    """,
        (
            company_id,
            event.document_id,
            event.revision,
        ),
    ).fetchone()

    if stored_tuple is None:
        return None

    if stored_tuple == get_business_fields(event):
        return IngestionStatus.DUPLICATE_REVISION

    raise RevisionConflictError(
        "Revision already exists with different business fields"
    )


def insert_revision(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
) -> None:
    conn.execute(
        """
        INSERT INTO document_revisions (
            company_id,
            document_id,
            revision,
            operation,
            supplier,
            visibility,
            excerpt
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            company_id,
            event.document_id,
            event.revision,
            *get_business_fields(event),
        ),
    )


def update_current_document(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
) -> IngestionStatus:

    row = conn.execute(
        """
    INSERT INTO documents (
        company_id,
        document_id,
        current_revision
    )
    VALUES (%s, %s, %s)

    ON CONFLICT (company_id, document_id)
    DO UPDATE SET
        current_revision = EXCLUDED.current_revision

    WHERE EXCLUDED.current_revision > documents.current_revision

    RETURNING current_revision;
     """,
        (company_id, event.document_id, event.revision),
    ).fetchone()

    if row is None:
        return IngestionStatus.STALE

    return IngestionStatus.APPLIED


def record_event(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
    status: IngestionStatus,
) -> None:
    payload = Jsonb(event.model_dump(mode="json"))

    conn.execute(
        """
        INSERT INTO events (
            company_id,
            event_id,
            payload,
            original_status
        )
        VALUES (%s, %s, %s, %s)
        """,
        (company_id, event.event_id, payload, status.value),
    )


def ingest_event(
    conn: psycopg.Connection,
    company_id: str,
    event: DocumentEvent,
) -> IngestionStatus:

    with conn.transaction():
        lock_company(conn, company_id)

        existing_event = check_existing_event(conn, company_id, event)

        if existing_event is not None:
            return existing_event

        existing_revision = check_existing_revision(conn, company_id, event)

        if existing_revision is not None:
            record_event(conn, company_id, event, existing_revision)
            return existing_revision

        insert_revision(conn, company_id, event)

        status = update_current_document(conn, company_id, event)

        record_event(conn, company_id, event, status)

        return status
