"""ASGI entry point for the developer portal on Vercel or a persistent disk."""

import os

from portal.app import create_app
from portal.storage import STATE_FILENAME


if os.getenv("VERCEL") == "1" or os.getenv("VERCEL_ENV"):
    origin = "https://piyara-t9to.vercel.app"
    blob_name = STATE_FILENAME
    if os.getenv("VERCEL_ENV") == "preview":
        # Use Vercel's deployment URL for the form origin check on GitHub previews.
        origin = "https://" + os.environ["VERCEL_URL"]
        blob_name = "preview/" + STATE_FILENAME
    app = create_app(public_origin=origin, blob_name=blob_name)
else:
    app = create_app()
