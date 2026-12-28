"""Who is calling? Used by every portal endpoint. See docs/SECURITY.md."""
import hmac
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.services import supabase


class CloudflareOnly:
    """Our Cloudflare address (cloudflare/worker.js) adds a secret header to every request. Without it the answer is 403,
    so the onrender.com link does not work for outsiders. It does not replace the sign-in check."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        secret = settings().origin_secret
        if scope["type"] == "http" and secret:
            if not same_secret(Headers(scope=scope).get("x-origin-secret", ""), secret):
                await JSONResponse({"detail": "Forbidden"}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@dataclass(frozen=True)
class Staff:
    user_id: str
    name: str
    role: str


def current_staff(authorization: str = Header(default="")) -> Staff:
    kind, _, token = authorization.partition(" ")
    user_id = supabase.user_id_from_token(token) if kind.lower() == "bearer" and token else None
    if not user_id:
        raise HTTPException(401, "Please sign in.")
    row = supabase.get_staff(user_id)
    if not row or row["disabled_at"]:
        raise HTTPException(403, "This account has no access. Ask an admin.")
    return Staff(row["user_id"], row["display_name"], row["role"])


def admin_only(staff: Staff = Depends(current_staff)) -> Staff:
    if staff.role != "admin":
        raise HTTPException(403, "Only an admin can do this.")
    return staff


def reviewer_only(staff: Staff = Depends(current_staff)) -> Staff:
    if staff.role != "reviewer":
        raise HTTPException(403, "Only a reviewer can decide.")
    return staff


def same_secret(given: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())
