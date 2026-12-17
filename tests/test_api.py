import pytest


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_event(
    event_id="e1",
    document_id="d1",
    revision=1,
    supplier="Kite Bearings",
    visibility="operations",
    net_days=30,
):
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "upsert",
        "supplier": supplier,
        "visibility": visibility,
        "excerpt": f"Payment terms: net {net_days} days.",
    }


def submit_event(client, event, token="alder-feed"):
    response = client.post(
        "/events",
        json=event,
        headers=auth_headers(token),
    )

    assert response.status_code == 200

    return response.json()


def ask_question(
    client,
    token="alder-operations",
    supplier="Kite Bearings",
    question="What are the payment terms?",
):
    return client.post(
        "/answers",
        json={
            "supplier": supplier,
            "question": question,
        },
        headers=auth_headers(token),
    )


def test_answered_with_citation(api_client):
    submit_event(api_client, make_event())

    response = ask_question(
        api_client,
        supplier="  KITE BEARINGS  ",
        question="  WHAT ARE THE PAYMENT TERMS?  ",
    )

    assert response.status_code == 200

    assert response.json() == {
        "status": "answered",
        "net_days": 30,
        "citations": [
            {
                "document_id": "d1",
                "revision": 1,
                "line": "Payment terms: net 30 days.",
            }
        ],
    }


def test_answer_company_isolation(api_client):
    submit_event(
        api_client,
        make_event(net_days=30),
        "alder-feed",
    )

    submit_event(
        api_client,
        make_event(net_days=90),
        "birch-feed",
    )

    alder = ask_question(api_client, "alder-finance")

    birch = ask_question(api_client, "birch-finance")

    assert alder.status_code == 200
    assert birch.status_code == 200

    assert alder.json()["net_days"] == 30
    assert birch.json()["net_days"] == 90

    assert len(alder.json()["citations"]) == 1
    assert len(birch.json()["citations"]) == 1


def test_role_based_conflicting_evidence(api_client):
    submit_event(
        api_client,
        make_event(
            event_id="e1",
            document_id="d1",
            visibility="operations",
            net_days=30,
        ),
    )

    submit_event(
        api_client,
        make_event(
            event_id="e2",
            document_id="d2",
            visibility="finance",
            net_days=60,
        ),
    )

    operations = ask_question(api_client, "alder-operations")

    finance = ask_question(api_client, "alder-finance")

    assert operations.status_code == 200
    assert finance.status_code == 200

    assert operations.json() == {
        "status": "answered",
        "net_days": 30,
        "citations": [
            {
                "document_id": "d1",
                "revision": 1,
                "line": "Payment terms: net 30 days.",
            }
        ],
    }

    assert finance.json() == {
        "status": "conflicting_evidence",
        "citations": [
            {
                "document_id": "d1",
                "revision": 1,
                "line": "Payment terms: net 30 days.",
            },
            {
                "document_id": "d2",
                "revision": 1,
                "line": "Payment terms: net 60 days.",
            },
        ],
    }


def test_no_fallback_to_accessible_revision(api_client):
    submit_event(
        api_client,
        make_event(
            revision=1,
            visibility="operations",
            net_days=30,
        ),
    )

    submit_event(
        api_client,
        make_event(
            event_id="e2",
            revision=2,
            visibility="finance",
            net_days=60,
        ),
    )

    operations = ask_question(api_client, "alder-operations")

    finance = ask_question(api_client, "alder-finance")

    assert operations.status_code == 200
    assert operations.json() == {
        "status": "insufficient_evidence",
        "citations": [],
    }

    assert finance.status_code == 200
    assert finance.json()["net_days"] == 60
    assert finance.json()["citations"][0]["revision"] == 2


def test_withdrawal_prevents_stale_answers(api_client):
    submit_event(api_client, make_event())

    submit_event(
        api_client,
        {
            "event_id": "e2",
            "document_id": "d1",
            "revision": 5,
            "operation": "withdraw",
        },
    )

    result = submit_event(
        api_client,
        make_event(
            event_id="e3",
            revision=3,
            net_days=90,
        ),
    )

    assert result["status"] == "stale"

    response = ask_question(api_client)

    assert response.status_code == 200
    assert response.json() == {
        "status": "insufficient_evidence",
        "citations": [],
    }

    submit_event(
        api_client,
        make_event(
            event_id="e4",
            revision=6,
            net_days=45,
        ),
    )

    restored = ask_question(api_client)

    assert restored.status_code == 200
    assert restored.json()["status"] == "answered"
    assert restored.json()["net_days"] == 45
    assert restored.json()["citations"][0]["revision"] == 6


def test_restricted_and_missing_are_indistinguishable(api_client):
    submit_event(
        api_client,
        make_event(visibility="finance"),
    )

    restricted = ask_question(
        api_client,
        token="alder-operations",
    )

    missing = ask_question(
        api_client,
        token="alder-operations",
        supplier="Nonexistent Supplier",
    )

    assert restricted.status_code == missing.status_code == 200

    assert (
        restricted.json()
        == missing.json()
        == {
            "status": "insufficient_evidence",
            "citations": [],
        }
    )


def test_supplier_change_does_not_return_old_revision(api_client):
    submit_event(api_client, make_event())

    submit_event(
        api_client,
        make_event(
            event_id="e2",
            revision=2,
            supplier="Atlas Steel",
            net_days=60,
        ),
    )

    old_supplier = ask_question(
        api_client,
        supplier="Kite Bearings",
    )

    new_supplier = ask_question(
        api_client,
        supplier="Atlas Steel",
    )

    assert old_supplier.status_code == 200
    assert old_supplier.json()["status"] == "insufficient_evidence"

    assert new_supplier.status_code == 200
    assert new_supplier.json()["net_days"] == 60


def test_feed_cannot_read(api_client):
    response = ask_question(
        api_client,
        token="alder-feed",
    )

    assert response.status_code == 403


def test_reader_cannot_ingest(api_client, db_conn):
    response = api_client.post(
        "/events",
        json=make_event(),
        headers=auth_headers("alder-finance"),
    )

    assert response.status_code == 403

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)


def test_invalid_event_does_not_expose_payload(api_client, db_conn):
    sensitive = "CONFIDENTIAL_FINANCE_INFORMATION"

    response = api_client.post(
        "/events",
        json={
            "event_id": "e1",
            "document_id": "d1",
            "revision": 1,
            "operation": "withdraw",
            "excerpt": sensitive,
        },
        headers=auth_headers("alder-feed"),
    )

    assert response.status_code == 422
    assert sensitive not in response.text

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)

    assert db_conn.execute(
        "SELECT COUNT(*) FROM document_revisions").fetchone() == (0,)

    assert db_conn.execute("SELECT COUNT(*) FROM documents").fetchone() == (0,)


def test_unsupported_question(api_client):
    response = ask_question(
        api_client,
        question="What are the delivery terms?",
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "field",
    ["event_id", "document_id", "supplier", "excerpt"],
)
def test_reject_null_character(api_client, db_conn, field):
    event = make_event()
    event[field] = "CONFIDENTIAL\x00VALUE"

    response = api_client.post(
        "/events",
        json=event,
        headers=auth_headers("alder-feed"),
    )

    assert response.status_code == 422
    assert "CONFIDENTIAL" not in response.text

    assert db_conn.execute("SELECT COUNT(*) FROM events").fetchone() == (0,)

    assert db_conn.execute(
        "SELECT COUNT(*) FROM document_revisions").fetchone() == (0,)

    assert db_conn.execute("SELECT COUNT(*) FROM documents").fetchone() == (0,)


def test_event_conflict_is_sanitized(api_client, caplog):
    submit_event(api_client, make_event())

    conflicting = make_event()
    conflicting["excerpt"] = "CONFIDENTIAL_SUPPLIER_AGREEMENT"

    response = api_client.post(
        "/events",
        json=conflicting,
        headers=auth_headers("alder-feed"),
    )

    assert response.status_code == 409
    assert conflicting["excerpt"] not in response.text
    assert conflicting["excerpt"] not in caplog.text
