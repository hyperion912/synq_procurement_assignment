from app.schemas import (
    AnswerRequest,
    AnswerResponse,
)
from app.answers import (
    answer_question,
    EvidenceValueError,
)
from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import psycopg
from psycopg_pool import PoolTimeout

from app.auth import Identity, load_identities, require_feed, require_reader
from app.database import create_pool
from app.ingestion import EventConflictError, RevisionConflictError, ingest_event
from app.schemas import DocumentEvent, EventResponse


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.identities = load_identities()

    pool = create_pool()

    try:
        pool.open(wait=True, timeout=10)
        app.state.pool = pool

        yield

    finally:
        pool.close()


app = FastAPI(
    title="Procurement Evidence API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Invalid request payload"},
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def readiness(request: Request):
    pool = request.app.state.pool

    try:
        with pool.connection() as conn:
            check = conn.execute("SELECT 1").fetchone()
            if check is None:
                raise HTTPException(
                    status_code=503,
                    detail="Service not ready",
                )

            migration_check = conn.execute(
                """SELECT version
                                            FROM schema_migrations
                                            WHERE version = %s;""",
                ("001_initial.sql",),
            ).fetchone()

            if migration_check is None:
                raise HTTPException(
                    status_code=503, detail="Service not ready")

            return {"status": "ok"}

    except (psycopg.Error, PoolTimeout):
        raise HTTPException(
            status_code=503,
            detail="Service not ready",
        )


@app.post("/events", response_model=EventResponse)
def receive_event(
    event: DocumentEvent,
    request: Request,
    identity: Identity = Depends(require_feed),
) -> EventResponse:

    pool = request.app.state.pool

    try:
        with pool.connection() as conn:
            status = ingest_event(
                conn,
                identity.company_id,
                event,
            )

    except EventConflictError:
        raise HTTPException(
            status_code=409,
            detail="Event ID conflict",
        ) from None

    except RevisionConflictError:
        raise HTTPException(
            status_code=409,
            detail="Document revision conflict",
        ) from None

    except (psycopg.Error, PoolTimeout):
        logger.error("Event ingestion database failure")

        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable",
        ) from None

    return EventResponse(status=status.value)


@app.post("/answers", response_model=AnswerResponse)
def receive_answer_request(
    body: AnswerRequest,
    request: Request,
    identity: Identity = Depends(require_reader),
) -> AnswerResponse:

    pool = request.app.state.pool

    try:
        with pool.connection() as conn:
            return answer_question(
                conn,
                identity,
                body.supplier,
            )

    except PermissionError:
        raise HTTPException(
            status_code=403,
            detail="Forbidden",
        ) from None

    except (psycopg.Error, PoolTimeout):
        logger.error("Answer retrieval database failure")

        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable",
        ) from None

    except EvidenceValueError:
        logger.error("Unsupported payment value")

        raise HTTPException(
            status_code=503,
            detail="Unable to evaluate evidence",
        ) from None
