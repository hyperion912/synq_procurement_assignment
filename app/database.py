from psycopg_pool import ConnectionPool

from app.config import settings


def create_pool() -> ConnectionPool:
    return ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=10,
        timeout=5,
        open=False,
        kwargs={"autocommit": True},
    )
