import psycopg

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from psycopg_pool import PoolTimeout

from app.auth import load_identities
from app.database import create_pool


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
