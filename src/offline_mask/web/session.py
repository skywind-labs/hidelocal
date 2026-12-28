from __future__ import annotations

import hmac
import secrets
from http.cookies import SimpleCookie

from starlette.requests import Request
from starlette.responses import Response


COOKIE_NAME = "offline_mask_session"


class SessionGuard:
    """一次性交换本机启动令牌，后续只使用 SameSite=Strict 的 HttpOnly 会话。"""

    def __init__(self, token: str | None = None):
        self.start_token = token or secrets.token_urlsafe(32)
        self.cookie_value = secrets.token_urlsafe(32)

    def token_matches(self, supplied: str | None) -> bool:
        if not supplied:
            return False
        return hmac.compare_digest(self.start_token.encode("utf-8"), supplied.encode("utf-8"))

    @staticmethod
    def _cookie(request: Request) -> str:
        raw = request.headers.get("cookie", "")
        if not raw:
            return ""
        parsed = SimpleCookie()
        try:
            parsed.load(raw)
        except Exception:
            return ""
        morsel = parsed.get(COOKIE_NAME)
        return morsel.value if morsel is not None else ""

    def cookie_matches(self, request: Request) -> bool:
        supplied = self._cookie(request)
        if not supplied:
            return False
        return hmac.compare_digest(self.cookie_value.encode("utf-8"), supplied.encode("utf-8"))

    def issue_cookie(self, response: Response) -> None:
        response.set_cookie(
            COOKIE_NAME,
            self.cookie_value,
            httponly=True,
            samesite="strict",
            secure=False,
            path="/",
            max_age=None,
        )
