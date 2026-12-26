"""ASGI entry point for the hosted developer portal."""

import os

from portal.app import create_app


database_url = os.getenv("PORTAL_DATABASE_URL") or os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL")
if not database_url:
    raise RuntimeError("Connect PostgreSQL to this Vercel project and set PORTAL_DATABASE_URL.")

app = create_app(public_origin="https://piyara-t9to.vercel.app", database_url=database_url)
