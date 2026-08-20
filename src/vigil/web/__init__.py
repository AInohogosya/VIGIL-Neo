"""VIGIL web dashboard (localhost)."""

from vigil.web.hub import ActivityHub
from vigil.web.runtime import WebRuntime
from vigil.web.server import serve, serve_in_background

__all__ = ["ActivityHub", "WebRuntime", "serve", "serve_in_background"]
