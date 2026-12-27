"""ASGI entry point for a portal backed by a persistent directory."""

from portal.app import create_app

app = create_app()
