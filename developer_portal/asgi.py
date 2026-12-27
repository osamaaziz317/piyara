"""ASGI entry point for the hosted developer portal."""

import os

from portal.app import create_app


origin = "https://piyara-t9to.vercel.app"
blob_name = "portal-state.txt"
if os.getenv("VERCEL_ENV") == "preview":
    # Use Vercel's deployment URL for the form origin check on GitHub previews.
    origin = "https://" + os.environ["VERCEL_URL"]
    blob_name = "preview/portal-state.txt"

app = create_app(public_origin=origin, blob_name=blob_name)
