import re
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import HTTPException, Request, Response
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

OWNER_COOKIE = "nextastra_owner"
OWNER_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
OWNER_LIFETIME = 30 * 24 * 60 * 60


def owner_digest(request: Request) -> str | None:
    """Hash a correctly shaped owner credential for database lookups."""
    token = request.cookies.get(OWNER_COOKIE, "")
    return sha256(token.encode("ascii")).hexdigest() if OWNER_PATTERN.fullmatch(token) else None


def ensure_owner(request: Request, response: Response) -> str:
    """Create a browser ownership credential when starting the first session."""
    owner = owner_digest(request)
    if owner is not None:
        return owner
    token = token_urlsafe(32)
    response.set_cookie(
        OWNER_COOKIE, token, max_age=OWNER_LIFETIME, httponly=True, samesite="lax",
        secure=request.app.state.settings.secure_cookies,
    )
    return sha256(token.encode("ascii")).hexdigest()


class RequestProtection:
    """Bound incoming bodies and require same-origin browser writes by default."""

    def __init__(self, app: ASGIApp, *, max_upload_bytes: int, cors_origins: list[str]) -> None:
        """Set the envelope limit and trusted cross-origin browser clients."""
        self.app = app
        # Multipart boundaries and form fields add bytes beyond the uploaded file itself.
        self.upload_envelope_bytes = max_upload_bytes + 64 * 1024
        self.allowed_origins = frozenset(cors_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject oversized or untrusted POSTs before the application processes them."""
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        url = Request(scope).url
        same_origin = f"{url.scheme}://{url.netloc}"
        if origin is not None and origin != same_origin and origin not in self.allowed_origins:
            await JSONResponse({"detail": "Untrusted request origin"}, 403)(scope, receive, send)
            return
        if origin is None and headers.get("sec-fetch-site") == "cross-site":
            await JSONResponse({"detail": "Untrusted request origin"}, 403)(scope, receive, send)
            return

        path = scope["path"].rstrip("/")
        is_upload = path.endswith("/upload") or path.endswith("/pptx/edit")
        limit = self.upload_envelope_bytes if is_upload else 256 * 1024
        length = headers.get("content-length")
        if length and length.isdecimal() and int(length) > limit:
            await JSONResponse({"detail": "Request body exceeds the size limit"}, 413)(scope, receive, send)
            return

        received = 0

        async def bounded_receive() -> Message:
            """Stop a streamed body even if no Content-Length was provided."""
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, "Request body exceeds the size limit")
            return message

        await self.app(scope, bounded_receive, send)
