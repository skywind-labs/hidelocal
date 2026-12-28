from __future__ import annotations


class AppError(Exception):
    """可安全返回给本机前端的业务错误，不携带原文。"""

    def __init__(self, message: str, *, code: str = "BAD_REQUEST", status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, message: str = "未找到对应资源") -> None:
        super().__init__(message, code="NOT_FOUND", status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str, *, code: str = "CONFLICT", status_code: int = 409) -> None:
        super().__init__(message, code=code, status_code=status_code)


class UnsupportedDocumentError(AppError):
    def __init__(self, message: str, *, code: str = "UNSUPPORTED_DOCUMENT") -> None:
        super().__init__(message, code=code, status_code=415)


class VerificationError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="VERIFY_FAILED", status_code=422)
