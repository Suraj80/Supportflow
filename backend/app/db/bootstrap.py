"""Create the restricted application role before applying tenant migrations."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings


async def bootstrap() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.begin() as connection:
            exists = await connection.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname = 'supportflow_app'")
            )
            statement = "ALTER ROLE" if exists else "CREATE ROLE"
            sql = await connection.scalar(
                text(
                    f"SELECT format('{statement} supportflow_app LOGIN PASSWORD %L', "
                    "CAST(:password AS text))"
                ),
                {"password": settings.app_db_password},
            )
            await connection.exec_driver_sql(sql)
            await connection.exec_driver_sql(
                "ALTER ROLE supportflow_app NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS"
            )
            grant = await connection.scalar(
                text(
                    "SELECT format('GRANT CONNECT ON DATABASE %I TO supportflow_app', "
                    "current_database())"
                )
            )
            await connection.exec_driver_sql(grant)
            await connection.exec_driver_sql("GRANT USAGE ON SCHEMA public TO supportflow_app")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(bootstrap())
