import pytest

from app.answers import (
    EvidenceDocument,
    extract_payment_evidence,
    resolve_evidence,
)


@pytest.mark.parametrize(
    "excerpt, expected",
    [
        ("Payment terms: net 30 days.", [30]),
        ("Payment terms: net 120 days.", [120]),
        ("Payment terms: net 030 days.", [30]),
        ("Payment terms: net 0 days.", []),
        ("Payment terms: net -30 days.", []),
        ("Payment terms: net 30.5 days.", []),
        ("Payment terms: net 30 days", []),
        ("Old: Payment terms: net 30 days.", []),
        ("Payment terms: net 30 days. Cancelled.", []),
        (" Payment terms: net 30 days.", []),
        ("", []),
        ("No payment information available.", []),
        (
            "Agreement\nPayment terms: net 30 days.",
            [30],
        ),
        (
            "Payment terms: net 30 days.\nPayment terms: net 60 days.",
            [30, 60],
        ),
    ],
)
def test_extract_payment_evidence(excerpt, expected):
    document = EvidenceDocument(
        document_id="d1",
        revision=3,
        excerpt=excerpt,
    )

    evidence = extract_payment_evidence(document)

    assert [item.net_days for item in evidence] == expected


def test_preserve_exact_citation():
    document = EvidenceDocument(
        document_id="d1",
        revision=5,
        excerpt="Agreement\nPayment terms: net 030 days.",
    )

    evidence = extract_payment_evidence(document)

    assert len(evidence) == 1
    assert evidence[0].document_id == "d1"
    assert evidence[0].revision == 5
    assert evidence[0].net_days == 30
    assert evidence[0].line == "Payment terms: net 030 days."


def test_conflicting_terms_in_same_document():
    document = EvidenceDocument(
        document_id="d1",
        revision=1,
        excerpt=("Payment terms: net 30 days.\nPayment terms: net 60 days."),
    )

    evidence = extract_payment_evidence(document)
    response = resolve_evidence(evidence)

    assert response.status == "conflicting_evidence"
    assert len(response.citations) == 2
    assert "net_days" not in response.model_dump()
