"""ASGI entry point for the hosted developer portal."""

from portal.app import create_app


app = create_app(public_origin="https://piyara-t9to.vercel.app")
