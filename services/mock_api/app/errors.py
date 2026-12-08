"""모든 오류 응답을 하나의 형식으로 통일한다.

    {"error": {"code": "INVALID_ARGUMENT", "message": "...", "details": [...]}}

호출자(n8n)는 HTTP 상태 코드로 큰 분기(재시도/포기)를 하고,
error.code로 세부 원인을 구분하며, message·details를 로그로 남긴다.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .schemas.common import ErrorBody, ErrorDetail, ErrorResponse

# HTTP 상태 코드 → 오류 코드 (Google API의 표기 방식을 참고)
STATUS_TO_CODE = {
    400: "INVALID_ARGUMENT",
    401: "UNAUTHENTICATED",
    403: "PERMISSION_DENIED",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    429: "RESOURCE_EXHAUSTED",
    500: "INTERNAL",
    503: "UNAVAILABLE",
}


class ApiError(Exception):
    """라우트에서 의도적으로 내는 오류."""

    def __init__(self, status_code: int, message: str, details: list[ErrorDetail] | None = None,
                 code: str | None = None, headers: dict[str, str] | None = None):
        self.status_code = status_code
        self.code = code or STATUS_TO_CODE.get(status_code, "UNKNOWN")
        self.message = message
        self.details = details
        self.headers = headers  # 예: 429의 Retry-After, 401의 WWW-Authenticate


def _response(status_code: int, code: str, message: str,
              details: list[ErrorDetail] | None = None,
              headers: dict[str, str] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=body.model_dump(exclude_none=True),
                        headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI 기본값은 422지만, 많은 공개 API(Google 포함)는 잘못된 파라미터에 400을 쓴다.
        details = [
            ErrorDetail(field=".".join(str(p) for p in err["loc"] if p != "query"), message=err["msg"])
            for err in exc.errors()
        ]
        return _response(400, "INVALID_ARGUMENT", "요청 파라미터가 올바르지 않습니다.", details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # 존재하지 않는 경로(404), 허용되지 않은 메서드(405) 등도 같은 형식으로
        code = STATUS_TO_CODE.get(exc.status_code, "UNKNOWN")
        return _response(exc.status_code, code, str(exc.detail))
