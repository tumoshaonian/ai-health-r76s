"""Production ASGI entrypoint."""

from backend.lifecycle import create_app


app = create_app()
