"""HTTP surface of the headless renderer: POST /render and GET /healthz.

The service is internal-only (the mcp network, no published port, no Traefik
route). An optional bearer token (RENDER_TOKEN) matches web-search's
WEB_RENDER_TOKEN; empty means no auth, which is acceptable only because nothing
outside the Docker network can reach the container.
"""

import hmac
import json
import logging
import os

import uvicorn
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from app.render import (
    Renderer,
    RenderBlocked,
    RenderBusy,
    RenderConsent,
    RenderError,
    RenderTimeout,
    RenderTooLarge,
    renderer_from_env,
)
from app.url_guard import UrlRefused

_LOG = logging.getLogger("web_render")

PORT = 8080


class BearerAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str) -> None:
        super().__init__(app)
        self._token = token

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self._token or request.url.path in {"/healthz", "/health"}:
            return await call_next(request)
        auth = request.headers.get("authorization", "")
        if not hmac.compare_digest(auth.encode(), f"Bearer {self._token}".encode()):
            return PlainTextResponse("unauthorized", status_code=401)
        return await call_next(request)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return body if isinstance(body, dict) else {}


def _render_endpoint(renderer: Renderer):
    async def render(request: Request) -> Response:
        body = await _json_body(request)
        url = body.get("url")
        if not isinstance(url, str) or not url.strip():
            return JSONResponse(
                {"error": "url must be a non-empty string", "kind": "bad-request"},
                status_code=400,
            )
        timeout = body.get("timeout")
        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
                return JSONResponse(
                    {"error": "timeout must be a positive number", "kind": "bad-request"},
                    status_code=400,
                )
            timeout = float(timeout)
        try:
            return JSONResponse(await renderer.render(url.strip(), timeout))
        except UrlRefused as exc:
            return JSONResponse({"error": str(exc), "kind": "refused"}, status_code=403)
        except RenderTimeout as exc:
            return JSONResponse({"error": str(exc), "kind": "timeout"}, status_code=504)
        except RenderConsent as exc:
            return JSONResponse({"error": str(exc), "kind": "consent"}, status_code=422)
        except RenderBlocked as exc:
            return JSONResponse({"error": str(exc), "kind": "blocked"}, status_code=422)
        except RenderTooLarge as exc:
            return JSONResponse({"error": str(exc), "kind": "too-large"}, status_code=413)
        except RenderBusy as exc:
            return JSONResponse({"error": str(exc), "kind": "busy"}, status_code=429)
        except RenderError as exc:
            return JSONResponse({"error": str(exc), "kind": "error"}, status_code=502)
        except Exception as exc:  # unexpected: keep the stack in the log, not the reply
            _LOG.exception("render failed for %s", url)
            return JSONResponse(
                {"error": f"renderer error: {exc}", "kind": "error"}, status_code=502
            )

    return render


def _health_endpoint(renderer: Renderer):
    async def health(_request: Request) -> Response:
        if renderer.healthy():
            return PlainTextResponse("ok")
        return PlainTextResponse("browser not ready", status_code=503)

    return health


def create_app(renderer: Renderer | None = None, token: str | None = None) -> Starlette:
    renderer = renderer if renderer is not None else renderer_from_env()
    if token is None:
        token = os.environ.get("RENDER_TOKEN") or ""
    app = Starlette(
        routes=[
            Route("/render", _render_endpoint(renderer), methods=["POST"]),
            Route("/healthz", _health_endpoint(renderer)),
        ],
        on_startup=[renderer.start],
        on_shutdown=[renderer.stop],
    )
    app.add_middleware(BearerAuthMiddleware, token=token)
    return app


def main() -> None:
    logging.basicConfig(
        level=(os.environ.get("LOG_LEVEL") or "INFO").upper(),
        format="%(levelname)s:     %(name)s: %(message)s",
    )
    uvicorn.run(create_app(), host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()