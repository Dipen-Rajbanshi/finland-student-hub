"""Vercel Python function entrypoint for the Finland Student Hub FastAPI app.

Vercel rewrites requests to /api/index.py. Depending on the Python runtime,
the ASGI scope can therefore carry the function path instead of the original
public path. Normalise that prefix before handing the request to FastAPI.
"""

from pathlib import Path
import sys
import json
from typing import Any, Awaitable, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app as fastapi_app  # noqa: E402

_FUNCTION_PREFIXES = ("/api/index.py", "/api/index")


class VercelPathAdapter:
    """ASGI wrapper that restores the public request path behind Vercel rewrites."""

    def __init__(self, asgi_app: Any) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: dict[str, Any], receive: Callable[[], Awaitable[dict[str, Any]]], send: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        if scope.get("type") in {"http", "websocket"}:
            headers_in = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            if scope.get("type") == "http" and headers_in.get("x-fsh-debug") == "1":
                payload = json.dumps({
                    "path": scope.get("path"), "raw_path": str(scope.get("raw_path")),
                    "root_path": scope.get("root_path"), "query_string": str(scope.get("query_string")),
                    "headers": headers_in, "scope_keys": sorted(scope.keys()),
                }).encode("utf-8")
                await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]})
                await send({"type": "http.response.body", "body": payload})
                return
            path = scope.get("path") or "/"
            for prefix in _FUNCTION_PREFIXES:
                if path == prefix:
                    path = "/"
                    break
                if path.startswith(prefix + "/"):
                    path = path[len(prefix):]
                    break
            if not path.startswith("/"):
                path = "/" + path
            scope = dict(scope)
            scope["path"] = path
            scope["raw_path"] = path.encode("utf-8")
        await self.asgi_app(scope, receive, send)


app = VercelPathAdapter(fastapi_app)

__all__ = ["app", "VercelPathAdapter"]
