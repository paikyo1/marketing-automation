from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    field: str | None = Field(None, description="문제가 된 파라미터", examples=["date_from"])
    message: str


class ErrorBody(BaseModel):
    code: str = Field(..., description="오류 분류 코드", examples=["INVALID_ARGUMENT"])
    message: str = Field(..., description="사람이 읽을 수 있는 설명")
    details: list[ErrorDetail] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


# Swagger 문서에 상태 코드별 응답 형식을 표시하기 위한 공통 정의
ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "잘못된 요청 파라미터"},
    401: {"model": ErrorResponse, "description": "API Key 누락 또는 불일치"},
    403: {"model": ErrorResponse, "description": "인증은 됐지만 해당 광고 계정에 권한 없음"},
}
