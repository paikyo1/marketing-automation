"""여러 API가 공유하는 조회 기간·조회 시점(as_of) 검증."""

from datetime import date, timedelta

from fastapi import Query

from .config import MAX_RANGE_DAYS, Settings
from .errors import ApiError
from .schemas.common import ErrorDetail

AS_OF_QUERY = Query(
    None,
    description=("조회 시점(오늘로 간주할 날짜, YYYY-MM-DD). 생략하면 실제 오늘(KST). "
                 "과거 시점을 주면 그때 받았을 응답(전환 지연·환불 반영 전)을 재현한다."),
    examples=["2026-11-11"],
)


def resolve_range(date_from: date, date_to: date, as_of: date | None, settings: Settings,
                  from_field: str = "date_from", to_field: str = "date_to") -> date:
    """기간을 검증하고 실제로 쓸 as_of를 돌려준다. 문제가 있으면 400을 모아서 한 번에 낸다."""
    today = settings.today_kst()
    problems: list[ErrorDetail] = []
    if as_of is not None and as_of > today:
        problems.append(ErrorDetail(field="as_of", message=f"as_of는 오늘({today.isoformat()}) 이후일 수 없습니다."))
    as_of = min(as_of or today, today)
    latest = as_of - timedelta(days=1)  # 조회 시점의 '어제'까지만 확정된 날짜

    if date_from > date_to:
        problems.append(ErrorDetail(field=from_field, message=f"{from_field}은 {to_field}보다 늦을 수 없습니다."))
    if date_to > latest:
        problems.append(ErrorDetail(field=to_field,
                                    message=f"조회 가능한 마지막 날짜는 {latest.isoformat()}(조회 시점의 어제)입니다."))
    if (date_to - date_from).days + 1 > MAX_RANGE_DAYS:
        problems.append(ErrorDetail(field=to_field,
                                    message=f"한 번에 최대 {MAX_RANGE_DAYS}일까지 조회할 수 있습니다."))
    if problems:
        raise ApiError(400, "요청 파라미터가 올바르지 않습니다.", problems)
    return as_of
