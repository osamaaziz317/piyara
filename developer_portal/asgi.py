"""ASGI entry point for the hosted developer portal."""

import os

from portal.app import create_app


database_url = os.getenv("PORTAL_DATABASE_URL") or os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL")
if not database_url:
    raise RuntimeError("Connect PostgreSQL to this Vercel project and set PORTAL_DATABASE_URL.")

origin = "https://piyara-t9to.vercel.app"
if os.getenv("VERCEL_ENV") == "preview":
    # Use Vercel's deployment URL for the form origin check on GitHub previews.
    origin = "https://" + os.environ["VERCEL_URL"]

app = create_app(public_origin=origin, database_url=database_url)
