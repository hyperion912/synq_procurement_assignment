import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas import (
    DocumentEvent,
    UpsertEvent,
    WithdrawEvent,
    MAX_REVISION,
)


adapter = TypeAdapter(DocumentEvent)


@pytest.fixture
def upsert_payload():
    return {
        "event_id": "e1",
        "document_id": "d1",
        "revision": 1,
        "operation": "upsert",
        "supplier": "Kite Bearings",
        "visibility": "operations",
        "excerpt": "Payment terms: net 30 days.",
    }


@pytest.fixture
def withdraw_payload():
    return {
        "event_id": "e2",
        "document_id": "d1",
        "revision": 2,
        "operation": "withdraw",
    }


def test_valid_upsert(upsert_payload):
    event = adapter.validate_python(upsert_payload)

    assert isinstance(event, UpsertEvent)
    assert event.supplier == "Kite Bearings"
    assert event.revision == 1
    assert event.operation == "upsert"


def test_valid_withdrawal(withdraw_payload):
    event = adapter.validate_python(withdraw_payload)

    assert isinstance(event, WithdrawEvent)
    assert event.operation == "withdraw"
    assert event.revision == 2


@pytest.mark.parametrize(
    "revision",
    [
        0,
        -1,
        "1",
        1.0,
        True,
        None,
        MAX_REVISION + 1,
    ],
)
def test_invalid_revision(upsert_payload, revision):
    upsert_payload["revision"] = revision

    with pytest.raises(ValidationError):
        adapter.validate_python(upsert_payload)
