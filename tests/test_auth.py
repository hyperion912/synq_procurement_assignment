import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth import (
    Identity,
    Role,
    require_feed,
    require_reader,
)


@pytest.fixture
def client():
    app = FastAPI()

    app.state.identities = {
        "test-alder-feed": Identity("alder_feed", "alder", Role.FEED),
        "test-alder-operations": Identity("alder_operations", "alder", Role.OPERATIONS),
        "test-alder-finance": Identity("alder_finance", "alder", Role.FINANCE),
        "test-birch-feed": Identity("birch_feed", "birch", Role.FEED),
        "test-birch-operations": Identity("birch_operations", "birch", Role.OPERATIONS),
        "test-birch-finance": Identity("birch_finance", "birch", Role.FINANCE),
    }

    @app.post("/events")
    def events(identity: Identity = Depends(require_feed)):
        return {
            "company_id": identity.company_id,
            "role": identity.role,
        }

    @app.post("/answers")
    def answers(identity: Identity = Depends(require_reader)):
        return {
            "company_id": identity.company_id,
            "role": identity.role,
        }

    with TestClient(app) as test_client:
        yield test_client


def test_missing_token(client):
    response = client.post("/events")

    assert response.status_code == 401


def test_invalid_token(client):
    response = client.post(
        "/events",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


def test_feed_can_ingest(client):
    response = client.post(
        "/events",
        headers={"Authorization": "Bearer test-alder-feed"},
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == "alder"
    assert response.json()["role"] == "feed"


def test_operations_cannot_ingest(client):
    response = client.post(
        "/events",
        headers={"Authorization": "Bearer test-alder-operations"},
    )

    assert response.status_code == 403


def test_finance_cannot_ingest(client):
    response = client.post(
        "/events",
        headers={"Authorization": "Bearer test-alder-finance"},
    )

    assert response.status_code == 403


def test_feed_cannot_read(client):
    response = client.post(
        "/answers",
        headers={"Authorization": "Bearer test-alder-feed"},
    )

    assert response.status_code == 403


def test_operations_can_read(client):
    response = client.post(
        "/answers",
        headers={"Authorization": "Bearer test-alder-operations"},
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == "alder"
    assert response.json()["role"] == "operations"


def test_finance_can_read(client):
    response = client.post(
        "/answers",
        headers={"Authorization": "Bearer test-alder-finance"},
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == "alder"
    assert response.json()["role"] == "finance"


def test_birch_identity_resolves_correctly(client):
    response = client.post(
        "/answers",
        headers={"Authorization": "Bearer test-birch-operations"},
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == "birch"
    assert response.json()["role"] == "operations"
