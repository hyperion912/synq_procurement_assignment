from dataclasses import dataclass
from enum import StrEnum

from fastapi import Depends, HTTPException, Request

from app.config import AuthSettings

from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


class Role(StrEnum):
    FEED = "feed"
    OPERATIONS = "operations"
    FINANCE = "finance"


@dataclass(frozen=True, slots=True)
class Identity:
    name: str
    company_id: str
    role: Role


def load_identities() -> dict[str, Identity]:
    settings = AuthSettings()  # pyright: ignore[reportCallIssue]

    credentials = [
        (
            settings.alder_feed_token,
            Identity("alder_feed", "alder", Role.FEED),
        ),
        (
            settings.alder_operations_token,
            Identity("alder_operations", "alder", Role.OPERATIONS),
        ),
        (
            settings.alder_finance_token,
            Identity("alder_finance", "alder", Role.FINANCE),
        ),
        (
            settings.birch_feed_token,
            Identity("birch_feed", "birch", Role.FEED),
        ),
        (
            settings.birch_operations_token,
            Identity("birch_operations", "birch", Role.OPERATIONS),
        ),
        (
            settings.birch_finance_token,
            Identity("birch_finance", "birch", Role.FINANCE),
        ),
    ]

    identities: dict[str, Identity] = {}

    for secret, identity in credentials:
        token = secret.get_secret_value()

        if not token or token in identities:
            raise ValueError("Credentials must be non-empty and unique")

        identities[token] = identity

    return identities


bearer_scheme = HTTPBearer(auto_error=False)


def authenticate(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Identity:

    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    identity = request.app.state.identities.get(credentials.credentials)

    if identity is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return identity


def require_feed(
    identity: Identity = Depends(authenticate),
) -> Identity:
    if identity.role != Role.FEED:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Requires feed role",
        )

    return identity


def require_reader(
    identity: Identity = Depends(authenticate),
) -> Identity:
    if identity.role not in (Role.OPERATIONS, Role.FINANCE):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Requires reader role",
        )

    return identity
