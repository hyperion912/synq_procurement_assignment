import re
from dataclasses import dataclass

import psycopg

from app.auth import Identity, Role
from app.schemas import (
    AnswerResponse,
    AnsweredResponse,
    Citation,
    ConflictingEvidenceResponse,
    InsufficientEvidenceResponse,
)


PAYMENT_TERMS_PATTERN = re.compile(r"Payment terms: net ([0-9]+) days\.")


class EvidenceValueError(Exception):
    """Raised when a payment value cannot be safely represented."""


@dataclass(frozen=True, slots=True)
class EvidenceDocument:
    document_id: str
    revision: int
    excerpt: str


@dataclass(frozen=True, slots=True)
class PaymentEvidence:
    document_id: str
    revision: int
    net_days: int
    line: str


def get_allowed_visibility(role: Role) -> list[str]:
    if role == Role.OPERATIONS:
        return ["operations"]

    if role == Role.FINANCE:
        return ["operations", "finance"]

    raise PermissionError("Reader role required")


def normalize_supplier(supplier: str) -> str:
    return supplier.strip().casefold()


def get_current_documents(
    conn: psycopg.Connection,
    identity: Identity,
    supplier: str,
) -> list[EvidenceDocument]:

    allowed_visibility = get_allowed_visibility(identity.role)

    rows = conn.execute(
        """
        SELECT
            r.document_id,
            r.revision,
            r.supplier,
            r.excerpt
        FROM documents d
        JOIN document_revisions r
            ON d.company_id = r.company_id
            AND d.document_id = r.document_id
            AND d.current_revision = r.revision
        WHERE d.company_id = %s
            AND r.operation = 'upsert'
            AND r.visibility = ANY(%s)
        ORDER BY r.document_id
        """,
        (identity.company_id, allowed_visibility),
    ).fetchall()

    normalized_supplier = normalize_supplier(supplier)

    documents: list[EvidenceDocument] = []

    for document_id, revision, stored_supplier, excerpt in rows:
        if normalize_supplier(stored_supplier) != normalized_supplier:
            continue

        documents.append(
            EvidenceDocument(
                document_id=document_id,
                revision=revision,
                excerpt=excerpt,
            )
        )

    return documents


def extract_payment_evidence(
    document: EvidenceDocument,
) -> list[PaymentEvidence]:

    evidence: list[PaymentEvidence] = []

    for line in document.excerpt.splitlines():
        match = PAYMENT_TERMS_PATTERN.fullmatch(line)

        if match is None:
            continue

        digits = match.group(1).lstrip("0")

        if not digits:
            continue

        try:
            net_days = int(digits)
        except ValueError:
            raise EvidenceValueError(
                "Payment value cannot be represented") from None

        evidence.append(
            PaymentEvidence(
                document_id=document.document_id,
                revision=document.revision,
                net_days=net_days,
                line=line,
            )
        )

    return evidence


def collect_evidence(
    documents: list[EvidenceDocument],
) -> list[PaymentEvidence]:

    evidence: list[PaymentEvidence] = []

    for document in documents:
        evidence.extend(extract_payment_evidence(document))

    return evidence


def build_citations(
    evidence: list[PaymentEvidence],
) -> list[Citation]:

    return [
        Citation(
            document_id=item.document_id,
            revision=item.revision,
            line=item.line,
        )
        for item in evidence
    ]


def resolve_evidence(
    evidence: list[PaymentEvidence],
) -> AnswerResponse:

    if not evidence:
        return InsufficientEvidenceResponse()

    citations = build_citations(evidence)

    unique_terms = {item.net_days for item in evidence}

    if len(unique_terms) > 1:
        return ConflictingEvidenceResponse(
            citations=citations,
        )

    return AnsweredResponse(
        net_days=evidence[0].net_days,
        citations=citations,
    )


def answer_question(
    conn: psycopg.Connection,
    identity: Identity,
    supplier: str,
) -> AnswerResponse:

    documents = get_current_documents(
        conn,
        identity,
        supplier,
    )

    evidence = collect_evidence(documents)

    return resolve_evidence(evidence)
